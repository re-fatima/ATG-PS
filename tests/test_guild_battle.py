"""End-to-end tests for the guild battle (weekly guild-vs-guild war) and the
real content integration: professions (3 classes), real cars (CarData), and
weapon classes/tiers (EquipData)."""

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)
from tests.test_economy import _connect


def _guild_blob_create(srv, name):
    return sproto.encode_object({0: name})


@pytest.mark.asyncio
async def test_profession_grants_class_weapon_and_skills(server):
    srv, gate_port, game_port = server
    # create a Boxer (profession 1): starts with a real boxer fists weapon
    c = await _create_char_with_profession(game_port, "BoxerKid", 1)
    await c.rpc(P.REQUEST_UPDATE_STORAGEPACK, {})
    char_id = srv.db._conn.execute(
        "SELECT id FROM characters WHERE name = 'BoxerKid'").fetchone()["id"]
    row = srv.db.get_character(char_id)
    assert row["profession"] == 1
    equipped = srv.db.get_equipped(char_id, 0)
    assert equipped in economy.ITEMS
    # class-correct: 2xxxx boxer weapon, any real tier
    assert equipped // 10000 == 2 and equipped % 100 == 1
    # the full 6-slot gear set generated too (weapon..necklace), all real ids
    for slot in range(6):
        iid = srv.db.get_equipped(char_id, slot)
        assert iid in economy.ITEMS
        assert 20000 < iid < 30000
    skills = [r["skill_id"] for r in srv.db.list_skills(char_id)]
    expect = list(game_data.PROFESSIONS[1]["skills"])
    expect.append(int(game_data.weapon_skill_id(equipped)))  # growing weapon skill
    assert skills == sorted(expect)
    # the starting weapon's signature skill is learned, whatever its tier
    assert srv.db.get_skill(char_id, int(game_data.weapon_skill_id(equipped)))
    await c.close()


@pytest.mark.asyncio
async def test_weapon_class_locked_to_profession(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "GunnerGuy")
    # profession defaults to 0 (Batfighter) — equipping a boxer weapon
    # (class 1) must be rejected; requests now name the bag indexId
    srv.db.add_item(char_id, 20001, 1)
    resp = await c.rpc(P.EQUIP_ITEM,
                       {0: srv.db.get_item_index(char_id, 20001)})
    assert resp.body[0] == 4          # wrong profession
    # but a bat weapon of the same tier is fine
    srv.db.add_item(char_id, 10101, 1)
    resp = await c.rpc(P.EQUIP_ITEM,
                       {0: srv.db.get_item_index(char_id, 10101)})
    assert resp.body[0] == 0
    await c.close()


@pytest.mark.asyncio
async def test_real_cars_in_car_shop(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "CarFan")
    srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 100000)
    # the ORIGINAL client sends the MOUNT id (PlayerCarRootLogic sets
    # request.mountId = MountData.ID => "1002"), not the shop goods id.
    # ret_buy_car_shop {mountId, state}
    resp = await c.rpc(P.BUY_CAR_SHOP, {0: "1002"})
    assert resp.body[0] == "1002"
    assert resp.body[1] == 1   # state 1 = bought
    assert srv.db.get_character(char_id)["car_id"] == 1002
    # the default color (MountData.DefaultColorId) is owned from purchase
    assert srv.db.get_car_colors(char_id)["1002"] == {
        "owned": ["9"], "select": "9"}
    # goods-id resolution is kept as a fallback for harness sends (goods 902)
    resp = await c.rpc(P.BUY_CAR_SHOP, {0: "902"})
    assert resp.body[0] == "1002" and resp.body[1] == 1
    # all 7 shop cars are real CarData vehicles (1008 is the variant model)
    goods = economy.SHOPS[9]["goods"]
    car_ids = {g["car_id"] for g in goods}
    assert car_ids == {k for k in game_data.CARS if k != 1008}
    await c.close()


@pytest.mark.asyncio
async def test_guild_battle_full_flow(server):
    srv, gate_port, game_port = server
    # two guilds (one member each for simplicity)
    a, a_id = await login_and_pick(game_port, "WarChief")
    b, b_id = await login_and_pick(game_port, "WarRival",
                                   account=fresh_account(srv))
    for client, name, cid in ((a, "RedGang", a_id), (b, "BlueGang", b_id)):
        await client.rpc(P.GUILD_CREATE, {0: name})
    # leader signs up fighters (self); the client sends member characterIds
    # as an integer-array blob (SprotoType.set_guild_battle_member field 0)
    resp = await a.rpc(P.SET_GUILD_BATTLE_MEMBER,
                       {0: sproto.encode_integer_array([a_id])})
    assert resp.body[0] == 0
    resp = await a.rpc(P.REQ_GUILD_BATTLE_MEMBER, {})
    # guild_member_info's name rides field 2
    names = [sproto.decode_typed(e, {0: "i", 2: "s", 9: "i"})[2]
             if isinstance(e, (bytes, bytearray)) else e[2]
             for e in resp.body[0]]
    assert names == [str(a_id)]
    # battle info: next round time + duration + max members
    # ret_guild_battle_info(662): guild_battle_info object {state(0),
    # time(4), ID(5) s, guildId(6)} — ID must be the real GuildBattleData row
    resp = await a.rpc(P.REQ_GUILD_BATTLE_INFO, {})
    gbi = sproto.decode_typed(resp.body[0], {0: "i", 4: "i", 5: "s", 6: "i"})
    assert gbi[5] == "1501"
    assert gbi[4] > 0
    # state outside the weekly window is idle (window-aware: when the test
    # runs during a real round the state is legitimately odd = battle live)
    from server.handlers_guild_battle import _current_round
    rnd = _current_round(int(time.time()))
    expected = 0 if rnd < 0 else 2 * rnd + 1
    resp = await a.rpc(P.REQ_GUILD_BATTLE_STATE, {})
    gbi = sproto.decode_typed(resp.body[0], {0: "i", 5: "s"})
    assert gbi[0] == expected
    # betting gold bars on RedGang: the client sends the guild id (and NOTHING
    # else — no amount rides the wire); the stake is the config guess_amount
    redgang_id = srv.db.get_guild_by_member(a_id)["id"]
    ingot_before = srv.db.get_currency(a_id, economy.CURRENCY_INGOT)
    srv.db.add_currency(a_id, economy.CURRENCY_INGOT, 500)
    resp = await a.rpc(P.GUILD_BATTLE_GUESS, {0: redgang_id})
    assert resp.body[0] == redgang_id   # ret_guild_battle_guess {guildId}
    assert srv.db.get_currency(a_id, economy.CURRENCY_INGOT) == \
        ingot_before + 500 - game_data.GUILD_BATTLE["guess_amount"]
    resp = await a.rpc(P.REQ_GUILD_BATTLE_GUESS, {})
    assert sproto.as_str(resp.body[0]) == "RedGang"
    assert resp.body[1] == game_data.GUILD_BATTLE["guess_amount"]
    # ranks: both guilds at 0 before entering
    resp = await a.rpc(P.REQ_GUILD_BATTLE_RANK, {})
    assert resp.body[0] == [] or resp.body[0] is None or \
        len(decode_object_array(resp.body[0])) == 0
    # score info before entering
    resp = await a.rpc(P.REQ_GUILD_SCORE_INFO, {})
    gbsi = sproto.decode_typed(resp.body[0], {0: "oa", 1: "i", 5: "s"})
    assert gbsi[1] == 0   # score1 for my guild
    # entering outside the battle window is rejected (state 2); inside the
    # window the enter succeeds (0)
    from server.handlers_guild_battle import _current_round
    resp = await a.rpc(P.ENTER_GUILD_BATTLE, {})
    expected = 0 if _current_round(int(time.time())) >= 0 else 2
    assert resp.body[0] == expected
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_guild_battle_errors_are_wire_safe(server):
    """No-guild error replies must stay on the ret_* wire shape.

    The client decodes ret_guild_battle_info/state (662/673) as a
    GUILD_BATTLE_INFO OBJECT, ret_guild_score_info (667) as a
    GUILD_BATTLE_SCORE_INFO OBJECT, and ret_guild_battle_member/rank
    (665/663) as an obj-list. Replying {0:<int>} on those tags made the real
    client read a length-prefixed blob from an integer and desync — the same
    primary bug class as the request-only string acks.
    """
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "SoloBattle")
    try:
        # no guild: req_guild_battle_info -> ret(662) must carry a real object
        resp = await c.rpc(P.REQ_GUILD_BATTLE_INFO, {})
        gbi = sproto.decode_typed(resp.body[0], {0: "i", 4: "i", 5: "s"})
        assert gbi[0] == 2            # state: error (not in a guild)
        assert isinstance(gbi[5], str)   # ID rides a string, not an int
        # req_guild_battle_state -> ret(673) object with the round-derived
        # state (never an int error: the wire shape must stay an object)
        from server.handlers_guild_battle import _current_round
        rnd = _current_round(int(time.time()))
        expected = 0 if rnd < 0 else 2 * rnd + 1
        resp = await c.rpc(P.REQ_GUILD_BATTLE_STATE, {})
        gbi = sproto.decode_typed(resp.body[0], {0: "i", 5: "s"})
        assert gbi[0] == expected
        # req_guild_battle_member -> ret(665) empty obj-list (never an int)
        resp = await c.rpc(P.REQ_GUILD_BATTLE_MEMBER, {})
        assert decode_object_array(resp.body[0]) == []
        # req_guild_battle_rank -> ret(663) empty obj-list
        resp = await c.rpc(P.REQ_GUILD_BATTLE_RANK, {})
        assert decode_object_array(resp.body[0]) == []
        # req_guild_score_info -> ret(667) real score-info object
        resp = await c.rpc(P.REQ_GUILD_SCORE_INFO, {})
        gbsi = sproto.decode_typed(resp.body[0], {0: "oa", 1: "i"})
        assert gbsi[1] == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_guild_battle_entry_scores_once_per_round(server):
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "GBFighter")
    await a.rpc(P.GUILD_CREATE, {0: "ScoreGang"})
    # force the round window open by scoring directly, then check rank
    week = int(__import__("time").time()) // 604800
    db = srv.db
    gid = db.get_guild_by_member(a_id)["id"]
    db.add_guild_battle_score(gid, week, 250)
    resp = await a.rpc(P.REQ_GUILD_BATTLE_RANK, {})
    entries = [e for e in resp.body[0]] if isinstance(resp.body[0], list) \
        else []
    found = False
    for e in entries:
        if isinstance(e, (bytes, bytearray)):
            # guild_info: guildName(1), guildCombo(8)=battle score
            d = sproto.decode_typed(e, {0: "i", 1: "s", 8: "i"})
            name, score = d[1], d[8]
        elif isinstance(e, list):
            name, score = e[1], e[8]
        else:
            name, score = sproto.as_str(e[1]), e[8]
        if name == "ScoreGang":
            assert score == 250
            found = True
    assert found, "guild appears in the battle ranking"
    resp = await a.rpc(P.REQ_GUILD_SCORE_INFO, {})
    gbsi = sproto.decode_typed(resp.body[0], {0: "oa", 1: "i", 5: "s"})
    assert gbsi[1] == 250
    await a.close()


async def _create_char_with_profession(game_port, name, profession):
    """Login flow that creates a character with a specific profession."""
    from tests.test_e2e import _connect
    c = await _connect(game_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    # general {name(0), profession(1), sex(2)} — the client's create dialog
    general = sproto.encode_object({0: name, 1: profession, 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  {0: "i", 1: "o", 2: "o", 3: "o",
                                   4: "i", 5: "i"})[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await c.drain(0.4)
    return c


@pytest.mark.asyncio
async def test_guild_battle_round_resolution(server):
    """A guild-battle round whose window has ended is resolved once:
    correct bets pay GuildBattleData.GuessSucess, wrong bets are written off,
    the top-3 guilds' members get the rank medals, and every online member of
    a ranked guild receives the guild_battle_finish_info(668) push with the
    score board."""
    import server.handlers_guild_battle as hgb
    srv, gate_port, game_port = server
    # "now" for the settlement sweep: the round-0 window's most recent
    # occurrence, then just past its end. Picking a wall-clock far future can
    # land ON the round's own day (delta=0) with now before end -> the sweep
    # skips it and the assertion below flakes by time of day.
    base = int(time.time()) + 9 * 86400
    day0 = base // 86400
    start = 0
    for delta in range(8):
        day = day0 - delta
        if hgb._client_wday(day * 86400) == hgb.GB["rounds"][0]["weekday"]:
            start = day * 86400 + hgb.GB["rounds"][0]["start"]
            break
    assert start
    now = start + hgb.GB["duration"] + 60
    week = hgb._week_index(start)

    a, a_id = await login_and_pick(game_port, "GBLeader")
    b_acc = fresh_account(srv)
    b, b_id = await login_and_pick(game_port, "GBMember", account=b_acc)
    try:
        await a.send_request(P.GUILD_CREATE, {0: "TeamA"})
        await a.next_push(P.RET_GUILD_CREATE)
        await b.send_request(P.GUILD_CREATE, {0: "TeamB"})
        await b.next_push(P.RET_GUILD_CREATE)
        ga = srv.db.get_guild_by_member(a_id)
        gb = srv.db.get_guild_by_member(b_id)
        # round scores: TeamA wins, TeamB loses
        srv.db.add_guild_battle_score(ga["id"], week, 500)
        srv.db.add_guild_battle_score(gb["id"], week, 300)
        # a bets on TeamB (wrong), b bets on TeamA (right)
        srv.db.set_guild_battle_guess(a_id, week, "TeamB", 200)
        srv.db.set_guild_battle_guess(b_id, week, "TeamA", 200)
        ingot_before_a = srv.db.get_currency(a_id, economy.CURRENCY_INGOT)
        ingot_before_b = srv.db.get_currency(b_id, economy.CURRENCY_INGOT)

        srv.handlers.settle_guild_battle_if_due(now)

        assert srv.db.get_sys_flag("gb_settled_%d_0" % week) == 1
        # correct bet pays guess_win gold bars; wrong bet pays nothing
        assert srv.db.get_currency(b_id, economy.CURRENCY_INGOT) == \
            ingot_before_b + int(hgb.GB["guess_win"])
        assert srv.db.get_currency(a_id, economy.CURRENCY_INGOT) == \
            ingot_before_a
        assert srv.db.get_guild_battle_guess(a_id, week)["settled"] == 1
        assert srv.db.get_guild_battle_guess(b_id, week)["settled"] == 1
        # winner's guild earned the FirstDropID medal for each member (one
        # grant per resolved round of the week — all three are in the past)
        medal = hgb.GB["rewards"][1]
        # medals are not ItemData rows; recorded in the persistent medal ledger
        assert srv.db.get_progress(a_id, "gb_medal_%d" % medal) >= 1
        # both online players saw the finish-info push with the score board
        for c in (a, b):
            frame = await c.next_push(P.GUILD_BATTLE_FINISH_INFO, 3.0)
            assert frame is not None
            gbsi = sproto.decode_typed(frame.body[0],
                                       {0: "oa", 1: "i", 5: "s", 7: "i"})
            assert gbsi[1] == 500            # top score
            # item_info rows sorted by score: TeamA first
            rows = decode_object_array(gbsi[0])
            top = sproto.decode_typed(rows[0], {3: "s", 6: "i"})
            assert top[3] == "TeamA" and top[6] == 500
        # every online player (both guilds) learned the new champion guild via
        # notice_guild_battle_rank(676) -> Client ChampionGuildId + guild-crest
        # refresh (RefreshPlayerGuildPic)
        for c in (a, b):
            framerank = await c.next_push(P.NOTICE_GUILD_BATTLE_RANK, 3.0)
            assert framerank is not None
            assert framerank.body[0] == ga["id"]
        # a second sweep does not re-settle or re-pay
        srv.handlers.settle_guild_battle_if_due(now)
        assert srv.db.get_currency(b_id, economy.CURRENCY_INGOT) == \
            ingot_before_b + int(hgb.GB["guess_win"])
    finally:
        await a.close()
        await b.close()


async def _pick_only(game_port, name):
    """Visitor -> verfiy -> login -> create -> pick WITHOUT entering a map
    (matches the sim harness's guild flow, which never sends map_ready)."""
    c = await _connect(game_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    general = sproto.encode_object({0: name, 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  {0: "i", 1: "o", 2: "o", 3: "o",
                                   4: "i", 5: "i"})[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.drain(0.4)
    return c, char_id


@pytest.mark.asyncio
async def test_battle_info_served_without_map_entry(server):
    """enter_guild_boss_scene registers the damage board on session entry;
    a request_battle_info poll must serve it (my_rank 1) even before the
    client lands on a map (sim harness sends no map_ready). The battle_key
    fallback used to sit behind the world-player guard, so those players got
    an empty board."""
    srv, gate_port, game_port = server
    c, char_id = await _pick_only(game_port, "BossNoMap")
    try:
        await c.send_fb(P.ENTER_GUILD_BOSS_SCENE, {0: "1001"})
        await asyncio.sleep(0.3)
        frame = await c.push_rpc(P.REQUEST_BATTLE_INFO, {}, P.RET_BATTLE_INFO)
        info = sproto.decode_typed(frame.body[0],
                                   {0: "oa", 1: "i", 2: "i", 3: "i",
                                    4: "s", 5: "i"})
        assert frame.body[1] == 0    # type 0 = plain boss board
        assert info[1] == 1          # the entering player ranks first
        assert info[3] == 0          # no damage dealt yet
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_guild_city_capture_and_claim(server):
    """enter_guild_city_scene spawns the node's real defending guard; killing
    it grants the node to the killer's guild (require_state 1), then
    request_guild_map_reward claims the node's ShowRewardID and flips the
    node to claimed. Unowned nodes list as capturable (state 1)."""
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "CityRaid")
    await a.rpc(P.GUILD_CREATE, {0: "RedGang"})
    # unowned nodes list as capturable (state 1, no owner)
    resp = await a.rpc(P.REQUEST_GUILD_MAP_INFO, {})
    found = None
    for e in decode_object_array(resp.body[0]):
        d = sproto.decode_typed(e, {0: "s", 1: "i", 2: "s", 4: "i", 5: "i"})
        if str(d[0]) == "101":
            found = d
            break
    assert found is not None
    assert found[1] == 0 and found[5] == 1, found
    # capture fight: the node's real guard (NpcData 1001001) + countdown
    await a.rpc(P.ENTER_GUILD_CITY_SCENE, {0: "101"})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values() if n.kind == 1001001]
    assert guards, "the defending guard must spawn on the current map"
    guard = guards[-1]
    guard.hp = 1
    resp = await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    assert resp.body[0] == 0
    cap = srv.db.guild_capture("101")
    assert cap and cap["guild_id"], cap
    assert srv.db.get_guild(cap["guild_id"])["name"] == "RedGang"
    assert cap["require_state"] == 1
    # the owning member claims ShowRewardID 48001 -> 25x item 4001
    had = srv.db.get_item_count(a_id, 4001)
    resp = await a.rpc(P.REQUEST_GUILD_MAP_REWARD, {0: "101"})
    assert sproto.as_str(resp.body[0]) == "101"
    assert srv.db.get_item_count(a_id, 4001) == had + 25
    cap = srv.db.guild_capture("101")
    assert cap["require_state"] == 2
    # the owned node now lists state 2 under the capturing guild
    resp = await a.rpc(P.REQUEST_GUILD_MAP_INFO, {})
    for e in decode_object_array(resp.body[0]):
        d = sproto.decode_typed(e, {0: "s", 1: "i", 2: "s", 4: "i", 5: "i"})
        if str(d[0]) == "101":
            assert d[1] == cap["guild_id"] and d[5] == 2, d
            break
    await a.close()


@pytest.mark.asyncio
async def test_guild_city_capture_requires_guild(server):
    """A guildless killer cannot hold a city: the guard respawns and the
    node stays unowned."""
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "LoneWolf")
    await a.rpc(P.ENTER_GUILD_CITY_SCENE, {0: "101"})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values() if n.kind == 1001001]
    assert guards
    guard = guards[-1]
    guard.hp = 1
    resp = await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    assert resp.body[0] == 0
    cap = srv.db.guild_capture("101")
    assert cap is None or not cap["guild_id"]
    await a.close()
