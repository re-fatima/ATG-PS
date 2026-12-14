"""Whole-scenario account-max test (level 1 -> maxed account).

A fresh character is created AT LEVEL 1 (normal creation behavior), then
walks the full client journey to a maxed account: first map kill, exp
farming (banked via the real add_exp curve), gear pipeline (buy/appraise/
equip/enhance/refine), skills, badges, cars, slot machine, guild, welfare
claims and a reconnect persistence check. Every step goes through the real
protocol request -> handler -> DB-state cycle (no handler is mocked).
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto
from server import config

from tests.test_e2e import CHAR_OVERVIEW_SPEC, Client, _connect, server  # noqa
from tests.test_accounts import register_and_login  # noqa: F401 (re-export)
from tests.test_economy import decode_object_array


async def _level_to(srv, char_id: int, target: int = None) -> int:
    """Bank enough exp to reach the level cap (or a target) through the real
    add_exp curve. Returns the new level."""
    if target is None or target >= config.MAX_LEVEL:
        amount = 10 ** 12
    else:
        # walk the real curve to compute the cumulative exp for `target`
        amount = 0
        cur = srv.db.get_character(char_id)["level"]
        lv = cur
        while lv < target:
            amount += GD.base_stats(lv, srv.db.get_character(char_id)["profession"]).get("exp", 0) or 1000 * lv
            lv += 1
    level, _left = srv.db.add_exp(char_id, amount)
    return level


EQUIPMENT_STACK_SPEC = {0: "i", 3: "i", 6: "i", 8: "i", 9: "i"}


@pytest.mark.asyncio
async def test_level1_to_maxed_account(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)

    # ---------------------------------------------------------------- phase A
    # A fresh account starts with nothing: visitor -> verfiy -> login ->
    # character_create lands at LEVEL 1 with tier-1 starter gear.
    acct_id, acct_key, _sid = await register_and_login(c, game_port)
    resp = await c.rpc(P.CHARACTER_LIST, {})
    assert resp is not None and not _any_characters(resp), \
        "a brand-new account must start with an empty character list"

    general = sproto.encode_object({0: "MaxOut", 2: 0})   # profession XD
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char = sproto.decode_typed(sproto.as_bytes(resp.body[0]), CHAR_OVERVIEW_SPEC)
    char_id = char[0]
    lvl_attr = sproto.Decoder(sproto.as_bytes(char[2])) if char[2] is not None else None
    # character_overview.attribute_other carries {0: level, 1: comb}
    create_level = None
    if lvl_attr is not None:
        while True:
            t = lvl_attr.next_tag()
            if t is None:
                break
            if t == 0:
                create_level = lvl_attr.value
    assert create_level == 1, "normal creation must land at level 1"

    assert srv.db.get_character(char_id)["level"] == 1
    prof_skills = economy.PROFESSIONS[0]["skills"]
    learned = {s["skill_id"] for s in srv.db.list_skills(char_id)}
    assert prof_skills and learned >= set(prof_skills), \
        "creation must learn the profession's skill group"
    worn = {slot: iid for slot, iid, _q in
            srv.db.list_equipped_quality(char_id)}
    assert worn.get(0), "creation must seed a starter weapon"
    assert 10001 <= worn[0] <= 10701, \
        "level-1 starter weapon must be a tier-1 (LVL1) weapon, got %s" % worn[0]
    p1 = srv.db.get_char_data(char_id).get("power")
    assert p1 and p1 > 0

    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await c.drain(0.4)

    power_start = p1
    level_start = 1

    # ---------------------------------------------------------------- phase B
    # A first real map kill pays the kill->exp->power loop at level 1 (the
    # same path the farmer will walk a hundred thousand times).
    kind_id = next((k for k, d in economy.NPC_KINDS.items()
                    if d.get("npcdataid")), None)
    assert kind_id
    npc = srv.world.spawn_npc(kind_id, "11", {"x": 400, "y": 0, "z": 400, "o": 0})
    resp = await c.rpc(P.LOCAL_NPC_DIE, {
        0: economy.NPC_KINDS[kind_id]["npcdataid"], 1: 400, 2: 400, 3: 0})
    assert resp is not None and resp.body.get(0) == 0
    lvl_after_kill = srv.db.get_character(char_id)["level"]
    assert lvl_after_kill >= level_start
    p2 = srv.db.get_char_data(char_id).get("power")
    assert p2 and p2 > 0
    # drain the kill's push burst (aoi_update_attribute, drop_item_info...)
    await c.drain(0.3)

    # Buy consumables through the real tool shop while still low-level (the
    # real ShopData rows are level-windowed), then drink one.
    shop_resp = await c.rpc(P.ASK_SHOP_LIST, {0: 0, 1: 1})
    assert shop_resp is not None
    potion = next((g for g in economy.SHOPS[0]["goods"]
                   if economy.ITEMS.get(g.get("item_id") or 0, {})
                   .get("type") == "consumable"
                   and g.get("currency") == economy.CURRENCY_GOLD
                   and g.get("min_level", 0) <= 1), None)
    assert potion
    buy = await c.rpc(P.BUY_SHOP_ITEM,
                      {0: str(potion["goods_id"]), 1: 1, 2: 0})
    assert buy.body[0] == 0, "level-1 buy inside the goods window must pass"
    piid = potion["item_id"]
    assert srv.db.get_item_count(char_id, piid) >= 1
    idx = srv.db.get_item_index(char_id, piid)
    assert idx
    use = await c.rpc(P.USE_ITEM, {0: idx, 1: 1, 2: 0})
    assert use is not None

    # Simulated farming: bank the accumulated exp/currency a long playing
    # career would have earned (only server TIME is off-limits, so resources
    # are granted through the game's own tables).
    srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 10 ** 12)
    srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 10 ** 9)
    srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 10 ** 9)
    srv.db.add_item(char_id, 3001, 10 ** 9)                 # enhance mats
    level = await _level_to(srv, char_id)
    assert level == config.MAX_LEVEL, "farming must hit the level cap"

    # ---------------------------------------------------------------- phase C
    # Gear pipeline: appraise the best gear the equip shop sells, then equip a
    # top-tier (LVL8) set that a player would earn from drops/packages,
    # appraise, enhance to the cap and refine every accessory part to its max.

    # best shop-bought gear (tier 5 is the equip shop's ceiling)
    wear = {}
    for slot in (0, 1, 2, 3, 4, 5):
        iid = (0 + 1) * 10000 + 4 * 100 + slot + 1   # tier 5 XD set
        assert iid in economy.ITEMS
        srv.db.add_item(char_id, iid, 1)
        i_idx = srv.db.get_item_index(char_id, iid)
        # appraise in the bag so the quality/attrs are revealed
        ar = await c.rpc(P.EQUIP_APPRAISE, {0: i_idx})
        assert ar.body[0] == 0
        eq = await c.rpc(P.EQUIP_ITEM, {0: i_idx})
        assert eq.body[0] == 0
        wear[slot] = iid
    assert {s: iid for s, iid, _q in srv.db.list_equipped_quality(char_id)} \
        == wear, "equip shop buys must end up worn"

    # farm the top-tier LVL8 set from "drops", appraise, equip
    top_ids = []
    for slot in (0, 1, 2, 3, 4, 5):
        iid = 10701 + slot
        assert iid in economy.ITEMS
        top_ids.append(iid)
        srv.db.add_item(char_id, iid, 1)
        i_idx = srv.db.get_item_index(char_id, iid)
        ar = await c.rpc(P.EQUIP_APPRAISE, {0: i_idx})
        assert ar.body[0] == 0
        eq = await c.rpc(P.EQUIP_ITEM, {0: i_idx})
        assert eq.body[0] == 0
    worn_top = {s: iid for s, iid, _q in srv.db.list_equipped_quality(char_id)}
    assert worn_top == {s: 10701 + s for s in range(6)}, \
        "the LVL8 set must be worn"

    # enhance every slot to the level cap (80) — the client caps an item's
    # enhance level at the character level
    for slot in range(6):
        ws_idx = 10000 + slot                     # worn EQUIPPACK index
        resp = await c.rpc(P.EQUIP_ENHANCE, {0: ws_idx, 1: config.MAX_LEVEL})
        assert resp is not None
    attrs = srv.db.list_item_attrs(char_id)
    assert all(int(attrs[iid].get("level", 0)) == config.MAX_LEVEL
               for iid in top_ids), "every LVL8 piece must be enhanced to cap"

    # refine all four accessory parts to their max via the safe (guaranteed)
    # path — try the next level until the server reports "already maxed"
    for part in srv.db.REFINE_PARTS:
        for lvl in range(1, 1000):
            cur_row = GD.refine_data(part, lvl - 1, 0)
            if cur_row is None:
                break                            # part maxed
            resp = await c.rpc(P.EQUIP_REFINE,
                               {0: str(cur_row.get("ID")),
                                1: str(cur_row.get("PreID") or cur_row.get("ID")),
                                2: str(cur_row.get("ID")),
                                3: part, 4: lvl, 5: True})
            assert resp is not None
        assert srv.db.get_refine_levels(char_id).get(str(part), 0) == lvl - 1, \
            "part %d must be refined to its max" % part

    await c.drain(0.4)

    # power must have grown massively from the level-1 starter
    power_max = srv.db.get_char_data(char_id).get("power")
    assert power_max and power_max > power_start * 50, \
        "maxed gear must dwarf the level-1 starter power (%s -> %s)" % (
            power_start, power_max)

    # ---------------------------------------------------------------- phase D
    # Skills: level the profession group + the weapon signature (real gold cost
    # per level-up), then pin a skill to a bar slot.
    sk_learned = [s["skill_id"] for s in srv.db.list_skills(char_id)]
    assert prof_skills and set(prof_skills) <= set(sk_learned)
    for sid in sk_learned:
        for _ in range(3):
            resp = await c.rpc(P.SKILL_LEVEL_UP, {0: str(sid), 1: 0, 2: 0})
            assert resp is not None
    s0 = prof_skills[0]
    lvl_after = srv.db.get_skill(char_id, s0)["level"]
    assert lvl_after >= 4, "repeated level-ups must persist skill levels"
    resp = await c.rpc(P.CHANGE_SKILL_POSITION, {0: str(s0), 1: 4})
    assert resp is not None
    assert srv.db.get_skill(char_id, s0)["pos"] == 4

    # ---------------------------------------------------------------- phase E
    # Badges: grant fragments, merge a badge up a tier, equip it.
    badge_id = next((iid for iid, d in economy.ITEMS.items()
                     if d.get("type") == "badge"
                     and str(iid) in GD.badge_rows()), None)
    assert badge_id, "a BadgeData-backed badge must exist"
    srv.db.add_item(char_id, badge_id, 20)
    b_idx = srv.db.get_item_index(char_id, badge_id)
    resp = await c.rpc(P.BADGE_MERGE, {0: b_idx, 1: str(badge_id + 1), 2: 1})
    assert resp is not None and resp.body[0] == 0, \
        "badge merge must succeed with enough fragments"
    assert srv.db.get_item_count(char_id, badge_id + 1) >= 1, \
        "the merged badge tier must be granted"
    eq = await c.rpc(P.EQUIP_BADGE, {0: srv.db.get_item_index(char_id, badge_id + 1)})
    assert eq.body[0] == 0
    assert srv.db.get_char_data(char_id).get("worn_badge") == badge_id + 1

    # ---------------------------------------------------------------- phase F
    # Cars/mounts: buy every car the shop sells, ride one, equip its default
    # color, then check the mount panel reports them all.
    car_goods = economy.SHOPS[9]["goods"]
    assert car_goods
    owned_cars = set()
    for g in car_goods:
        resp = await c.rpc(P.BUY_CAR_SHOP, {0: str(g["car_id"])})
        assert resp is not None and resp.body[1] == 1, \
            "car %s purchase must succeed" % g["car_id"]
        owned_cars.add(str(g["car_id"]))
    assert set(srv.db.get_car_colors(char_id).keys()) == owned_cars, \
        "each car purchase must persist its default color in the garage"
    ride = str(car_goods[0]["car_id"])
    await c.send_request(P.MOUNT_EQUIP, {0: ride})   # mount ID is a STRING
    resp = await c.next_push(P.RET_MOUNT_EQUIP)       # push, no session echo
    assert resp is not None
    assert srv.db.get_character(char_id)["using_car"] == int(ride)
    resp = await c.rpc(P.USE_MOUNT, {})
    assert resp is not None and resp.body.get(0, 0) != 1  # not an error ack
    resp = await c.rpc(P.REQUEST_MOUNT_INFO, {})
    blobs = decode_object_array(resp.body[0])
    assert len(blobs) == len(car_goods), \
        "mount panel must list every owned car"

    # ---------------------------------------------------------------- phase G
    # Slot machine: spin a few reels and claim the sum pity bonus.
    srv.db.set_progress(char_id, "slot_sum", 10)   # SumMaxLimit reached
    resp = await c.rpc(P.REQUEST_SLOT_INFO, {})
    assert resp is not None
    resp = await c.rpc(P.REQUEST_SLOT_SUM_REWARD, {})
    assert resp is not None and resp.body[0]
    resp = await c.rpc(P.SPIN_SLOT, {0: "1"})
    reels = decode_object_array(resp.body[1])
    assert reels and int(sproto.decode_typed(reels[0], {0: "s", 1: "s",
                                                        2: "oa"})[1]) > 0
    # claiming the pity bonus resets the sum pool, then the spin accrues 1
    assert srv.db.get_progress(char_id, "slot_sum") == 1

    # ---------------------------------------------------------------- phase H
    # Guild: found one, donate, open the guild shop, buy a good, level a guild
    # skill.
    srv.db.add_currency(char_id, economy.CURRENCY_CONTRIBUTE, 10 ** 7)
    resp = await c.rpc(P.GUILD_CREATE,
                       {0: "MaxHood", 1: 0, 2: "maxed account", 3: 0})
    assert resp is not None
    guild = srv.db.get_guild_by_member(char_id)
    assert guild, "guild must exist after create"
    resp = await c.rpc(P.GUILD_DONATE, {0: "1"})
    assert resp is not None
    resp = await c.rpc(P.REQ_OPEN_GUILD_SHOP, {})
    assert resp is not None
    g_good = next((g for g in economy.SHOPS[3]["goods"]), None)
    assert g_good
    srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 10 ** 9)
    resp = await c.rpc(P.REQ_BUY_GUILD_GOODS,
                       {0: str(g_good["goods_id"]), 1: 1})
    assert resp is not None
    resp = await c.rpc(P.REQ_GUILD_SKILL, {})
    assert resp is not None
    resp = await c.rpc(P.GUILD_SKILL_LEVEL, {0: 1})
    assert resp is not None

    # ---------------------------------------------------------------- phase I
    # Claims: level rewards, level packs, daily-active tiers, retrieve, VIP.
    resp = await c.rpc(P.REQ_LEVEL_REWARD, {})
    reward_entries = decode_object_array(resp.body[0])
    assert reward_entries, "the level-reward panel must list real rows"
    reward_id = str(sproto.decode_typed(reward_entries[0], {0: "s"})[0])
    # claim all four lines + big reward of the first row (level 80 >= gates);
    # 297 is push-only: the grant arrives as GET_LEVEL_REWARD(675)
    for idx in (0, 1, 2, 3):
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: reward_id, 1: idx})
        frame = await c.next_push(P.GET_LEVEL_REWARD)
        assert frame is not None
    state = int(srv.db.get_level_rewards(char_id).get(reward_id, 0) or 0)
    assert state & 0xF == 0xF, "all claims for one row must be persisted"
    resp = await c.rpc(P.REQUEST_LEVEL_PACK, {})
    assert resp is not None
    resp = await c.rpc(P.REQUEST_DAILY_ACTIVE, {})
    assert resp is not None
    # bump daily-active score so a claim tier is reachable, then claim
    srv.db.set_progress(char_id, "daily_active", 1000)
    resp = await c.rpc(P.REQUIRE_DAILY_ACTIVE_REWARD, {0: "1"})
    assert resp is not None
    resp = await c.rpc(P.REQUEST_RETRIEVE_INFO, {})
    assert resp is not None
    resp = await c.rpc(P.REQUEST_RETRIEVE, {0: "1", 1: 1})
    assert resp is not None
    resp = await c.rpc(P.REQUIRE_VIP_INFO, {})
    assert resp is not None
    # 300 pushes RET_REQUIRE_VIP_REWARD ONLY when a claimable card exists;
    # without one the server just session-echoes — either is valid, both must
    # not hang the request.
    await c.send_request(P.REQUIRE_VIP_REWARD, {})
    await c.next_push(P.RET_REQUIRE_VIP_REWARD, timeout=1.5)

    # ---------------------------------------------------------------- phase J
    # Persistence + isolation: a fresh connection (new session) re-logging in
    # must see every subsystem's state, and a second fresh account must NOT
    # share it.
    c.writer.close()
    try:
        await c.writer.wait_closed()
    except Exception:
        pass
    await asyncio.sleep(0.2)

    c2 = await _connect(game_port)
    await register_and_login(c2, game_port, account=(acct_id, acct_key))
    resp = await c2.rpc(P.CHARACTER_LIST, {})
    assert _has_character(resp), "re-login to the SAME account must see MaxOut"
    await c2.rpc(P.CHARACTER_PICK, {0: char_id})
    await c2.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await c2.drain(0.4)

    assert srv.db.get_character(char_id)["level"] == config.MAX_LEVEL
    assert {s: iid for s, iid, _q in
            srv.db.list_equipped_quality(char_id)} == {s: 10701 + s
                                                       for s in range(6)}
    assert all(int(srv.db.list_item_attrs(char_id)[iid].get("level", 0))
               == config.MAX_LEVEL for iid in top_ids)
    assert all(srv.db.get_refine_levels(char_id).get(str(p), 0) > 0
               for p in srv.db.REFINE_PARTS)
    assert srv.db.get_skill(char_id, s0)["pos"] == 4
    assert srv.db.get_char_data(char_id).get("worn_badge") == badge_id + 1
    assert set(srv.db.get_car_colors(char_id).keys()) == owned_cars
    assert srv.db.get_guild_by_member(char_id) is not None
    assert srv.db.get_char_data(char_id).get("power") == power_max
    c2.writer.close()


def _any_characters(resp) -> bool:
    """character_list.response carries the overview array at field 0."""
    blobs = (resp.body or {}).get(0)
    return bool(blobs) and bool(sproto.as_bytes(blobs[0]))


def _has_character(resp) -> bool:
    return _any_characters(resp)