"""End-to-end mission/shop tests: drive accept -> buy -> complete through the
real server using the provisional economy protocol."""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import handlers
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)


async def login_and_pick(game_port, name, account=None):
    """Visitor -> verfiy -> login -> create -> pick -> enter map.

    With `account=(id, key)` the helper emulates a second device that already
    has a saved account: it logs in via `verfiy` directly instead of `visitor`
    (visitor now returns the stable/main account, so distinct players must be
    minted with their own accounts)."""
    c = await _connect(game_port)
    if account is None:
        resp = await c.rpc(P.VISITOR, {})
        account_id = sproto.as_str(resp.body[0])
        key = sproto.as_str(resp.body[1])
    else:
        account_id, key = str(account[0]), account[1]
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    general = sproto.encode_object({0: name, 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    # response carries a character_overview {id(0), ...}
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  {0: "i", 1: "o", 2: "o", 3: "o",
                                   4: "i", 5: "i"})[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    # drain the post-enter push burst (aoi_add, npc_create, sync_skill_info,
    # storage sync) so subsequent rpc() calls see their own responses
    await c.drain(0.4)
    return c, char_id


def fresh_account(srv):
    """Mint a distinct account for a second player in a multi-player test."""
    return srv.db.create_account()


def decode_object_array(blob) -> list:
    if isinstance(blob, list):
        return [sproto.as_bytes(e) for e in blob]
    blob = sproto.as_bytes(blob)
    total = int.from_bytes(blob[0:4], "little")
    off = 4
    out = []
    while off < 4 + total:
        n = int.from_bytes(blob[off:off + 4], "little")
        off += 4
        out.append(blob[off:off + n])
        off += n
    return out


@pytest.mark.asyncio
async def test_shop_list_and_buy(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Shopper")

    # the real TOOL_SHOP: ShopData Shop=0 rows (potions/tools). The first
    # goods row is the unbounded 金条*100 bundle (item 5006, 100 diamond) —
    # no level window, so the dev server's level-80 characters can buy it.
    good = economy.SHOPS[0]["goods"][0]
    assert good["goods_id"] == 10001
    srv.db.add_currency(char_id, good["currency"], 80)  # 20 diamond -> 100

    # ask shop list: ret_ask_shop_list {type(0), curPage(1), maxPage(2),
    # shop_list(3), subType(4)} (SprotoType.ret_ask_shop_list.request)
    resp = await c.push_rpc(P.ASK_SHOP_LIST, {0: 0}, P.RET_ASK_SHOP_LIST)
    assert resp.body[0] == 0
    assert resp.body[1] == 1
    goods = [sproto.decode_typed(g, {0: "s", 1: "s", 2: "i", 3: "i",
                                     4: "i", 5: "i", 6: "i", 7: "i",
                                     8: "i"})
             for g in decode_object_array(resp.body[3])]
    assert any(int(g[0]) == good["goods_id"] for g in goods)

    diamond_before = srv.db.get_currency(char_id, good["currency"])
    item_before = srv.db.get_item_count(char_id, good["item_id"])

    # buy: the result is the pushed ret_buy_shop_item(652) with state(0)
    resp = await c.rpc(P.BUY_SHOP_ITEM, {0: str(good["goods_id"]), 1: 1})
    assert resp is not None and resp.body[0] == 0, "purchase must succeed"

    assert srv.db.get_currency(char_id, good["currency"]) == \
        diamond_before - good["price"]
    assert srv.db.get_item_count(char_id, good["item_id"]) == \
        item_before + good["count"]

    # buying more than the balance can afford must fail with errno 3
    resp = await c.rpc(P.BUY_SHOP_ITEM, {0: str(good["goods_id"]), 1: 100000})
    assert resp is not None and resp.body[0] == 3
    # the error frame MUST still carry a shop_item whose ItemID is a REAL
    # ItemData row: ret_buy_shop_item_handler dereferences shop_item.ItemID
    # via DataManager.GetItemDataByID unguarded (a missing/invalid ItemID
    # null-refs the client instead of failing the purchase gracefully).
    item = sproto.decode_typed(sproto.as_bytes(resp.body[1]),
                               {0: "s", 1: "s", 2: "i", 3: "i", 4: "i",
                                5: "i", 6: "i", 7: "i", 8: "i", 9: "i"})
    assert item[1] == str(good["item_id"]), item
    assert item[1] in _real_item_ids(), item

    await c.close()


def _real_item_ids() -> set:
    from server import game_data as GD
    return {str(r.get("ID")) for r in GD.game_tables().get("ItemData") or []}


@pytest.mark.asyncio
async def test_buy_shop_error_paths_carry_real_shop_item(server):
    """Every ret_buy_shop_item(652) error branch must include a shop_item
    blob referencing a real ItemData row, so the client's unguarded
    GetItemDataByID(shop_item.ItemID) never null-refs on a failed buy."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "ShopErr")

    # state 2: unknown goods id -> fallback real row (1_001 cash)
    resp = await c.rpc(P.BUY_SHOP_ITEM, {0: "424242", 1: 1})
    assert resp is not None and resp.body[0] == 2
    item = sproto.decode_typed(sproto.as_bytes(resp.body[1]),
                               {0: "s", 1: "s", 2: "i", 3: "i", 4: "i",
                                5: "i", 6: "i", 7: "i", 8: "i", 9: "i"})
    assert item[1] == "1001" and item[1] in _real_item_ids(), item

    # state 4: per-day purchase cap reached (goods 10009: limit 1, ingot,
    # min_level 8). The python server starts chars at level 1, so first bump
    # the character to the goods' level window.
    cap = economy.goods_by_id(10009)
    srv.db.add_exp(char_id, 10_000_000)
    srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 1000)
    resp = await c.rpc(P.BUY_SHOP_ITEM, {0: "10009", 1: 1})
    assert resp is not None and resp.body[0] == 0, "first capped buy succeeds"
    resp = await c.rpc(P.BUY_SHOP_ITEM, {0: "10009", 1: 1})
    assert resp is not None and resp.body[0] == 4, "second buy hits the cap"
    item = sproto.decode_typed(sproto.as_bytes(resp.body[1]),
                               {0: "s", 1: "s", 2: "i", 3: "i", 4: "i",
                                5: "i", 6: "i", 7: "i", 8: "i", 9: "i"})
    assert item[1] == str(cap["item_id"]) and item[1] in _real_item_ids(), item

    await c.close()


@pytest.mark.asyncio
async def test_mission_accept_buy_complete_flow(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Quester")

    mission_id = 1001   # type=buy, 9001 (紧急止血药) x2 -> next 1002
    mdef = economy.MISSIONS[mission_id]
    # the mission's item is sold by the cheap legacy potion good (101) too;
    # goods_by_id(101) keeps the flow independent of the expensive real rows.
    good = economy.goods_by_id(101)
    assert good["item_id"] == mdef["item_id"]

    # accept; the result is pushed as ret_accept_mission(520) {missionId s, quality, ret}
    resp = await c.push_rpc(P.ACCEPT_MISSION, {0: str(mission_id)}, P.RET_ACCEPT_MISSION)
    assert resp.body[2] == 0
    assert srv.db.get_mission(char_id, mission_id) is not None

    # duplicate accept rejected
    resp = await c.push_rpc(P.ACCEPT_MISSION, {0: str(mission_id)}, P.RET_ACCEPT_MISSION)
    assert resp.body[2] == 3

    # completing before the objective is met must fail
    resp = await c.push_rpc(P.COMPLETE_MISSION, {0: str(mission_id)}, P.RET_COMPLETE_MISSION)
    assert resp.body[1] == 3

    # buy enough to satisfy the mission (2x item 1 -> two purchases)
    for _ in range(mdef["count"] // good["count"] + mdef["count"] % good["count"]):
        resp = await c.rpc(P.BUY_SHOP_ITEM, {0: str(good["goods_id"]), 1: 1})
        assert resp is not None and resp.body[0] == 0

    mrow = srv.db.get_mission(char_id, mission_id)
    assert mrow["progress"] >= mdef["count"]
    assert mrow["state"] == 1, "mission should auto-complete to claimable"

    # claim the reward
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    diamond_before = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    resp = await c.push_rpc(P.COMPLETE_MISSION, {0: str(mission_id)}, P.RET_COMPLETE_MISSION)
    assert resp.body[1] == 0

    reward = mdef["reward"]
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        gold_before + reward["gold"]
    assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
        diamond_before + reward["diamond"]
    for item_id, cnt in reward["items"].items():
        assert srv.db.get_item_count(char_id, item_id) >= cnt

    # mission is gone after completion; chained mission accepted
    assert srv.db.get_mission(char_id, mission_id) is None
    assert srv.db.get_mission(char_id, mdef["next"]) is not None

    # abandon the chained mission
    resp = await c.push_rpc(P.ABANDON_MISSION, {0: str(mdef["next"])}, P.RET_ABANDON_MISSION)
    assert resp.body[1] == 0
    assert srv.db.get_mission(char_id, mdef["next"]) is None

    await c.close()


@pytest.mark.asyncio
async def test_visit_mission_completes_on_map_entry(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Visitor")

    mission_id = 2001   # type=visit map "1"
    resp = await c.push_rpc(P.ACCEPT_MISSION, {0: str(mission_id)}, P.RET_ACCEPT_MISSION)
    assert resp.body[2] == 0

    # a move inside the target map advances the mission (move has no ack;
    # the server answers with a sync_mission push)
    pos = sproto.encode_object({0: 100, 1: 0, 2: 200, 3: 90})
    await c.send_request(P.MOVE, {0: pos, 1: 1, 2: 1, 3: 0})
    await asyncio.sleep(0.5)

    mrow = srv.db.get_mission(char_id, mission_id)
    assert mrow is not None
    assert mrow["progress"] >= 1
    assert mrow["state"] == 1, "visit mission should complete after moving"

    resp = await c.push_rpc(P.COMPLETE_MISSION, {0: str(mission_id)}, P.RET_COMPLETE_MISSION)
    assert resp.body[1] == 0
    assert srv.db.get_mission(char_id, mission_id) is None

    await c.close()


@pytest.mark.asyncio
async def test_use_item_consumes_from_backpack(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PotionDrinker")

    srv.db.add_item(char_id, 1, 3)   # 3x Health Potion
    idx = srv.db.get_item_index(char_id, 1)

    resp = await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)
    assert resp.body[0] == 1
    assert srv.db.get_item_count(char_id, 1) == 2

    # SprotoType.use_item field 1 is x (placement position), never a count:
    # a use always consumes exactly one item.
    await c.push_rpc(P.USE_ITEM, {0: idx, 1: 99}, P.RET_USE_ITEM)
    assert srv.db.get_item_count(char_id, 1) == 1

    # a bogus index fails defensively
    resp = await c.push_rpc(P.USE_ITEM, {0: 999999}, P.RET_USE_ITEM)
    assert resp.body[0] == 0
    assert srv.db.get_item_count(char_id, 1) == 1

    await c.close()


@pytest.mark.asyncio
async def test_use_item_grants_currency_and_heals(server):
    """Use-item effects come from the real ItemData Function (use_effect):
    potions (type 3/27) restore HP, coin/gold packs (7/8) bank currency."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PackWrangler")
    db = srv.db

    # HP potion 9001 (ItemType 3, Function=30000): heal capped at max_hp
    db.add_item(char_id, 9001, 2)
    idx = db.get_item_index(char_id, 9001)
    _, max_hp = db.get_hp(char_id)
    db.set_hp(char_id, 1)
    resp = await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)
    assert resp.body[0] == 1
    hp, max_hp2 = db.get_hp(char_id)
    assert hp == min(1 + 30000, max_hp2)
    assert db.get_item_count(char_id, 9001) == 1

    # coin pack 5001 (ItemType 7, Function=500000): money1 += 500000
    db.add_item(char_id, 5001, 1)
    idx = db.get_item_index(char_id, 5001)
    before = db.get_currency(char_id, economy.CURRENCY_CASH)
    await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)
    assert db.get_currency(char_id, economy.CURRENCY_CASH) == before + 500000

    # gold-bar pack 5004 (ItemType 8, Function=100): ingot += 100
    db.add_item(char_id, 5004, 1)
    idx = db.get_item_index(char_id, 5004)
    before = db.get_currency(char_id, economy.CURRENCY_INGOT)
    await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)
    assert db.get_currency(char_id, economy.CURRENCY_INGOT) == before + 100

    await c.close()


@pytest.mark.asyncio
async def test_use_item_percent_potion(server):
    """POTION_2 (ItemData type 27) restores a PERCENT of max HP taken from its
    real Description ("能够回复HP总量的30%/50%/60%" for 9004-9006), not the
    Function column. Confirmed against the game's own item-localization text."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PercentDrinker")
    db = srv.db

    assert GD.potion_percent(9004) == 30
    assert GD.potion_percent(9005) == 50
    assert GD.potion_percent(9006) == 60
    assert GD.potion_percent(9001) == 0    # type-3 potion is flat

    for item_id, pct in ((9004, 30), (9005, 50), (9006, 60)):
        db.add_item(char_id, item_id, 1)
        idx = db.get_item_index(char_id, item_id)
        _, max_hp = db.get_hp(char_id)
        db.set_hp(char_id, 1)
        resp = await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)
        assert resp.body[0] == 1
        hp, max_hp2 = db.get_hp(char_id)
        assert hp == min(1 + max_hp2 * pct // 100, max_hp2)
        assert db.get_item_count(char_id, item_id) == 0

    await c.close()


@pytest.mark.asyncio
async def test_bag_sync_hides_untabbed_legacy_ids(server):
    """BackPackRootLogic.OnClickShowEquipItem -> ItemContainerTool filters the
    active Bag sub-tab by ItemData.ItemType for EVERY slot; an item whose id
    has no real ItemData row is a NullReference on tab click (the client
    freezes). _sync_backpack must therefore drop legacy fixture ids (1..40)
    from the wire while keeping their DB counts."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "BagTabs")
    srv.db.add_item(char_id, 1, 3)      # legacy Health Potion (no ItemData)
    srv.db.add_item(char_id, 9001, 2)   # real potion

    # any backpack-sync trigger works; use_item runs _sync_backpack after the
    # stack update (and restores the real potion count so it stays in the bag)
    idx = srv.db.get_item_index(char_id, 9001)
    await c.push_rpc(P.USE_ITEM, {0: idx, 1: 1}, P.RET_USE_ITEM)

    # item pack sync (611) is the CONSUMABLE container for a potion
    push = await c.next_push(P.SYNC_ITEM_PACK, timeout=3)
    assert push is not None, "bag sync must be pushed"
    blobs = decode_object_array(push.body[0])
    seen = [sproto.decode_typed(b, {1: "s"})[1] for b in blobs]
    assert "1" not in seen, "legacy fixture id must never reach the bag wire"
    assert "9001" in seen, "the real potion must still sync"

    # the fixture stack remains in the DB (server-side counts preserved)
    assert srv.db.get_item_count(char_id, 1) == 3
    assert srv.db.get_item_count(char_id, 9001) == 1
    await c.close()


@pytest.mark.asyncio
async def test_equip_shop_filters_by_class(server):
    """EQUIP_SHOP (type 1, ShopTabRootLogic) renders whatever ask_shop_list
    returns — there is NO client-side profession filter. The server must
    serve only the buyer's own armor set (EquipData.job) plus class-free
    goods (badges). A fresh char is Batfighter (profession 0), whose ShopData
    rows are the 1xxxx set (job 0); 2xxxx/3xxxx armor must not appear."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "ClassShopper")
    try:
        resp = await c.push_rpc(P.ASK_SHOP_LIST, {0: 1}, P.RET_ASK_SHOP_LIST)
        assert resp.body[0] == 1
        goods = [sproto.decode_typed(g, {0: "s", 1: "s", 2: "i", 3: "i",
                                         4: "i", 5: "i", 6: "i", 7: "i",
                                         8: "i"})
                 for g in decode_object_array(resp.body[3])]
        item_ids = [int(g[1]) for g in goods]
        assert item_ids, "equip shop must list something"
        other_armor = {g["item_id"] for g in economy.SHOPS[1]["goods"]
                       if (handlers.Handlers._sell_to_profession(
                           g["item_id"]) or 0) != 0}
        leaked = other_armor & set(item_ids)
        assert not leaked, "equip shop leaked other classes' armour: %s" % leaked
        # it still contains this class's armour (e.g. the 1xxxx head set)
        mine = {g["item_id"] for g in economy.SHOPS[1]["goods"]
                if handlers.Handlers._sell_to_profession(g["item_id"]) == 0}
        assert mine & set(item_ids), "equip shop is missing this class's armour"
    finally:
        await c.close()
