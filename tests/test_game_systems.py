"""End-to-end tests for the full game systems: NPCs/combat, equipment,
guilds, friends, mail, sign-in, skills and cars."""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import config
from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)


def _collect_pushes(c, want_type, want_count=1, timeout=5.0):
    """Read frames until we've seen `want_count` pushes of `want_type`."""
    got = []
    async def run():
        while len(got) < want_count:
            data = await asyncio.wait_for(c.reader.read(8192), timeout)
            if not data:
                break
            for payload in c.decoder.feed(data):
                frame = P.parse_frame(payload, response=True)
                if frame.type == want_type and frame.session is None:
                    got.append(frame)
    try:
        asyncio.get_event_loop().run_until_complete(run()) if False else None
    except Exception:
        pass
    return got


@pytest.mark.asyncio
async def test_npcs_are_created_on_map_entry(server):
    srv, gate_port, game_port = server
    c = await _connect(game_port)
    # do the login manually so we can watch the npc_create burst
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    await c.rpc(P.LOGIN, {0: resp.body[1], 1: account_id})
    general = sproto.encode_object({0: "NpcWatcher", 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  {0: "i", 1: "o", 2: "o", 3: "o",
                                   4: "i", 5: "i"})[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.send_request(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    # read the push burst: response + npc_create per NPC
    try:
        npc_frames = []
        for _ in range(10):
            data = await asyncio.wait_for(c.reader.read(8192), 5)
            for payload in c.decoder.feed(data):
                frame = P.parse_frame(payload, response=True)
                if frame.type == P.NPC_CREATE:
                    # client's real SprotoType.npc_attribute:
                    # id(0) int, npcdataid(1) STRING, hp(2), max_hp(3),
                    # atk(4), ..., x(15), z(16), o(17), level(18)
                    npc_frames.append(sproto.decode_typed(
                        sproto.as_bytes(frame.body[0]),
                        {0: "i", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i",
                         15: "i", 16: "i", 17: "i", 18: "i"}))
            if len(npc_frames) >= \
                    len(economy.NPC_SPAWNS[economy.MAIN_CITY_MAP]):
                break
        spawn_kinds = [e[0]
                       for e in economy.NPC_SPAWNS[economy.MAIN_CITY_MAP]]
        assert len(npc_frames) == len(spawn_kinds), "all map NPCs pushed"
        # npcdataid must be a real NpcData row id (string) — an unknown id
        # makes the client's GetNpcDataByID return null and crash the load
        real_rows = {economy.NPC_KINDS[k]["npcdataid"] for k in spawn_kinds}
        assert {n[1] for n in npc_frames} == real_rows
        assert all(isinstance(n[1], str) and n[1].isdigit()
                   for n in npc_frames)
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_combat_kills_npc_and_grants_loot(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Fighter")

    npc = [n for m in srv.world.npcs.values() for n in m.values()][0]
    db = srv.db
    # give the fighter a weapon so the fight ends in a few hits
    db.add_item(char_id, 12, 1)
    db.set_equipped(char_id, 0, 12)
    gold_before = db.get_currency(char_id, economy.CURRENCY_GOLD)

    # attack until the NPC dies (its hp is server-side)
    for _ in range(50):
        resp = await c.rpc(P.ATTACK_LOCAL_NPC, {0: npc.npc_id, 1: "3"})
        if npc.hp == 0:
            break
    assert npc.hp == 0, "NPC must die after enough hits"

    row = db.get_character(char_id)
    assert row["exp"] > 0
    assert db.get_currency(char_id, economy.CURRENCY_GOLD) > gold_before
    await c.close()


@pytest.mark.asyncio
async def test_npc_counter_attack_uses_damage_board_push(server):
    """The NPC's counter-hit popup rides show_damage_board(511) (the only
    damage-board tag NetReceiver wires a handler for), with the player as
    the acceptdamge id — not accept_damge(111), which is client->server only.
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Counter")
    npc = [n for m in srv.world.npcs.values() for n in m.values()][0]
    npc.hp = 5000                      # keep it alive so the counter fires
    await c.drain(0.3)
    c.pushes.clear()

    await c.send_request(P.ATTACK_LOCAL_NPC, {0: npc.npc_id, 1: "3"})
    first = await c.next_push(P.SHOW_DAMAGE_BOARD, timeout=2.0)
    second = await c.next_push(P.SHOW_DAMAGE_BOARD, timeout=2.0)
    assert first is not None and second is not None
    assert await c.next_push(P.ACCEPT_DAMGE, timeout=0.2) is None
    # first board = the player's own hit on the NPC, second = NPC counter
    hit = sproto.decode_typed(first.body[0][0],
                              {0: "i", 1: "i", 2: "s", 3: "s", 4: "i"})
    counter = sproto.decode_typed(second.body[0][0],
                                  {0: "i", 1: "i", 2: "s", 3: "s", 4: "i"})
    assert hit[0] == npc.npc_id
    assert counter[0] == char_id and counter[1] > 0
    await c.close()


@pytest.mark.asyncio
async def test_local_npc_die_rob_car_event_acks_empty(server):
    """local_npc_die (307) is the client's ROB_CAR/TARGET_ROB_CAR mission
    event (CitySimController sends {type=2/6} with NO npcid). Field 0 is the
    STRING npcid in the request class, so the reply must be EMPTY — an int
    at tag 0 desyncs the Mono decode (read_string vs integer). The npc-miss
    shape must ack empty too, never a typed-error frame."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "CarJack")
    # rob-car event: {type: 2}, no npcid
    resp = await c.rpc(P.LOCAL_NPC_DIE, {3: 2})
    assert resp.body == {}
    # TARGET_ROB_CAR event: {type: 6}
    resp = await c.rpc(P.LOCAL_NPC_DIE, {3: 6})
    assert resp.body == {}
    # npc-death shape with a row id that is not on the world: empty ack
    resp = await c.rpc(P.LOCAL_NPC_DIE, {0: "999999", 1: 0, 2: 0, 3: 0})
    assert resp.body == {}
    await c.close()


@pytest.mark.asyncio
async def test_local_npc_die_rowid_pays_kill(server):
    """Ragdoll/pedestrian kill: ObjZombieRagdollPlayer.SendServerDieAction
    reports local_npc_die {npcid = NpcData ROW id STRING, x, z, type=0}. The
    server must resolve that row id to the spawned NPC kind and pay the loot
    (RepairMan kind 1 = npcdataid 21131 -> gold 80 / exp 40) — previously it
    looked up the row id as a server npc id, missed, and paid nothing."""
    from server import economy
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Ragdoll")
    gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    exp0 = srv.db.get_character(char_id)["exp"] or 0
    # spawn the main-city RepairMan NPCs on map 11 (fresh chars land there)
    wp = srv.world.get_player_anywhere(char_id)
    assert wp is not None
    kind = next(k for k, d in economy.NPC_KINDS.items()
                if d.get("npcdataid") == "21131")
    x, z = economy.NPC_SPAWNS["11"][0][1], economy.NPC_SPAWNS["11"][0][3]
    resp = await c.rpc(P.LOCAL_NPC_DIE, {0: "21131", 1: x, 2: z, 3: 0})
    assert resp.body == {0: 0}
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= gold0 + 80
    assert (srv.db.get_character(char_id)["exp"] or 0) >= exp0 + 40
    dead = await c.next_push(P.LOCAL_NPC_DIE, timeout=2.0)
    assert dead is not None and dead.body[0] == "21131"
    stat = await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2.0)
    assert stat is not None
    await c.close()


@pytest.mark.asyncio
async def test_equip_and_unequip_flow(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Fashionista")
    db = srv.db
    prof = db.get_character(char_id)["profession"]

    # real class-locked equipment from the APK tables
    weapon = (prof + 1) * 10000 + 1          # class weapon Lv.1
    chest = (prof + 1) * 10000 + 3           # chest
    db.add_item(char_id, weapon, 1)
    db.add_item(char_id, chest, 1)
    idx_w = db.get_item_index(char_id, weapon)
    idx_c = db.get_item_index(char_id, chest)

    resp = await c.rpc(P.EQUIP_ITEM, {0: idx_w})
    assert resp.body[0] == 0
    assert db.get_equipped(char_id, 0) == weapon
    # the worn weapon must NOT remain in the bag (bag/equip duplication bug)
    assert db.get_item_count(char_id, weapon) == 0

    resp = await c.rpc(P.EQUIP_ITEM, {0: idx_c})
    assert resp.body[0] == 0
    assert db.get_equipped(char_id, 2) == chest

    # unequip targets the worn EQUIPPACK indexId (10000 + slot)
    resp = await c.rpc(P.UNEQUIP_ITEM, {0: 10000 + 2})
    assert resp.body[0] == 0
    assert db.get_equipped(char_id, 2) is None
    assert db.get_item_count(char_id, chest) == 1

    # equipping another class' weapon fails (real EquipData job lock)
    other_weapon = ((prof + 1) % 3 + 1) * 10000 + 1
    db.add_item(char_id, other_weapon, 1)
    resp = await c.rpc(P.EQUIP_ITEM, {0: db.get_item_index(char_id, other_weapon)})
    assert resp.body[0] == 4

    # equipping an item you do not own fails
    resp = await c.rpc(P.EQUIP_ITEM, {0: 99999})
    assert resp.body[0] == 2

    await c.close()


AOI_CHAR_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 5: "o"}
AOI_OTHER_SPEC = {0: "i", 1: "i", 2: "i", 3: "i"}   # client: 3 = combValue
AOI_PROPERTY_SPEC = {13: "i", 14: "i"}


async def _aoi_comb(c, expected: int = None) -> int:
    """combValue from an aoi_update_attribute push. When `expected` is given,
    keep reading until a push matches it (skips stale spawn pushes)."""
    for _ in range(8):
        aoi = await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2)
        assert aoi is not None, "server must push aoi_update_attribute"
        # body is the request verbatim: field 0 IS the character_aoi_attribute
        char = sproto.decode_typed(sproto.as_bytes(aoi.body[0]), AOI_CHAR_SPEC)
        other = sproto.decode_typed(sproto.as_bytes(char[1]), AOI_OTHER_SPEC)
        comb = int(other[3])
        if expected is None or comb == expected:
            return comb
    raise AssertionError("no aoi_update_attribute with comb %r" % (expected,))


async def _aoi_gold(c, expected: int = None) -> int:
    """money1 (gold) carried by an aoi_update_attribute push; when `expected`
    is given, keep reading until a push carries it (skips stale spawn push)."""
    for _ in range(8):
        aoi = await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2)
        assert aoi is not None, "server must push aoi_update_attribute"
        char = sproto.decode_typed(sproto.as_bytes(aoi.body[0]), AOI_CHAR_SPEC)
        prop = sproto.decode_typed(sproto.as_bytes(char[5]), AOI_PROPERTY_SPEC)
        gold = int(prop.get(13, 0))
        if expected is None or gold == expected:
            return gold
    raise AssertionError("no aoi_update_attribute with gold %r" % (expected,))


@pytest.mark.asyncio
async def test_equip_unequip_sell_wire_sync(server):
    """The equip/unequip/sell pushes must be indexId-consistent, refresh the
    client power (combValue) in real time, and credit money on sell.

    Regression: equipped indexId (10000+slot) no longer matches the template's
    phantom ids, so unequip now clears/resets the right containers; the aoi
    attribute push carries both the updated combat value and the new gold.
    """
    srv, gate_port, game_port = server
    db = srv.db
    c, char_id = await login_and_pick(game_port, "WireSync")
    try:
        chest = db.get_equipped(char_id, 2)     # slot 2, seeded worn
        assert chest is not None

        prof = db.get_character(char_id)["profession"]
        level = db.get_character(char_id)["level"]
        comb0 = db.get_char_data(char_id)["power"]
        assert db.get_equipped(char_id, 2) == chest

        def db_power():
            eq = db.list_equipped_quality(char_id)
            am = db.list_item_attrs(char_id)
            return GD.character_attributes(level, prof, eq, am)[1]

        # --- UNEQUIP the chest via its EQUIPPACK indexId (10000+slot) -----
        resp = await c.rpc(P.UNEQUIP_ITEM, {0: 10000 + 2})
        assert resp.body[0] == 0
        assert db.get_equipped(char_id, 2) is None
        assert db.get_item_count(char_id, chest) == 1
        expect1 = db_power()
        assert expect1 < comb0, "server recomputed power must drop on unequip"
        assert db.get_char_data(char_id)["power"] == expect1

        # first update_item push: clear EQUIPPACK slot 2 (container 1)
        ui = await c.next_push(P.UPDATE_ITEM, timeout=2)
        assert ui is not None
        assert ui.body[0] == P.CONTAINER_EQUIPPACK
        assert ui.body[1] == 10000 + 2
        assert 2 not in ui.body, "equip slot must be cleared (no gameitem)"
        # second update_item push: item lands in EQUIP_BACKPACK (container 0)
        ui2 = await c.next_push(P.UPDATE_ITEM, timeout=2)
        assert ui2 is not None
        assert ui2.body[0] == P.CONTAINER_EQUIP_BACKPACK
        assert 2 in ui2.body, "bag entry must carry the moved item"
        # real-time power drops after unequip (aoi_update_attribute combValue)
        comb1 = await _aoi_comb(c, expected=expect1)
        assert comb1 == expect1

        # --- EQUIP it back by its bag indexId ----------------------------
        idx = db.get_item_index(char_id, chest)
        resp = await c.rpc(P.EQUIP_ITEM, {0: idx})
        assert resp.body[0] == 0
        assert db.get_equipped(char_id, 2) == chest
        assert db.get_item_count(char_id, chest) == 0
        # EQUIPPACK set carries appraise=1 and container 1, indexId 10000+slot
        ui = await c.next_push(P.UPDATE_ITEM, timeout=2)
        if ui.body[0] == P.CONTAINER_EQUIP_BACKPACK:
            ui = await c.next_push(P.UPDATE_ITEM, timeout=2)   # bag clear first
        assert ui.body[0] == P.CONTAINER_EQUIPPACK
        assert ui.body[1] == 10000 + 2
        gm = sproto.decode_typed(sproto.as_bytes(ui.body[2]),
                                 {0: "i", 1: "s", 6: "i", 8: "i",
                                  9: "oa"})
        assert gm[1] == str(chest)
        assert gm[8] == 1, "worn item must not open the appraise prompt"
        expect2 = db_power()
        assert expect2 > expect1, "power must rise when a slot is equipped"
        assert db.get_char_data(char_id)["power"] == expect2
        comb2 = await _aoi_comb(c, expected=expect2)
        assert comb2 == expect2

        # --- SELL a consumable -> money must increase and reach the HUD ---
        db.add_item(char_id, 9001, 5)
        gold0 = db.get_currency(char_id, economy.CURRENCY_GOLD)
        sidx = db.get_item_index(char_id, 9001)
        resp = await c.rpc(P.SELL_ITEM, {0: sidx, 1: 2,
                                        2: P.CONTAINER_ITEM_BACKPACK})
        assert resp.body[0] == 0
        assert db.get_item_count(char_id, 9001) == 3
        goldu = db.get_currency(char_id, economy.CURRENCY_GOLD)
        assert goldu > gold0, "selling must increase the server gold balance"
        assert await _aoi_gold(c, expected=goldu) == goldu, \
            "client HUD gold must follow"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_new_character_gets_full_outfit_and_real_power(server):
    """User-reported bugs: full armor set (not just weapon), equip-flawless
    bag (no worn item duplicated), appraise reveals attrs with a consistent
    quality, and character power == the sum of the per-item combat values."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Outfitter")
    db = srv.db
    prof = db.get_character(char_id)["profession"]

    # every worn slot 0..5 is filled from the real class data
    base = (prof + 1) * 10000
    for slot in range(6):
        item = db.get_equipped(char_id, slot)
        assert item is not None, "slot %d must be equipped" % slot
        assert base <= item < base + 10000
        assert item % 100 == slot + 1    # position (1..6) matches the slot

    # the worn pieces are NOT duplicated into the bag
    for slot in range(6):
        item = db.get_equipped(char_id, slot)
        assert db.get_item_count(char_id, item) == 0

    # item power from the DB == the client-side combat-value sum
    equip = db.list_equipped_quality(char_id)
    attr_map = db.list_item_attrs(char_id)
    level = db.get_character(char_id)["level"]
    _out, comb = GD.character_attributes(level, prof, equip, attr_map)
    power = db.get_char_data(char_id)["power"]
    assert power == comb, "character power must equal the item combValue sum"

    # worn gear is already appraised at seed; appraise only applies to NEW
    # backpack items, so appraising a worn slot (10000+slot) must be rejected
    db.add_currency(char_id, economy.CURRENCY_GOLD, 100000)
    resp = await c.rpc(P.EQUIP_APPRAISE, {0: 10000 + 0})
    assert resp.body[0] == 2
    await c.close()


@pytest.mark.asyncio
async def test_equip_appraise_reveals_attributes(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Appraiser")
    db = srv.db
    prof = db.get_character(char_id)["profession"]
    equipped_ids = {db.get_equipped(char_id, sl) for sl in range(6)}

    def pick_equip(slot):
        for t in range(1, 9):
            cand = (prof + 1) * 10000 + (t - 1) * 100 + slot + 1
            if cand in economy.ITEMS and cand not in equipped_ids:
                return cand
        raise AssertionError("no free equipment id for slot %d" % slot)

    weapon = pick_equip(0)
    db.add_item(char_id, weapon, 1)
    db.add_currency(char_id, economy.CURRENCY_GOLD, 100000)
    idx = db.get_item_index(char_id, weapon)

    resp = await c.rpc(P.EQUIP_APPRAISE, {0: idx})
    assert resp.body[0] == 0
    attr = db.get_item_attr(char_id, weapon)
    assert attr["appraise"] == 1
    assert attr["random_attri"]

    # appraising an item the character does not own fails
    resp = await c.rpc(P.EQUIP_APPRAISE, {0: 99999})
    assert resp.body[0] == 2

    # a fresh chest with no gold fails (fee required)
    chest = pick_equip(2)
    db.add_item(char_id, chest, 1)
    db.add_currency(char_id, economy.CURRENCY_GOLD,
                    -db.get_currency(char_id, economy.CURRENCY_GOLD))
    resp = await c.rpc(P.EQUIP_APPRAISE, {0: db.get_item_index(char_id, chest)})
    assert resp.body[0] == 3
    assert db.get_item_attr(char_id, chest)["appraise"] == 0

    await c.close()


@pytest.mark.asyncio
async def test_storagepack_put_and_take(server):
    """put/take ride the client's real request class: a single `indexId`
    field (put = the backpack row index, take = the storage row index which
    the server keys by item_id in the 550 push)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Stocker")
    srv.db.add_item(char_id, 2, 10)
    bag_index = srv.db.get_item_index(char_id, 2)

    # no count field (real client shape) -> moves exactly 1
    resp = await c.rpc(P.PUT_ITEM_STORAGEPACK, {0: bag_index})
    assert resp.body[0] == 0
    assert srv.db.get_item_count(char_id, 2) == 9
    assert srv.db.get_storage_count(char_id, 2) == 1

    # count carried explicitly (server extension) still works
    resp = await c.rpc(P.PUT_ITEM_STORAGEPACK, {0: bag_index, 1: 4})
    assert resp.body[0] == 0
    assert srv.db.get_item_count(char_id, 2) == 5
    assert srv.db.get_storage_count(char_id, 2) == 5

    # take echoes the storage row's indexId (== item_id)
    resp = await c.rpc(P.TAKE_ITEM_STORAGEPACK, {0: 2, 1: 3})
    assert resp.body[0] == 0
    assert srv.db.get_item_count(char_id, 2) == 8
    assert srv.db.get_storage_count(char_id, 2) == 2

    await c.close()


@pytest.mark.asyncio
async def test_request_storagepack_pushes_ret(server):
    """request_update_storagepack(139) must be answered by the
    ret_request_update_storagepack(550) PUSH (the client's Protocol.cs has no
    response class for 139 — only a request — and NetReceiver routes the
    storage-panel contents through the 550 handler). A session echo on 139
    would be dropped and the storage panel would stay empty."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "StorageLoad")
    srv.db.add_item(char_id, 2, 8)
    srv.db.add_storage(char_id, 2, 4)

    resp = await c.rpc(P.REQUEST_UPDATE_STORAGEPACK, {})
    assert resp is not None
    assert resp.type == P.RET_REQUEST_UPDATE_STORAGEPACK
    blobs = decode_object_array(resp.body[0])
    entries = [sproto.decode_typed(b, {0: "i", 1: "s", 5: "i"})
               for b in blobs]
    assert {e[1] for e in entries} == {"2"}
    stored = [e for e in entries if e[1] == "2"][0]
    assert stored[5] == 4, "storage stack rides gameitem.stack"
    await c.close()


@pytest.mark.asyncio
async def test_open_item_package(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Opener")
    # a REAL ItemData box: 武器包 (7300, Function 74500 -> a random weapon of
    # any profession/tier). Synthetic ids (the old "Starter Crate" 40) are
    # gone from economy.ITEMS — the client NullRefs on any non-ItemData id.
    srv.db.add_item(char_id, 7300, 1)

    # open_item_package.request field 0 is the BACKPACK row index (the
    # original client sends indexId), never the item id — validated against
    # the Mono client by the pack_open_flow sim scenario.
    idx = srv.db.get_item_index(char_id, 7300)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    contents = [sproto.decode_typed(e, {0: "s", 1: "i", 3: "i"})
                for e in decode_object_array(resp.body[0])]
    assert len(contents) == 1
    iid, count = int(contents[0][0]), contents[0][1]
    assert iid in economy.VALID_ITEM_IDS and count == 1
    assert srv.db.get_item_count(char_id, 7300) == 0
    assert srv.db.get_item_count(char_id, iid) == 1
    await c.close()


def _decode_box_items(resp):
    return {(x[0], x[1]) for x in
            (sproto.decode_typed(e, {0: "s", 1: "i", 3: "i"})
             for e in decode_object_array(resp.body[0]))}


@pytest.mark.asyncio
async def test_open_profession_pack(server):
    """open_item_package (224) on a real Batfighter装备包 (item 7000) grants a
    real Batfighter weapon (job-0 1xxxx range) — GD.box_reward resolves the
    profession/tier from the ItemData Function 74000 (base crate: any tier)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PackOpener")
    srv.db.add_item(char_id, 7000, 1)
    idx = srv.db.get_item_index(char_id, 7000)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    bat_weapons = {10001 + tier * 100 for tier in range(0, 8)}
    granted = _decode_box_items(resp)
    assert len(granted) == 1
    iid, cnt = next(iter(granted))
    assert int(iid) in bat_weapons and cnt == 1
    assert srv.db.get_item_count(char_id, 7000) == 0
    assert srv.db.get_item_count(char_id, int(iid)) == 1
    await c.close()


@pytest.mark.asyncio
async def test_open_badge_case_box(server):
    """3阶徽章宝箱 (item 9601) grants a random real tier-3 badge (BadgeData
    Lv == 3 rows), not a placeholder."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BadgeCase")
    srv.db.add_item(char_id, 9601, 3)
    idx = srv.db.get_item_index(char_id, 9601)
    tier3 = {str(r["ID"]) for r in GD.game_tables()["BadgeData"]
             if str(r.get("Lv")) == "3" and r.get("ID")}
    for _ in range(3):
        resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                                P.RET_OPEN_ITEM_PACKAGE)
        assert resp is not None
        iid, cnt = next(iter(_decode_box_items(resp)))
        assert cnt == 1 and iid in tier3
    # three opens may repeat (random); the box stack must be fully consumed
    assert srv.db.get_item_count(char_id, 9601) == 0
    await c.close()


@pytest.mark.asyncio
async def test_open_badge_pack(server):
    """Strength Badge Lv.1*10 box (item 9700) grants 10x badge 50001."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BadgePack")
    srv.db.add_item(char_id, 9700, 1)
    idx = srv.db.get_item_index(char_id, 9700)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert _decode_box_items(resp) == {("50001", 10)}
    assert srv.db.get_item_count(char_id, 9700) == 0
    assert srv.db.get_item_count(char_id, 50001) == 10
    await c.close()


@pytest.mark.asyncio
async def test_open_badge_packs_by_family(server):
    """Every badge x10 pack (9700..9708) grants ten of its family's Lv.1
    badge (Speed/Life/Calmness/Fortitude... from BadgeData, not a guess)."""
    expect = {9701: "50011", 9703: "50101", 9704: "50111",
              9706: "50201", 9707: "50211", 9708: "50221"}
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BadgeFamilies")
    for box_id, badge in expect.items():
        assert GD.box_reward(box_id) == {"items": [(badge, 10)],
                                         "exp": 0, "honor": 0}
        srv.db.add_item(char_id, box_id, 1)
        idx = srv.db.get_item_index(char_id, box_id)
        resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                                P.RET_OPEN_ITEM_PACKAGE)
        assert _decode_box_items(resp) == {(badge, 10)}
        assert srv.db.get_item_count(char_id, box_id) == 0
        assert srv.db.get_item_count(char_id, int(badge)) == 10
    await c.close()


@pytest.mark.asyncio
async def test_open_exp_course_box(server):
    """搏击训练课 (item 5011) grants 5K character EXP — the real reward amount
    from the game's ItemData localization (经验*5K)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "ExpCourse")
    srv.db.add_item(char_id, 5011, 1)
    idx = srv.db.get_item_index(char_id, 5011)
    before = srv.db.get_character(char_id)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    assert _decode_box_items(resp) == {("2001", 5000)}
    after = srv.db.get_character(char_id)
    if after["level"] == before["level"]:
        assert after["exp"] - before["exp"] == 5000
    assert srv.db.get_item_count(char_id, 5011) == 0
    await c.close()


@pytest.mark.asyncio
async def test_open_honor_cert_box(server):
    """居民的感谢信 (item 5021) grants 250 honor (Localization 荣誉
    点数*250), banked as title exp."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "HonorCert")
    srv.db.add_item(char_id, 5021, 1)
    idx = srv.db.get_item_index(char_id, 5021)
    t = srv.db.get_title(char_id)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    assert _decode_box_items(resp) == {("2002", 250)}
    t2 = srv.db.get_title(char_id)
    assert (t2["level"], t2["exp"]) == (t["level"], t["exp"] + 250)
    assert srv.db.get_item_count(char_id, 5021) == 0
    await c.close()


@pytest.mark.asyncio
async def test_open_unresolved_box_kept(server):
    """A real box whose reward cannot be derived from client data (圣诞赌博箱
    item 9800, fn 95300 — no derivable prize table) is NOT consumed — it must
    never silently vanish."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "UnresolvedBox")
    assert GD.box_reward(9800) is None    # genuinely unterivable prize
    srv.db.add_item(char_id, 9800, 2)
    idx = srv.db.get_item_index(char_id, 9800)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    assert decode_object_array(resp.body[0]) == []
    assert srv.db.get_item_count(char_id, 9800) == 2
    await c.close()


def _badge_ids():
    return {str(r["ID"]) for r in GD.game_tables().get("BadgeData", [])
            if r.get("ID")}


@pytest.mark.asyncio
async def test_open_lock_box_requires_key(server):
    """A LOCK1 box (徽章宝箱 9403) requires its matching key (ItemData FunLock
    9404) at field 1 (indexId2): without it (or with the wrong key) nothing is
    consumed; with it both the box and the key are consumed and a real badge
    is granted."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BadgeLock")
    db = srv.db
    db.add_item(char_id, 9403, 1)
    db.add_item(char_id, 9404, 1)
    box_idx = db.get_item_index(char_id, 9403)

    # no key index -> empty ret, nothing consumed
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: box_idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert decode_object_array(resp.body[0]) == []
    assert db.get_item_count(char_id, 9403) == 1
    assert db.get_item_count(char_id, 9404) == 1

    # wrong key (9402 is Mr.X box's key) -> rejected
    db.add_item(char_id, 9402, 1)
    wrong = db.get_item_index(char_id, 9402)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE,
                            {0: box_idx, 1: wrong, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert decode_object_array(resp.body[0]) == []
    assert db.get_item_count(char_id, 9403) == 1
    assert db.get_item_count(char_id, 9404) == 1
    assert db.get_item_count(char_id, 9402) == 1

    # correct key -> box + key consumed, one real badge granted
    key_idx = db.get_item_index(char_id, 9404)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE,
                            {0: box_idx, 1: key_idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    iid, cnt = next(iter(_decode_box_items(resp)))
    assert cnt == 1 and iid in _badge_ids()
    assert db.get_item_count(char_id, 9403) == 0
    assert db.get_item_count(char_id, 9404) == 0
    assert db.get_item_count(char_id, int(iid)) == 1
    await c.close()


@pytest.mark.asyncio
async def test_open_lock_key_alone_rejected(server):
    """A LOCK_KEY (21) item alone must never be consumed by open_item_package."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "LoneKey")
    srv.db.add_item(char_id, 9404, 3)
    idx = srv.db.get_item_index(char_id, 9404)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert decode_object_array(resp.body[0]) == []
    assert srv.db.get_item_count(char_id, 9404) == 3
    await c.close()


@pytest.mark.asyncio
async def test_open_assortment_weapon_pack_grants_real_weapon(server):
    """基础/进阶/豪华/超级/终极武器包 (9101..9105, fn 95401..95405): "从三种
    武器中随机获得一种武器" — the box is consumed and one real WEAPONS row of
    the pack's tier lands in the bag."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "WeaponPack")
    db = srv.db
    real = {int(iid) for iid, w in GD.WEAPONS.items()
            if int(w.get("tier", 0)) == 3}
    db.add_item(char_id, 9103, 1)
    idx = db.get_item_index(char_id, 9103)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    iid, cnt = next(iter(_decode_box_items(resp)))
    assert cnt == 1 and int(iid) in real, "tier-3 pack must grant a real tier-3 weapon"
    assert db.get_item_count(char_id, 9103) == 0
    assert db.get_item_count(char_id, int(iid)) == 1
    await c.close()


@pytest.mark.asyncio
async def test_open_star_case_with_key(server):
    """升星宝箱 (9405) + 升星钥匙 (9406) grant one real star/refine material
    (4001/4002/4003 = RefineData CostId/SaftyId rows)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "StarCase")
    db = srv.db
    db.add_item(char_id, 9405, 1)
    db.add_item(char_id, 9406, 1)
    box_idx = db.get_item_index(char_id, 9405)
    key_idx = db.get_item_index(char_id, 9406)
    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE,
                            {0: box_idx, 1: key_idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    iid, cnt = next(iter(_decode_box_items(resp)))
    assert cnt == 1 and iid in ("4001", "4002", "4003")
    assert db.get_item_count(char_id, 9405) == 0
    assert db.get_item_count(char_id, 9406) == 0
    assert db.get_item_count(char_id, int(iid)) == 1
    await c.close()


@pytest.mark.asyncio
async def test_guild_create_join_donate_buy(server):
    srv, gate_port, game_port = server
    leader, leader_id = await login_and_pick(game_port, "Don")
    member, capo_id = await login_and_pick(game_port, "Capo",
                                           account=fresh_account(srv))

    # create (real request: name(0), icon int(1), notice(2), costType(3))
    resp = await leader.push_rpc(P.GUILD_CREATE, {0: "Corleone", 1: 1}, P.RET_GUILD_CREATE)
    blob = sproto.decode_typed(resp.body[0], {0: "i", 1: "s", 6: "i"})
    guild_id = blob[0]
    g = srv.db.get_guild(guild_id)
    assert g["leader"] == "Don"

    # member joins an OPEN guild -> immediate member (job 3); the
    # ret_guild_join push carries the guild id
    resp = await member.rpc(P.GUILD_JOIN, {0: guild_id})
    assert resp.body[0] == guild_id
    member_row = srv.db.get_guild_member(guild_id, capo_id)
    assert member_row is not None and member_row["job"] == 3

    # guild info: the client requests guild_req_info {characterId}; the server
    # PUSHES ret_guild_req_info {guild_info, donate_records, all_contribute,
    # exist, contribute} (no response class on 153 — the panel's wait box is
    # only closed by the 563 push)
    info = await member.rpc(P.GUILD_REQ_INFO, {0: capo_id})
    assert info is not None and info.body[3] is True
    blob = sproto.decode_typed(info.body[0],
                               {0: "i", 1: "s", 2: "s", 3: "i", 6: "i"})
    assert blob[1] == "Corleone"

    # member list push
    resp = await member.rpc(P.REQ_GUILD_MEMBER_INFO, {0: guild_id})
    mlist = await member.next_push(P.RET_GUILD_MEMBER_INFO)
    members = decode_object_array(mlist.body[0])
    assert len(members) == 2

    # donate (option "1" = 200k cash): grants member contribution + guild exp
    srv.db.add_currency(leader_id, economy.CURRENCY_CASH, 200000)
    donate = await leader.rpc(P.GUILD_DONATE, {0: "1"})
    assert donate is not None and donate.body[0] == 0
    assert donate.body[5] >= 600, "guild exp grew"
    assert srv.db.get_guild_member(guild_id, leader_id)["contribute"] == 60

    # buy from the guild shop with guild contribution
    good = next(x for x in economy.GUILD_SHOP
                if x["currency"] == economy.CURRENCY_CONTRIBUTE)
    srv.db.add_currency(capo_id, economy.CURRENCY_CONTRIBUTE, good["price"])
    resp = await member.rpc(P.ASK_SHOP_LIST, {0: 3})
    assert resp.body[0] == 3
    goods = [sproto.decode_typed(g, {0: "s", 1: "s", 3: "i", 4: "i"})
             for g in decode_object_array(resp.body[3])]
    assert any(int(x[0]) == good["goods_id"] for x in goods)
    buy = await member.rpc(P.BUY_SHOP_ITEM,
                           {0: str(good["goods_id"]), 1: 1, 2: 3})
    assert buy is not None and buy.body[0] == 0
    assert srv.db.get_item_count(capo_id, good["item_id"]) >= good["count"]

    # search (respond {guild_info(0), rank(1)})
    resp = await member.push_rpc(P.SEARCH_GUILD, {0: "Corleone"}, P.RET_SEARCH_GUILD)
    blob = sproto.decode_typed(resp.body[0],
                               {0: "i", 1: "s", 2: "s", 3: "i", 6: "i"})
    assert blob[1] == "Corleone"

    # kick the member (characterId on the wire) -> ret_guild_kick(590)
    resp = await leader.push_rpc(P.GUILD_KICK, {0: capo_id}, P.RET_GUILD_KICK)
    assert resp.body[0] == capo_id
    assert resp.body[1] is True
    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_friends_flow(server):
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "FriendA")
    b, b_id = await login_and_pick(game_port, "FriendB",
                                   account=fresh_account(srv))
    # b's arrival generates an aoi_add push on a; drain it
    await a.drain(0.4)

    # the client sends the target characterId, not a name
    # add_friend has no client SetResponse: ret_add_friend (533) is a PUSH.
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    push = await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    assert push is not None
    fr = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                             {0: "i", 1: "i", 2: "s", 3: "i"})
    assert fr[1] == b_id and fr[2] == "FriendB"
    friends = {f["friend_id"] for f in srv.db.list_friends(a_id)}
    assert b_id in friends
    # bidirectional
    friends_b = {f["friend_id"] for f in srv.db.list_friends(b_id)}
    assert a_id in friends_b

    resp = await a.rpc(P.ASK_CHARACTER_INFO, {0: b_id})
    # ask_character_info HAS a SetResponse and its field 0 is a full
    # SprotoType.character_look (general/attribute/visual/equip maps) —
    # a friend_info blob here desyncs the client's read_obj<general>.
    look = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                               {0: "i", 1: "o", 3: "o", 4: "o",
                                5: "oa", 10: "oa"})
    assert look[0] == b_id
    assert look[1] and look[3] and look[4]          # general/attribute_other/visual
    assert look[5] and look[10]                     # equip + skills maps carry data

    await a.send_request(P.DEL_FRIEND, {0: b_id})
    push = await a.next_push(P.RET_DEL_FRIEND, timeout=1.5)
    assert push is not None
    assert srv.db.list_friends(a_id) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_mail_flow(server):
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "Mailer")
    b, b_id = await login_and_pick(game_port, "MailReceiver",
                                   account=fresh_account(srv))
    await a.drain(0.4)   # aoi_add for b's arrival

    # the client sends the recipient's characterId, not a name
    resp = await a.rpc(P.SEND_MAIL, {0: b_id, 1: "Hey", 2: "Pay up"})
    assert resp.body[0] == 0

    # the online recipient is notified by a mail_update(531) push in the real
    # request layout (FriendInfo.UpdateMailData). The client's wire tags
    # (mail_update.encode/decode) are: mailId(0) sendertype(1) title(3)
    # senderTime(4) receiveId(5) readTime(6) context(7) mailState(8)
    # sortTime(9) items(10 map) expireday(11). Tag 2 is never on the wire.
    upd = await b.next_push(P.MAIL_UPDATE)
    assert upd is not None
    mu = upd.body           # flat (not wrapped): field 0 == mailId
    assert mu[1] == 5 and mu[3] == "Hey" and mu[5] == b_id
    assert mu[7] == "Pay up" and mu[8] == 0
    assert 2 not in mu

    # send_mail_box(284) is the ReportRootUILogic feedback form, NOT the
    # mailbox fetch: it has only a request class (field 0 is a string) so the
    # server acks "" and the real mailbox content rides mail_update pushes.
    resp = await b.rpc(P.SEND_MAIL_BOX, {})
    assert resp.body.get(0, "") == ""
    mail_id = mu[0]   # mailId from the mail_update push

    # MailUIRootLogic op codes: 2 = collect attachment, 1 = delete
    resp = await b.rpc(P.MAIL_OPERATION, {0: mail_id, 1: 2})
    assert resp.body[0] == 0
    assert srv.db.get_mail(b_id, mail_id)["collected"] == 1
    resp = await b.rpc(P.MAIL_OPERATION, {0: mail_id, 1: 1})
    assert resp.body[0] == 0
    assert srv.db.list_mails(b_id) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_offline_mail_delivered_on_req_offline_chat(server):
    # The mailbox has NO fetch request: FriendInfo.UserMailList is filled
    # ONLY by mail_update(531) pushes. req_offline_chat(168) is the client's
    # one-and-only init call, so persisted mails must be re-pushed there.
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "MailerOffline")
    b_acct = fresh_account(srv)
    b, b_id = await login_and_pick(game_port, "MailRecvOffline",
                                   account=b_acct)
    await a.drain(0.4)   # aoi_add for b's arrival
    await b.close()      # B goes OFFLINE before the mail arrives

    resp = await a.rpc(P.SEND_MAIL, {0: b_id, 1: "While away", 2: "Body"})
    assert resp.body[0] == 0
    assert len(srv.db.list_mails(b_id)) == 1

    # B returns and runs the init sync: the mail must be re-pushed as a
    # mail_update with the client's request layout and readTime=0/mailState=0.
    b = await _relogin_pick(game_port, b_acct, b_id, "MailRecvOffline")
    # req_offline_chat has no response class — it answers with pushes, so use
    # push_rpc and wait for the re-delivered mail_update.
    upd = await b.push_rpc(P.REQ_OFFLINE_CHAT, {}, P.MAIL_UPDATE)
    assert upd is not None
    mu = upd.body
    assert mu[1] == 5 and mu[3] == "While away" and mu[5] == b_id
    assert mu[7] == "Body" and mu[8] == 0 and mu[6] == 0

    # Marking read persists; a later relogin re-delivers it marked read so
    # the client shows it as already opened/collected.
    resp = await b.rpc(P.MAIL_OPERATION, {0: mu[0], 1: 0})
    assert resp.body[0] == 0
    assert srv.db.get_mail(b_id, mu[0])["read"] == 1
    await b.close()
    b = await _relogin_pick(game_port, b_acct, b_id, "MailRecvOffline")
    upd = await b.push_rpc(P.REQ_OFFLINE_CHAT, {}, P.MAIL_UPDATE)
    assert upd is not None and upd.body[6] == 1 and upd.body[8] == 1
    await a.close()
    await b.close()


async def _relogin_pick(game_port, account, char_id, name):
    """Reconnect with a SAVED account and pick the EXISTING character
    (skips CHARACTER_CREATE — names are unique so a second create fails)."""
    c = await _connect(game_port)
    account_id, key = str(account[0]), account[1]
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    await c.rpc(P.LOGIN, {0: resp.body[1], 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await c.drain(0.4)
    return c


def _decode_mpc_movement(body_field) -> dict:
    """Extract the movement position from a main_player_create response body
    ({0: character, 1: movement}); character's field 7 is movement."""
    mpc = sproto.decode_typed(sproto.as_bytes(body_field),
                              {0: "o", 1: "o"})
    mv = sproto.decode_typed(sproto.as_bytes(mpc[1]), {0: "o", 1: "o"})
    pos = sproto.decode_typed(sproto.as_bytes(mv[0]),
                              {0: "i", 1: "i", 2: "i", 3: "i"})
    return {"x": pos[0], "y": pos[1], "z": pos[2], "o": pos[3]}


@pytest.mark.asyncio
async def test_login_spawn_position_stable_and_persisted(server):
    """The client spawns the main player EXACTLY on the movement pos from
    main_player_create, so an all-zero DB position must resolve to the
    canonical city birth point (7007,100,5033), never to the navmesh's
    arbitrary pick for 0,0,0. A valid saved city position is restored."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PosStab")

    # fresh character: DB pos is 0,0,0 -> world entry spawns at the city birth
    resp = await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    pos = _decode_mpc_movement(resp.body[0])
    assert (pos["x"], pos["y"], pos["z"]) == (7007, 100, 5033), pos

    # a real saved city position is honored on the next entry
    srv.db.save_position(char_id, "11", 12345, 100, 6789, 90)
    resp = await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    pos = _decode_mpc_movement(resp.body[0])
    assert (pos["x"], pos["y"], pos["z"], pos["o"]) == (12345, 100, 6789, 90)

    # the LoadingScene placeholder (map "1", 0,0,0) — a teleport reset — must
    # not be sent: city entry falls back to the canonical birth point.
    srv.db.save_position(char_id, "1", 0, 0, 0, 0)
    resp = await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    pos = _decode_mpc_movement(resp.body[0])
    assert (pos["x"], pos["y"], pos["z"]) == (7007, 100, 5033), pos
    await c.close()


def test_entry_spawn_rows():
    """entry_spawn maps saved rows to valid world-entry map+pos."""
    from server.handlers import entry_spawn
    base = dict(map_id="11", pos_x=0, pos_y=0, pos_z=0, pos_o=0)
    # fresh / reset rows fall back to the city birth point
    assert entry_spawn(dict(base))[1] == dict(economy.MAIN_CITY_SPAWN)
    assert entry_spawn(dict(base, map_id="1"))[0] == economy.MAIN_CITY_MAP
    assert entry_spawn(dict(base, map_id=""))[0] == economy.MAIN_CITY_MAP
    # a copy/pvp scene save returns home, never spawns mid-dungeon
    m, p = entry_spawn(dict(base, map_id="1401", pos_x=400, pos_z=400))
    assert m == economy.MAIN_CITY_MAP and p == dict(economy.MAIN_CITY_SPAWN)
    # a valid city position is preserved
    m, p = entry_spawn(dict(base, pos_x=9000, pos_z=6000, pos_y=200, pos_o=45))
    assert m == "11" and p == {"x": 9000, "y": 200, "z": 6000, "o": 45}


@pytest.mark.asyncio
async def test_request_daily_mission_pushes_send_daily_mission(server):
    """request_daily_mission(121) has NO response class — the daily missions
    must arrive as send_daily_mission(530) pushes (ownmission {missionId,
    missionstate, missionquality, parm}), the only shape MissionManager's
    AcceptMissionSucess decodes."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DailyRunner")
    await c.drain(0.4)
    await c.send_request(P.REQUEST_DAILY_MISSION, {})
    crow = srv.db.get_character(char_id)
    level = int(crow["level"]) if crow else 1
    expected = set(str(m) for m in economy.daily_mission_ids_for_level(level))
    for _ in range(len(expected)):
        push = await c.next_push(P.SEND_DAILY_MISSION)
        assert push is not None
        om = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                                 {0: "s", 1: "i", 2: "i", 3: "ia"})
        assert om[0] in expected
        expected.discard(om[0])
    assert not expected
    await c.close()


@pytest.mark.asyncio
async def test_daily_mission_kill_completes_and_rewards(server):
    """The REAL daily board's "Defeat the Enemy" rows (DailyMissionData band
    1 -> MissionData Class-0 row 20001, LogicID 2001 = 24x NpcData 602
    "3Cmember") advance on monster kills. Progress arrives via
    set_mission_param(524) and the COMPLETE state via a send_daily_mission
    push with missionstate=2. The v235 client auto-sends complete_mission(113)
    on a Class-0 COMPLETE; the server then pays BOTH AdaptData reward tiers
    through ret_complete_mission(521) + grant_daily_mission_reward(612)
    (fields 0/1)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DailyKiller")
    await c.drain(0.2)

    # request the board so MissionManager learns 20001 (auto-accepted)
    await c.send_request(P.REQUEST_DAILY_MISSION, {})
    pushes = [await c.next_push(P.SEND_DAILY_MISSION)
              for _ in range(24)]
    assert all(p is not None for p in pushes)
    seen = set()
    for push in pushes:
        om = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                                 {0: "s", 1: "i", 2: "i", 3: "ia"})
        seen.add(om[0])
    assert "20001" in seen
    await c.drain(0.2)

    key = "daily_mission_20001_%s" % economy.day_key()
    # kill 3Cmember (NpcData 602, the band-1 "Defeat the Enemy" target) the
    # required 24 times; each LOCAL_NPC_DIE reports the kill and bumps it.
    target = 24
    for _ in range(target):
        await c.rpc(P.LOCAL_NPC_DIE, {0: "602", 1: 300, 2: 300, 3: 0})
    assert srv.db.get_progress(char_id, key) == 2   # MISSION_STATE.COMPLETE

    cash_before = srv.db.get_currency(char_id, economy.CURRENCY_CASH)
    exp_before = srv.db.get_character(char_id)["exp"]
    # the client auto-claims a completed daily mission (Class 0)
    await c.send_request(P.COMPLETE_MISSION, {0: "20001"})
    claim = await c.next_push(P.RET_COMPLETE_MISSION, timeout=3.0)
    assert claim is not None
    assert sproto.as_str(claim.body[0]) == "20001"
    assert claim.body[1] == 0
    reward_push = await c.next_push(P.GRANT_DAILY_MISSION_REWARD, timeout=3.0)
    assert reward_push is not None
    assert 0 in reward_push.body            # normal tier grants ride field 0
    reward_items = [sproto.decode_typed(e, {0: "s", 1: "i", 2: "i"})
                    for e in decode_object_array(reward_push.body[0])]
    assert any(e[0] == "2001" for e in reward_items)   # exp tier
    assert any(e[0] == "1001" for e in reward_items)   # cash tier
    assert srv.db.get_progress(char_id, key) == 3   # claimed
    # the AdaptData-resolved level-1 tiers: 2001 exp + 1001 cash
    assert srv.db.get_currency(char_id, economy.CURRENCY_CASH) > cash_before
    assert srv.db.get_character(char_id)["exp"] >= exp_before
    await c.close()


@pytest.mark.asyncio
async def test_guild_req_info_no_guild_pushes_exist_false(server):
    """guild_req_info(153) for a guild-less player must still answer with a
    ret_guild_req_info(563) push {exist:false} — the client's ret handler
    closes the panel's wait box on it (with guild_info absent + exist false
    it resets the guild data and opens the guild list)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "LoneWolf")
    await c.drain(0.4)
    info = await c.rpc(P.GUILD_REQ_INFO, {0: char_id})
    assert info is not None and info.body[3] is False
    assert 0 not in info.body        # guild_info absent for a guild-less player
    await c.close()


@pytest.mark.asyncio
async def test_sign_in_rewards(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Signer")
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    ingot_before = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)

    # week sign day 1: real SignInWeekData row for profession 0 (XD) grants
    # 1001 x10000 cash + 9011/9001/4001/3001 stacks.
    d1 = {r[0]: r[1] for r in GD.week_sign_rewards(0, 1)}
    resp = await c.rpc(P.SIGN_WEEK, {})
    assert resp.body[0] == 0 and resp.body[1] == 1
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        gold_before + d1[1001]
    assert srv.db.get_item_count(char_id, 9011) == d1[9011]
    assert srv.db.get_item_count(char_id, 3001) == d1[3001]

    # the reward toast + the ret_sign_week panel push both arrive and decode
    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    assert tips is not None
    signed = await c.next_push(P.RET_SIGN_WEEK)
    assert signed is not None
    assert signed.body[0] == 1          # cur_sign = day 1 signed
    assert signed.body[1] is False      # cur_sign_state: no second sign today

    # a second sign the same day is refused and grants nothing more
    resp = await c.rpc(P.SIGN_WEEK, {})
    assert resp.body[0] == 1
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        gold_before + d1[1001]

    # request_sign_week_info pushes the panel state (641)
    info = await c.rpc(P.REQUEST_SIGN_WEEK_INFO, {})
    assert info is not None
    assert info.body[0] == 1
    assert info.body[1] is False        # already signed today
    assert not info.body[2]             # week not complete

    # month sign day 1: real SignInMonthData row grants 1002 x20 ingot
    m1 = {r[0]: r[1] for r in GD.month_sign_rewards(1)}
    resp = await c.rpc(P.SIGN_30_DAY, {})
    assert resp.body[0] == 0 and resp.body[1] == 1
    assert srv.db.get_currency(char_id, economy.CURRENCY_INGOT) == \
        ingot_before + m1[1002]
    m = await c.next_push(P.RET_SIGN_30_DAY)
    assert m is not None
    assert m.body[0] == 1
    assert m.body[3] is False           # cur_sign_state: no second sign today
    assert m.body[5] in (28, 29, 30, 31)   # count = days this month
    resp = await c.rpc(P.SIGN_30_DAY, {})
    assert resp.body[0] == 1
    await c.close()


@pytest.mark.asyncio
async def test_skill_level_up(server):
    """skill_level_up (130) charges the REAL SkillupgradeData ladder price
    for the TARGET level (SkillInfoRootLogic shows the level+1 row) and the
    client cap (skill level < player level) gates it at level 1."""
    srv, gate_port, game_port = server
    old_lvl, old_gold = config.START_LEVEL, config.STARTING_GOLD
    config.START_LEVEL, config.STARTING_GOLD = 10, 1_000_000
    try:
        c, char_id = await login_and_pick(game_port, "Skiller")
    finally:
        config.START_LEVEL, config.STARTING_GOLD = old_lvl, old_gold
    # skillId is a STRING on the wire (skill_level_up.request); the fresh
    # char is level 10 so one upgrade is legal (skill 0 -> 1 costs 10k).
    resp = await c.rpc(P.SKILL_LEVEL_UP, {0: "1"})
    assert resp.body[0] == "0"          # reply decodes as request.field0 str
    row = srv.db.get_skill(char_id, 1)
    assert row["level"] == 1
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        1_000_000 - GD.skill_upgrade_cost(1)[1]
    # second upgrade crosses the ladder's next rung (level 1 -> 2 = 20k)
    resp = await c.rpc(P.SKILL_LEVEL_UP, {0: "1"})
    assert resp.body[0] == "0"
    row = srv.db.get_skill(char_id, 1)
    assert row["level"] == 2
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        1_000_000 - GD.skill_upgrade_cost(1)[1] - GD.skill_upgrade_cost(2)[1]
    # unknown skill fails (numeric id, works too — _int coerces)
    resp = await c.rpc(P.SKILL_LEVEL_UP, {0: 999})
    assert resp.body[0] == "2"
    # insufficient funds -> status 3 ("can't afford")
    srv.db.add_currency(char_id, economy.CURRENCY_GOLD,
                        -srv.db.get_currency(char_id, economy.CURRENCY_GOLD))
    resp = await c.rpc(P.SKILL_LEVEL_UP, {0: "1"})
    assert resp.body[0] == "3"
    assert srv.db.get_skill(char_id, 1)["level"] == 2   # unchanged
    await c.close()


@pytest.mark.asyncio
async def test_skill_level_up_all(server):
    """all=1 bulk upgrade writes gold into the skill ladder as far as the
    purse reaches, capped at the client's level gate (player level - 1)."""
    srv, gate_port, game_port = server
    old_lvl, old_gold = config.START_LEVEL, config.STARTING_GOLD
    config.START_LEVEL, config.STARTING_GOLD = 30, 1_000_000
    try:
        c, char_id = await login_and_pick(game_port, "SkillerAll")
    finally:
        config.START_LEVEL, config.STARTING_GOLD = old_lvl, old_gold
    cur = srv.db.get_skill(char_id, 1)
    lvl = int(cur["level"]) if cur else 0
    resp = await c.rpc(P.SKILL_LEVEL_UP, {0: "1", 1: lvl, 2: 1})  # all=1
    assert resp.body[0] == "0"
    row = srv.db.get_skill(char_id, 1)
    new_lvl = int(row["level"])
    assert new_lvl > lvl
    # cost equals the exact sum of the ladder rungs actually bought...
    spent = sum(GD.skill_upgrade_cost(l)[1] for l in range(lvl + 1,
                                                           new_lvl + 1))
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        1_000_000 - spent
    # ...and never crosses the level-30 character cap (max skill 29) nor maxes
    # past the table (80).
    assert new_lvl <= min(GD.SKILL_MAX_LEVEL, 30 - 1)
    await c.close()


@pytest.mark.asyncio
async def test_buy_car_and_use_mount(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Driver")
    srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 100000)

    # the original client sends the MOUNT id (North Star = CarData 1001)
    resp = await c.push_rpc(P.BUY_CAR_SHOP, {0: "1001"}, P.RET_BUY_CAR_SHOP)
    assert resp.body[1] == 1
    # CarData 1001 (goods 901) — the char now owns North Star
    assert srv.db.get_character(char_id)["car_id"] == 1001
    # default color 1 is owned from purchase (MountData.DefaultColorId)
    assert srv.db.get_car_colors(char_id)["1001"] == {
        "owned": ["1"], "select": "1"}

    # request_mount_info is answered by a ret_mount_info(630) PUSH whose
    # elements are the full SprotoType.mount shape (ID/state/colors/select)
    await c.send_request(P.REQUEST_MOUNT_INFO, {})
    push = await c.next_push(P.RET_MOUNT_INFO)
    assert push is not None
    mounts = [sproto.decode_typed(e, {0: "s", 1: "i", 2: "oa", 3: "s"})
              for e in decode_object_array(push.body[0])]
    assert any(m[0] == "1001" for m in mounts)

    resp = await c.rpc(P.USE_MOUNT, {0: 1001})
    assert resp.body[0] == 0
    assert srv.db.get_character(char_id)["using_car"] == 1001
    # unuse_mount (239) gets OFF the mount but keeps ownership
    resp = await c.rpc(P.UNUSE_MOUNT, {0: 1001})
    assert resp.body[0] == 0
    row = srv.db.get_character(char_id)
    assert row["using_car"] == 0 and row["car_id"] == 1001
    await c.close()


@pytest.mark.asyncio
async def test_request_line_state_wire(server):
    """request_line_state(219, empty) must be answered with an
    update_line_state(568) PUSH {mapInfoId(s,0), line_count(i,1),
    line_states(il,2)} — the client (update_line_state_handler) gates on
    RunningMapIdStr == mapInfoId, so a counts-blob at tag 0 (the old wire)
    desynced the list and the line switcher never refreshed."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "LineWrangler")
    await c.send_fb(P.REQUEST_LINE_STATE, {})
    push = await c.next_push(P.UPDATE_LINE_STATE)
    assert push is not None, "server must push update_line_state(568)"
    # push body is the raw request body (session-less)
    assert sproto.as_str(push.body[0]) == "11"          # mapInfoId
    assert int(push.body[1]) == config.LINE_COUNT
    # line_states: per-line population; the only player sits on line 0
    assert push.body[2] == [1] + [0] * (config.LINE_COUNT - 1)
    await c.close()


@pytest.mark.asyncio
async def test_change_scene_line_moves_world_player(server):
    """change_scene_line(155, session-less) relocates the world player to the
    requested line; the flag survives and the other-line AOI burst fires."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "LineHopper")
    wp = srv.world.get("11", char_id)
    assert wp is not None and wp.line_index == 0
    await c.send_fb(P.CHANGE_SCENE_LINE, {0: 2})
    await asyncio.sleep(0.05)
    assert srv.world.get("11", char_id).line_index == 2
    assert srv.world.get("11", char_id).map_id == "11"
    await c.close()


@pytest.mark.asyncio
async def test_request_change_pk_mode(server):
    """PK-mode toggle persists and clamps to 0..3 (peace/all/guild/team).

    request_change_pk_mode(226) is a session-less fire-and-forget
    (DialogUILogic/TouXiangKuangLogic `Send<Protocol.request_change_pk_mode>`
    without a callback); the server repaints the flag via a 510 push instead.
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PkMaster")
    for raw, want in ((1, 1), (2, 2), (3, 3), (99, 3), (-5, 0)):
        await c.send_fb(P.REQUEST_CHANGE_PK_MODE, {0: raw})
        await asyncio.sleep(0.05)
        assert srv.db.get_character(char_id)["pk_mode"] == want
    await c.close()


AOI_HP_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 5: "o"}


async def _aoi_hp_for(c, char_id: int, timeout: float = 3.0) -> int:
    """Return the target's hp field from an aoi_update_attribute push."""
    for _ in range(8):
        aoi = await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=timeout)
        assert aoi is not None, "observer must get an aoi_update_attribute"
        char = sproto.decode_typed(sproto.as_bytes(aoi.body[0]),
                                   AOI_HP_SPEC)
        if int(char[0]) != char_id:
            continue
        other = sproto.decode_typed(sproto.as_bytes(char[1]), {0: "i"})
        return int(other.get(0, 0))
    raise AssertionError("no aoi_update_attribute for char %r" % (char_id,))


@pytest.mark.asyncio
async def test_potion_heal_broadcasts_hp_to_map_observers(server):
    """A potion heal in-world must reach every map observer: an
    aoi_update_attribute (their HP bar) plus show_player_damage_board (687,
    the DAMAGEBOARD_TYPE.PLAYER_HP_UP popup). Regression guard for a gap
    where team-mates never saw a heal (their target's HP went stale)."""
    srv, gate_port, game_port = server
    c_b, b_id = await login_and_pick(game_port, "HealObserver",
                                     account=fresh_account(srv))
    c_a, a_id = await login_and_pick(game_port, "HealUser",
                                     account=fresh_account(srv))
    try:
        srv.db.set_hp(a_id, 500)
        srv.db.add_item(a_id, 9001, 2)          # Health Potion S (30k HP)
        idx = srv.db.get_item_index(a_id, 9001)
        assert idx is not None

        # both players must actually be in the world on the same map
        assert srv.world.get("11", a_id) is not None
        assert srv.world.get("11", b_id) is not None

        resp = await c_a.rpc(P.USE_ITEM, {0: idx})
        assert resp.body[0] == 1

        board = await c_b.next_push(P.SHOW_PLAYER_DAMAGE_BOARD, timeout=3)
        assert board is not None, "observer must see the HP_UP damage board"
        assert board.body[0] == a_id
        assert board.body[1] > 500

        hp = await _aoi_hp_for(c_b, a_id)
        assert hp > 500, "observer HP bar must track the restored HP"
        assert srv.db.get_hp(a_id)[0] > 500
    finally:
        await c_a.close()
        await c_b.close()

SHOP_ITEM_SPEC = {0: "s", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i",
                  7: "i", 8: "i", 9: "i"}


@pytest.mark.asyncio
async def test_shop_purchase_limit_and_cur_num(server):
    """ShopData Limit + ResetCycle: the server clamps the buy count to the
    remaining allowance, records today's tally (curNum field 7 on the wire)
    so the client's remainCount = Limit - curNum is honest, and rejects
    further buys once the limit is spent. Also check quality (field 2) and
    discount (field 8) ride the real ShopData rows."""
    srv, gate_port, game_port = server
    db = srv.db
    c, char_id = await login_and_pick(game_port, "ShopLimiter")
    try:
        db.add_currency(char_id, economy.CURRENCY_INGOT, 5000)
        db.add_exp(char_id, 10**12)         # goods 10008 has a level window

        # goods 10008 (tool shop, item 9203): Limit 2, price 400 ingot
        resp = await c.rpc(P.ASK_SHOP_LIST, {0: 0, 1: 1})
        items = [sproto.decode_typed(b, SHOP_ITEM_SPEC)
                 for b in resp.body[3]]
        blob = next((it for it in items if str(it.get(0)) == "10008"), None)
        assert blob is not None, "ret_ask_shop_list must list goods 10008"
        assert blob[5] == 2, "Limit must ride field 5"
        assert blob[7] == 0, "fresh curNum must be 0"

        # a limited-purchase unit: buy 3 -> clamped to 2
        resp = await c.rpc(P.BUY_SHOP_ITEM,
                           {0: "10008", 1: 3, 2: 0})
        assert resp.body[0] == 0
        assert resp.body[3] == 2, "count must be clamped to the allowance"
        cur = sproto.decode_typed(sproto.as_bytes(resp.body[1]),
                                  SHOP_ITEM_SPEC)
        assert cur[7] == 2, "buy response curNum must reflect the tally"
        assert db.get_item_count(char_id, 9203) == 2

        # the allowance is spent -> further buys rejected
        resp = await c.rpc(P.BUY_SHOP_ITEM, {0: "10008", 1: 1, 2: 0})
        assert resp.body[0] == 4        # sold-out / limit reached
        assert resp.body[3] == 0
        assert db.get_item_count(char_id, 9203) == 2

        # re-asking the list reports the spent curNum (persisted in DB)
        resp = await c.rpc(P.ASK_SHOP_LIST, {0: 0, 1: 1})
        items2 = [sproto.decode_typed(b, SHOP_ITEM_SPEC)
                  for b in resp.body[3]]
        assert next(it for it in items2 if str(it.get(0)) == "10008")[7] == 2, \
            "curNum must persist on re-fetch"

        # salary/discount rows ride ShopData: 10013 has Discount 10
        assert next(it for it in items2 if str(it.get(0)) == "10013")[8] == 10, \
            "Discount field 8 must carry ShopData"
    finally:
        await c.close()
