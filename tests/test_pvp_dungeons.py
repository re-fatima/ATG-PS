"""End-to-end tests for dungeons (copy scenes), rank PvP ladder, the tower,
the slot machine, and map/line helpers — using the real decompiled tag flows."""

import asyncio
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)


_REWARD_ITEM_SPEC = {0: "s", 1: "i", 2: "i"}


def _decode_item_list(blob):
    """Decode a consecutive (u32 len + SprotoType.item) stream into
    {itemId(str): count} (shared by the 638 tips and tower 625 items)."""
    import struct
    if not isinstance(blob, (bytes, bytearray)):
        return {d[0]: d[1] for d in (sproto.decode_typed(e, _REWARD_ITEM_SPEC)
                                     for e in list(blob))}
    data = sproto.as_bytes(blob)
    elems = []
    i = 0
    while i < len(data):
        n = struct.unpack_from("<I", data, i)[0]
        i += 4
        elems.append(data[i:i + n])
        i += n
    return {d[0]: d[1] for d in
            (sproto.decode_typed(e, _REWARD_ITEM_SPEC) for e in elems)}


def _tip_items(frame):
    """Decode the show_reward_items_tips(638) body into {itemId(str): count}.

    The client schema has ONE field (0 = List<item>); currency rewards travel
    as item rows (1001 cash / 1003 diamond), not bare ints.
    """
    return _decode_item_list(frame.body[0])


def _drain_pushes(c, want_type, want_count=1, timeout=3.0):
    """Legacy helper kept for compatibility: collect pushes via the client."""
    return []


def _npc_die_body(srv, sess, npc_id):
    """The REAL client wire for single_copy_scene_npc_die (127):
    characterId(0) = objNPC.ServerId == the pushed npc_attribute.id,
    npcdataid(1 STRING) = objNPC.NPCDataID == the NpcData row id string
    (CashSneakingSceneManager.OnNpcDie assigns exactly these two fields).
    The copy wave's WorldNpc lives in the world npc map under its map id."""
    mid = "copy_%d" % sess.copy_scene["copy_id"]
    npc = srv.world.npcs.get(mid, {}).get(npc_id)
    kind_def = economy.NPC_KINDS.get(npc.kind, {}) if npc else {}
    return {0: npc_id, 1: kind_def.get("npcdataid", "21131")}


def _decode_string_list(blob) -> list:
    """A `sa` field arrives pre-decoded as a list; a raw blob still needs the
    u32 total prefix read_string_list expects."""
    if isinstance(blob, list):
        return list(blob)
    raw = sproto.as_bytes(blob)
    return sproto.Decoder(struct.pack("<I", len(raw)) + raw).read_string_list()


async def _collect_push(c, want_type, timeout=3.0):
    """Read from the socket until one push of `want_type` arrives."""
    return await c.next_push(want_type, timeout)


def _server_session(srv, char_id):
    """The live Session object for a logged-in character (test hook)."""
    for m in srv.world.maps.values():
        for wp in m.values():
            if wp.char_id == char_id:
                return wp.conn
    return None


async def _enter_copy(c, copy_id, timeout=3.0):
    """Fire enter_copy_scene (a one-way request: no response class and no
    NetReceiver handler on the client, so a tag-107 frame is never emitted).
    The success signal IS the count_down push; None means rejected."""
    await c.send_fb(P.ENTER_COPY_SCENE, {0: str(copy_id)})
    return await c.next_push(P.COUNT_DOWN, timeout)


@pytest.mark.asyncio
async def test_copy_scene_full_dungeon_run(server):
    """enter_copy_scene -> kill wave npcs -> next_wave -> clear -> reward."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Dungeoneer")
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

    cdef = economy.COPY_SCENES[1]

    # countdown push arrives as the entry ack
    cd = await _enter_copy(c, "1")
    assert cd is not None and cd.body[0] == cdef["countdown"]

    # kill every wave's npcs; the server session owns the authoritative
    # wave npc ids (push parsing races with the login burst)
    sess = _server_session(srv, char_id)
    assert sess is not None and sess.copy_scene is not None
    for wave_index in range(len(cdef["waves"])):
        state = sess.copy_scene
        # ensure this wave's npcs have been spawned and pushed
        deadline = asyncio.get_event_loop().time() + 2.0
        while state["wave"] <= wave_index and \
                asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.05)
        wave_npc_ids = list(state["npc_ids"])
        assert wave_npc_ids, "wave %d npcs spawned" % wave_index
        for npc_id in wave_npc_ids:
            # body is {characterId(0), npcdataid(1 STRING)} on the wire
            resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                               _npc_die_body(srv, sess, npc_id))
            assert resp.body[0] == 0
        if wave_index + 1 < len(cdef["waves"]):
            nxt = await c.next_push(P.NEXT_WAVE)
            assert nxt is not None, "next_wave push after clearing a wave"

    # final clear -> reward tips push with the dungeon reward
    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    assert tips is not None, "reward tips on dungeon clear"
    reward = cdef["reward"]
    got = _tip_items(tips)
    assert got.get("1001") == reward["gold"]
    assert got.get("1003") == reward["diamond"]

    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
        gold_before + reward["gold"]
    assert srv.db.get_progress(char_id, "copy_best_1") == \
        len(cdef["waves"])

    # copy_scene_result(552) closes the wait box and opens the reward page
    # with the same payout in a List<item> field + the star grade
    res = await c.next_push(P.COPY_SCENE_RESULT)
    assert res is not None, "copy_scene_result push on dungeon clear"
    dec = res.body
    assert dec[0] == cdef.get("sub_type", 0)
    assert sproto.as_str(dec[1]) == "1"
    assert dec[2] == 1
    assert dec[4] == min(len(cdef["waves"]), 3)
    assert _decode_item_list(dec[5]).get("1001") == reward["gold"]

    # dungeon state cleared; asking the scene list shows it done
    resp = await c.rpc(P.ASK_COPYSCENES_INFO, {})
    elems = resp.body[0]              # decoded via SYNC_COPYSCENES_INFO "oa"
    if not isinstance(elems, list):
        elems = decode_object_array(sproto.as_bytes(elems))
    entries = [sproto.decode_typed(e, {0: "s", 1: "i", 2: "i", 5: "i"})
               for e in elems]
    mine = next(e for e in entries if e[0] == "1")
    assert mine[2] >= 3, "clear marks a 3-star BestGrade on the wire"
    assert mine[5] == 1, "enable=1 so the daily panel shows copy 1"

    # leaving without an active run is still ok
    resp = await c.rpc(P.LEAVE_COPY_SCENE, {})
    assert resp.body[0] == 0
    await c.close()


@pytest.mark.asyncio
async def test_real_daily_copy_enter_and_reward(server):
    """A real CopySceneData row (906, equip copy) runs with level gating and
    its ShowRewardData rewards, not the hand-rolled dev payout."""
    def set_level(level):
        srv.db._conn.execute(
            "UPDATE characters SET level=? WHERE id=?", (level, char_id))
        srv.db._conn.commit()

    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "RealCopy")
    cdef = economy.COPY_SCENES[906]
    assert cdef["max_players"] == 3 and cdef["sub_type"] == 16
    assert cdef["min_level"] == 71 and cdef["max_level"] == 80

    # below the copy's MinLevel gate -> rejected before any scene state
    set_level(60)
    cd = await _enter_copy(c, "906")
    assert cd is None, "below the copy's level gate -> no scene start"

    set_level(75)
    cd = await _enter_copy(c, "906")
    assert cd is not None

    sess = _server_session(srv, char_id)
    assert sess is not None and sess.copy_scene is not None
    reward = economy.copy_reward(906)
    assert reward and 3001 in reward["items"]  # real ShowRewardData row 36007

    for wave_index in range(len(cdef["waves"])):
        state = sess.copy_scene
        deadline = asyncio.get_event_loop().time() + 2.0
        while state["wave"] <= wave_index and \
                asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.05)
        for npc_id in list(state["npc_ids"]):
            resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                               _npc_die_body(srv, sess, npc_id))
            assert resp.body[0] == 0
    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    got = _tip_items(tips)
    assert got.get("3001") == 1
    assert srv.db.get_progress(char_id, "copy_best_906") == \
        len(cdef["waves"])
    await c.close()


@pytest.mark.asyncio
async def test_money_copy_pushes_reward(server):
    """Entering a cash copy (sub_type 11) carries notice_money_copy_reward.

    The client's notice_money_copy_reward handler sets SceneManager
    CurSceneReward from items[0].itemCount, the gold total every cash-copy
    mob then drops (scaled by damage dealt), so it must ride the copy start.
    """
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "CashCopy")
    srv.db.add_exp(char_id, 10**12)        # sub_type-11 copies gate on level
    try:
        cash_copies = [cid for cid, d in economy.COPY_SCENES.items()
                       if int(d.get("sub_type", 0)) == 11]
        assert cash_copies
        cdef = economy.COPY_SCENES[cash_copies[0]]
        cd = await _enter_copy(c, str(cash_copies[0]))
        assert cd is not None

        notice = await c.next_push(P.NOTICE_MONEY_COPY_REWARD)
        assert notice is not None, "cash copy start must push the reward total"
        elems = notice.body.get(0) or []
        assert elems, "notice_money_copy_reward items must be non-empty"
        item = sproto.decode_typed(elems[0], _REWARD_ITEM_SPEC)
        assert item.get(1) == (cdef["reward"] or {}).get("gold", 0)
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_cash_copy_scene_handoff_and_local_kills(server):
    """The two halves of "cash stage never starts": entering a REAL copy must
    push enter_map(503) to the copy's map so the client LoadScene's out of
    the city (CopySceneChange), AND local-copy kills (the client reports
    objNPC.ServerId — a client UUID, never a server WorldNpc id) must still
    drive the wave counter to the copy's reward."""
    import asyncio as _asyncio
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "CashHandoff")
    srv.db.add_exp(char_id, 10**12)        # cash copy gates on level
    cash = [cid for cid, d in economy.COPY_SCENES.items()
            if int(d.get("sub_type", 0)) == 11]
    assert cash
    cdef = economy.COPY_SCENES[cash[0]]

    await c.send_fb(P.ENTER_COPY_SCENE, {0: str(cash[0])})

    # scene handoff: the client can only enter by loading the copy map
    em = await c.next_push(P.ENTER_MAP)
    assert em is not None, "copy entry must push enter_map to swap scenes"
    assert em.body[0] == cdef["map_id"], "enter_map targets the copy's map"
    assert await c.next_push(P.MAIN_PLAYER_CREATE) is not None, \
        "copy entry must create the main player"

    # map_ready during the copy must NOT re-kick the world/city entry
    await c.send_fb(P.MAP_READY, {})
    assert await c.next_push(P.ENTER_MAP, timeout=0.5) is None, \
        "map_ready in a copy must not re-enter the world"

    sess = _server_session(srv, char_id)
    assert sess is not None and sess.copy_scene and sess.copy_scene["local"]

    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    waves_total = len(cdef["waves"])
    guard = 0
    while sess.copy_scene is not None and guard < 500:
        guard += 1
        state = sess.copy_scene
        need = max(1, state.get("wave_remaining", 1))
        for i in range(need):
            # local mob: ServerId is a client UUID, npcdataid is the real
            # NpcData kind (cash copies patrol NPC type 1)
            resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                               {0: (state["wave"] * 100000 + i + 1),
                                1: "1", 2: 100, 3: 100, 4: 1})
            assert resp.body[0] == 0, "local copy kills must be accepted"
        deadline = _asyncio.get_event_loop().time() + 1.0
        while sess.copy_scene is not None and \
                sess.copy_scene["wave"] <= state["wave"] and \
                _asyncio.get_event_loop().time() < deadline:
            await _asyncio.sleep(0.02)
    assert sess.copy_scene is None, "copy must finish after all waves"
    assert srv.db.get_progress(char_id, "copy_best_%s" % cash[0]) == waves_total
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) > gold_before

    # leaving the copy pushes the scene handoff back to the origin city —
    # leave_copy_scene has no client handler, so enter_map is the only way
    # the player returns from the copy scene.
    resp = await c.rpc(P.LEAVE_COPY_SCENE, {})
    assert resp.body[0] == 0
    em = await c.next_push(P.ENTER_MAP)
    assert em is not None, "leave_copy_scene must push enter_map back"
    assert em.body[0] == economy.MAIN_CITY_MAP, \
        "return handoff targets the pre-copy map"
    await c.close()


@pytest.mark.asyncio
async def test_exp_copy_pushes_scene_info(server):
    """EXP copies (sub_type 12) must push notice_copy_scene_info(683) on
    entry: the client's ExpBattleInfoRootLogic renders the battle panel
    (timer/kill counters) from it and without it the EXP stage shows a dead
    panel even though the scene loaded."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "ExpCopy")
    try:
        exp = [cid for cid, d in economy.COPY_SCENES.items()
               if int(d.get("sub_type", 0)) == 12]
        assert exp
        cdef = economy.COPY_SCENES[exp[0]]
        drow = next(r for r in GD.game_tables().get("DailyExpData", [])
                    if r.get("ID") == cdef["map_id"])
        assert drow, "the EXP copy map must have a DailyExpData row"

        srv.db._conn.execute(
            "UPDATE characters SET level=? WHERE id=?", (10, char_id))
        srv.db._conn.commit()

        cd = await _enter_copy(c, str(exp[0]))
        assert cd is not None
        info = await c.next_push(P.NOTICE_COPY_SCENE_INFO)
        assert info is not None, "EXP copy entry must push the battle panel info"
        body = info.body
        assert body[0] == cdef["map_id"], "id = the DailyExpData row id"
        assert body[1] == 0, "starts at wave index 0"
        assert body[2] > 0, "time = a server timestamp"
        assert body[3] == 0 and body[4] == 0 and body[5] == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_exp_copy_wave_ladder_pushes_live_info(server):
    """The EXP ladder (DailyExpData groups x waves) drives the panel live:
    each accepted kill pushes an updated notice_copy_scene_info(683) and a
    cleared wave advances the wave index / resets the per-wave counter while
    the run tally keeps climbing."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "ExpLadder")
    try:
        exp = sorted(cid for cid, d in economy.COPY_SCENES.items()
                     if int(d.get("sub_type", 0)) == 12)
        cdef = economy.COPY_SCENES[exp[0]]
        drow = next(r for r in GD.game_tables().get("DailyExpData", [])
                    if r.get("ID") == cdef["map_id"])
        first_wave_n = int(
            str(drow.get("GroupNpcCount") or "1").split("#")[0])
        # the real ladder overrides the default two-wave dev ladder
        assert len(cdef["waves"]) == \
            int(drow.get("GroupCount")) * int(drow.get("WaveCount")), \
            "exp copy waves must mirror the DailyExpData ladder"

        srv.db._conn.execute(
            "UPDATE characters SET level=? WHERE id=?", (10, char_id))
        srv.db._conn.commit()

        cd = await _enter_copy(c, str(exp[0]))
        assert cd is not None
        await c.next_push(P.NOTICE_COPY_SCENE_INFO)

        async def kill() -> dict:
            await c.send_fb(P.SINGLE_COPY_SCENE_NPC_DIE,
                            {0: 999000 + n[0], 1: "1", 2: 0, 3: 0, 4: 0})
            f = await c.next_push(P.NOTICE_COPY_SCENE_INFO)
            assert f is not None, "every accepted kill must refresh the panel"
            return f.body

        n = [0]
        last = None
        for k in range(1, first_wave_n + 1):
            n[0] += 1
            last = await kill()
            assert last[1] == 0, "still the first wave of group 0"
            assert last[4] == k, "parm2 = kills this wave"
            assert last[5] == k, "parm3 = total kills"
        # the final kill of the wave clears it -> wave 2 of group 0
        nw = await c.next_push(P.NEXT_WAVE)
        assert nw is not None and nw.body[0] == 2
        post = await c.next_push(P.NOTICE_COPY_SCENE_INFO)
        assert post.body[1] == 1, "wave index advanced inside the group"
        assert post.body[4] == 0, "fresh wave resets the per-wave counter"
        assert post.body[5] == first_wave_n, "run tally keeps climbing"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_copy_scene_unknown_id_rejected(server):
    srv, gate_port, game_port = server
    c, _ = await login_and_pick(game_port, "LostDiver")
    cd = await _enter_copy(c, "999")
    assert cd is None, "unknown copy id -> no scene start"
    await c.close()


async def _clear_copy(c, srv, char_id, copy_id):
    """Drive a full manual clear of a copy and drain its reward push."""
    cdef = economy.COPY_SCENES[copy_id]
    cd = await _enter_copy(c, str(copy_id))
    assert cd is not None
    sess = _server_session(srv, char_id)
    for wave_index in range(len(cdef["waves"])):
        state = sess.copy_scene
        deadline = asyncio.get_event_loop().time() + 2.0
        while state["wave"] <= wave_index and \
                asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.05)
        for npc_id in list(state["npc_ids"]):
            resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                               _npc_die_body(srv, sess, npc_id))
            assert resp.body[0] == 0
        if wave_index + 1 < len(cdef["waves"]):
            nxt = await c.next_push(P.NEXT_WAVE)
            assert nxt is not None
    await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    await c.next_push(P.COPY_SCENE_RESULT)   # drain the win frame too


@pytest.mark.asyncio
async def test_copy_swipe_out(server):
    """copy_swipe_out: blocked before a clear, then wipes the cleared copy."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Swiper")

    # uncleared copy: swipe is rejected (client gates on BestGrade too)
    resp = await c.rpc(P.COPY_SWIPE_OUT, {0: "1", 1: True})
    assert resp.body[0] == "3"   # string ack through copy_swipe_out.request

    await _clear_copy(c, srv, char_id, 1)
    cdef = economy.COPY_SCENES[1]
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

    # wipe: same payout as a manual clear, then the refreshed copy list is
    # pushed (the client closes its wait box in sync_copyscenes_info)
    resp = await c.rpc(P.COPY_SWIPE_OUT, {0: "1", 1: True})
    assert resp.body[0] == "0"   # string ack through copy_swipe_out.request
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
        gold_before + cdef["reward"]["gold"]
    syn = await c.next_push(P.SYNC_COPYSCENES_INFO)
    assert syn is not None, "sync_copyscenes_info push after swipe-out"
    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    assert tips is not None, "wipe-out reward tips"

    # swipe reward rides copy_scene_result(552) with field 6 set, so the
    # client opens the MissionPassShow (ResetEquipSwipe) rather than the
    # star page
    res = await c.next_push(P.COPY_SCENE_RESULT)
    assert res is not None, "copy_scene_result swipe push"
    dec = res.body
    assert dec[6] == 1
    assert dec[2] == 1
    assert _decode_item_list(dec[5]).get("1001") == \
        cdef["reward"]["gold"]

    # unknown copy id -> state 2
    resp = await c.rpc(P.COPY_SWIPE_OUT, {0: "999", 1: True})
    assert resp.body[0] == "2"   # string ack through copy_swipe_out.request
    await c.close()


@pytest.mark.asyncio
async def test_use_skill_buff(server):
    """use_skill_buff accepts a buff list {serverId, effinfoId} and acks with
    an EMPTY body (no response class; {0:0} on the List<buff> slot desyncs)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Bufmeister")
    buff_blob = sproto.encode_object({0: 123, 1: "eff_001"})
    resp = await c.rpc(P.USE_SKILL_BUFF,
                       {0: sproto.encode_object_array([buff_blob])})
    assert resp.body == {}
    resp = await c.rpc(P.USE_SKILL_BUFF, {0: sproto.encode_object_array([])})
    assert resp.body == {}
    await c.close()


@pytest.mark.asyncio
async def test_car_chase_result_persists_best(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Racer")
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: True, 1: 3000, 2: "win"})
    assert resp.body[0] == 0
    assert srv.db.get_progress(char_id, "car_chase_best") == 3000
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: True, 1: 2500, 2: "win"})
    assert srv.db.get_progress(char_id, "car_chase_best") == 2500
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: True, 1: 2800, 2: "win"})
    assert srv.db.get_progress(char_id, "car_chase_best") == 2500
    # a loss never overrides the best
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: False, 1: 0, 2: "lose"})
    assert srv.db.get_progress(char_id, "car_chase_best") == 2500
    await c.close()


_COPYSCENE_INFO_SPEC = {0: "s", 1: "i", 2: "i", 4: "s", 5: "b", 6: "i"}


@pytest.mark.asyncio
async def test_car_chase_reward_push(server):
    """A winning car chase in a real SubType-7 copy pays the reward and
    pushes car_copy_result(608) so the client opens the CarRewardPage."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Racer2")
    srv.db.add_exp(char_id, 10**12)        # car-chase copy gates on level
    car_copy = next(cid for cid, d in economy.COPY_SCENES.items()
                    if d.get("sub_type") == 7)
    cdef = economy.COPY_SCENES[car_copy]

    # enter the chase (spawns the wave + countdown like any copy)
    cd = await _enter_copy(c, str(car_copy))
    assert cd is not None
    npc = await c.next_push(P.NPC_CREATE)
    assert npc is not None, "wave-1 npc spawned at entry"

    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    resp = await c.rpc(P.CAR_CHASE_RESULT,
                       {0: True, 1: 3000, 2: "12#13#14"})
    assert resp.body[0] == 0
    res = await c.next_push(P.CAR_COPY_RESULT)
    assert res is not None, "car_copy_result push after a chase win"
    dec = res.body
    assert dec[0] is True
    assert dec[2] == -1 and dec[3] == -1       # unranked branch
    assert dec[4] == 3000                      # parm = run time
    assert dec[5] == 1                         # new record
    assert dec[6] == str(car_copy)
    assert _decode_item_list(dec[1]).get("1001") == cdef["reward"]["gold"]
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
        gold_before + cdef["reward"]["gold"]
    assert srv.db.get_progress(char_id, "car_best_%s" % car_copy) == 3000
    assert (srv.db.get_progress(char_id, "car_path_%s" % car_copy)
            == "12#13#14")

    # a slower rerun is not a new record; a faster one is
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: True, 1: 3200, 2: "x"})
    assert (await c.next_push(P.CAR_COPY_RESULT)).body[5] == 0
    resp = await c.rpc(P.CAR_CHASE_RESULT, {0: True, 1: 2500, 2: "y"})
    assert (await c.next_push(P.CAR_COPY_RESULT)).body[5] == 1
    assert srv.db.get_progress(char_id, "car_best_%s" % car_copy) == 2500

    # copyscene_info carries the run TIME in BestGrade (field 2) for car
    # copies, not the stars the wipe button needs elsewhere
    resp = await c.rpc(P.ASK_COPYSCENES_INFO, {})
    row = next((sproto.decode_typed(b, _COPYSCENE_INFO_SPEC)
                for b in resp.body[0]
                if sproto.decode_typed(b, _COPYSCENE_INFO_SPEC)[0]
                == str(car_copy)), None)
    assert row is not None
    assert row[2] == 2500
    assert row[4] == "y"
    await c.close()


@pytest.mark.asyncio
async def test_watch_video_info_reward(server):
    """watch_video_info credits diamonds per ad, capped daily."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "AdWatcher")
    cap = economy.VIDEO_REWARD["daily_cap"]
    per = economy.VIDEO_REWARD["diamond_per_ad"]
    dia_before = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    for i in range(cap):
        # ret_watch_video_info(693) {cur, max, every, state}; state==1 pays
        resp = await c.rpc(P.WATCH_VIDEO_INFO, {0: 0})
        assert resp.body[3] == 1, "ad #%d accepted" % (i + 1)
        assert resp.body[0] == i + 1
    assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
        dia_before + per * cap
    resp = await c.rpc(P.WATCH_VIDEO_INFO, {0: 0})
    assert resp.body[3] == 0, "ad cap reached"
    assert resp.body[0] == cap
    assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
        dia_before + per * cap
    await c.close()


@pytest.mark.asyncio
async def test_buy_big_pack(server):
    """buy_big_pack grants the real BigPackageData row, once per player."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PackBuyer")
    srv.db.add_exp(char_id, 10**12)        # pack 401 needs level >= 5

    resp = await c.rpc(P.BUY_BIG_PACK, {0: "999"})
    assert resp.body[0] == "2", "unknown pack rejected"  # string ack

    pack = economy.big_package("401")       # SellType 2, lv 5-80, 2888 dia
    assert pack is not None and pack["price"] == 2888
    items = economy.big_package_items(pack, 0)
    dia_before = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 4000)

    resp = await c.rpc(P.BUY_BIG_PACK, {0: "401"})
    assert resp.body[0] == "0"   # string ack through buy_big_pack.request
    assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
        dia_before + 4000 - pack["price"]
    # XD-profession reward set landed (ItemID5 badge 9003 too)
    for iid, cnt in items:
        assert srv.db.get_item_count(char_id, iid) >= cnt, \
            f"pack reward {iid}x{cnt} missing"

    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
    assert tips is not None, "big-pack reward tips push"
    # panels refresh via the ret pushes; pack now flagged as bought (state 1)
    ret = await c.next_push(P.RET_REQUEST_BIG_PACK)
    assert ret is not None, "ret_request_big_pack refresh push"
    bought = {sproto.decode_typed(b, {0: "s", 1: "i"})[0]:
              sproto.decode_typed(b, {0: "s", 1: "i"})[1]
              for b in ret.body[3]}
    assert bought.get("401") == 1, "bought pack must read state=1"
    assert await c.next_push(P.RET_SPECIAL_BIG_PACK) is not None, \
        "ret_special_big_pack refresh push"

    resp = await c.rpc(P.BUY_BIG_PACK, {0: "401"})
    assert resp.body[0] == "3", "already bought"
    await c.close()


@pytest.mark.asyncio
async def test_request_big_pack_pushes(server):
    """request_big_pack / request_special_big_pack push the pack map for
    the panels; WelfareData's weapon pack (ID 4) starts buyable (state 0)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PackLister")

    await c.send_request(P.REQUEST_BIG_PACK)
    ret = await c.next_push(P.RET_REQUEST_BIG_PACK)
    assert ret is not None, "request_big_pack must push ret_request_big_pack"
    packs = {sproto.decode_typed(b, {0: "s", 1: "i"})[0]:
             sproto.decode_typed(b, {0: "s", 1: "i"})[1]
             for b in ret.body[3]}
    assert "4" in packs and packs["4"] == 0, "weapon pack should be buyable"

    await c.send_request(P.REQUEST_SPECIAL_BIG_PACK)
    ret2 = await c.next_push(P.RET_SPECIAL_BIG_PACK)
    assert ret2 is not None, \
        "request_special_big_pack must push ret_special_big_pack"
    assert len(ret2.body[0]) == len(packs), \
        "same pack set for the shop panels"
    await c.close()

@pytest.mark.asyncio
async def test_check_purchase_iap_grant(server):
    """check_purchase grants the BigPackageData IAP pack (ProductId SKU).

    ret_commercail_reward(650) acks with CommercailTYPE BIGSALE, the pack is
    marked bought, and a second purchase does not double-grant.
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "IapBuyer")

    unknown_items = srv.db.get_item_count(char_id, 40102)
    await c.send_request(P.CHECK_PURCHASE, {0: "no_such_sku",
                                            1: "tok", 2: "pay", 3: "com"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret is not None, "check_purchase always acks with 650"
    assert ret.body[7] == 1, "unknown SKU rejected with state 1"
    assert srv.db.get_item_count(char_id, 40102) == unknown_items, \
        "no grant for an unknown SKU"

    pack = economy.pack_by_product("new_user_pack_499")
    assert pack is not None and pack["id"] == "4"
    rewards = economy.big_package_rewards(pack, 0)
    await c.send_request(P.CHECK_PURCHASE, {0: "new_user_pack_499",
                                            1: "tok", 2: "pay", 3: "com"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret is not None
    assert ret.body[1] == 3, "CommercailTYPE.BIGSALE"
    assert ret.body[7] == 0, "granted purchase acks with state 0"
    assert ret.body[3] == "4"
    items = {sproto.decode_typed(b, _REWARD_ITEM_SPEC)[0]:
             sproto.decode_typed(b, _REWARD_ITEM_SPEC)[1]
             for b in ret.body[0]}
    _CURRENCY_ITEM = {1001: economy.CURRENCY_CASH,
                      1002: economy.CURRENCY_INGOT,
                      1003: economy.CURRENCY_DIAMOND}
    for iid, cnt in [(i, cnt2) for i, cnt2, _q in rewards]:
        if iid in _CURRENCY_ITEM:
            got = srv.db.get_currency(char_id, _CURRENCY_ITEM[iid])
        else:
            got = srv.db.get_item_count(char_id, iid)
        assert got >= cnt, f"IAP reward {iid}x{cnt} missing"
    assert str(rewards[0][0]) in items, \
        "650 items list carries the profession set"
    assert srv.db.get_progress(char_id, "bigpack_bought_4") == 1
    assert srv.db.get_progress(char_id, "firstbuy_eligible") == 1

    pre = srv.db.get_item_count(char_id, rewards[0][0])
    await c.send_request(P.CHECK_PURCHASE, {0: "new_user_pack_499",
                                            1: "tok", 2: "pay", 3: "com"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret.body[7] == 0, "store token still consumes, but no double grant"
    assert srv.db.get_item_count(char_id, rewards[0][0]) == pre, \
        "duplicate purchase must not re-grant"
    await c.close()


@pytest.mark.asyncio
async def test_first_buy_request_and_claim(server):
    """request_first_buy -> 647 {state}; first-buy gift claims via 650."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "FirstBuyer")

    await c.send_request(P.REQUEST_FIRST_BUY)
    ret = await c.next_push(P.RET_REQUEST_FIRST_BUY)
    assert ret is not None, "request_first_buy must push ret_request_first_buy"
    assert ret.body[0] == "1" and ret.body[1] == 0, \
        "first-buy unavailable before any purchase"

    # claiming before eligibility is rejected (state 1, no grant)
    await c.send_request(P.REQUIRE_FIRST_BUY_REWARD, {0: "1"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret.body[1] == 2 and ret.body[7] == 1

    # buy the IAP big pack -> unlocks first-buy
    await c.send_request(P.CHECK_PURCHASE, {0: "new_user_pack_999",
                                            1: "t", 2: "p", 3: "c"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret.body[7] == 0 and ret.body[1] == 3

    await c.send_request(P.REQUEST_FIRST_BUY)
    ret = await c.next_push(P.RET_REQUEST_FIRST_BUY)
    assert ret.body[1] == 1, "first-buy eligible after a purchase"

    cash_before = srv.db.get_currency(char_id, economy.CURRENCY_CASH)
    await c.send_request(P.REQUIRE_FIRST_BUY_REWARD, {0: "1"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret.body[1] == 2, "CommercailTYPE.FIRSTBUY"
    assert ret.body[7] == 0
    assert ret.body[3] == "1"
    assert srv.db.get_currency(char_id, economy.CURRENCY_CASH) >= \
        cash_before + 88888, "first-buy gold (ItemID2 1001) granted"
    assert srv.db.get_progress(char_id, "firstbuy_claimed") == 1

    pre = srv.db.get_currency(char_id, economy.CURRENCY_CASH)
    await c.send_request(P.REQUIRE_FIRST_BUY_REWARD, {0: "1"})
    ret = await c.next_push(P.RET_COMMERCAIL_REWARD)
    assert ret.body[7] == 1, "first-buy reward is one-shot"
    assert srv.db.get_currency(char_id, economy.CURRENCY_CASH) == pre

    # the panel now reads "claimed" (state 2) so FirstBuyRootLogic shows the
    # non-buyable label and FunctionBtnRootLogic hides the sale button
    await c.send_request(P.REQUEST_FIRST_BUY)
    ret = await c.next_push(P.RET_REQUEST_FIRST_BUY)
    assert ret.body[1] == 2, "first-buy reports claimed after the claim"
    await c.close()

@pytest.mark.asyncio
async def test_rank_pvp_ladder_flow(server):
    """opponent picker (133/542) -> select_pk_character (135) -> fight -> result.

    Mirrors the decompiled client: request_random_rank_pvp_opponent opens the
    picker via the ret push (opponentNum + character_look cards + rankPos);
    the Fight button sends select_pk_character and the fight starts on the
    empty rank_pvp_start push; ladder data comes back as a syn_rank_pvp_data
    push, and tiantti_result carries {win, items, rankPos1, rankPos2,
    bestRankPos}.
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PvPPro")
    score_before = economy.RANK_PVP["base_score"]

    # 133 -> ret_request_random_rank_pvp_opponent push (no session reply)
    await c.send_request(P.REQUEST_RANDOM_RANK_PVP_OPPONENT, {})
    ret = await _collect_push(c, P.RET_REQUEST_RANDOM_RANK_PVP_OPPONENT)
    assert ret is not None, "ret_request_random_rank_pvp_opponent push"
    assert ret.body[0] == 3, "picker always shows three opponent cards"
    looks = ret.body[1]                 # List<character_look>
    assert isinstance(looks, list) and len(looks) == 3
    ranks = ret.body[2]                 # List<int> rankPos
    assert isinstance(ranks, list) and len(ranks) == 3
    card = sproto.decode_typed(looks[0],
                               {0: "i", 1: "o", 3: "o", 4: "o"})
    target = card[0]                    # the Fight button id for card 0

    # 135 -> rank_pvp_create_zombie_user (544) hands the client a full
    # SprotoType.character for the opponent (CreateZombiePlayer + the
    # PVPBeforeStartRoot page), then the empty rank_pvp_start push starts the
    # ladder scene. 544 must arrive first or the zombie never spawns.
    await c.send_request(P.SELECT_PK_CHARACTER, {0: target})
    zombie = await _collect_push(c, P.RANK_PVP_CREATE_ZOMBIE_USER)
    assert zombie is not None, "rank_pvp_create_zombie_user push"
    chars = sproto.decode_typed(zombie.body[0], {0: "i", 1: "o", 2: "o"})
    assert chars[0] == target, "zombie carries the picked opponent id"
    gen = sproto.decode_typed(chars[1], {0: "s", 1: "i"})
    assert gen[0], "zombie general has a name"
    assert gen[1] in (0, 1, 2, 3), "zombie profession"
    att = sproto.decode_typed(chars[2], {3: "i"})
    assert att[3] > 0, "zombie combValue (pre-battle page label)"
    start = await _collect_push(c, P.RANK_PVP_START)
    assert start is not None, "rank_pvp_start push after select_pk_character"

    # attack until the server reports the opponent dead — the client wire is
    # {characterId(0), damage(1)}, never damage alone on field 0
    for _ in range(40):
        resp = await c.rpc(P.RANK_PVP_PLAYER_ATTACK, {0: target, 1: 60})
        if resp.body[1] == 0:
            break
    assert resp.body[1] == 0, "opponent hp reaches 0"

    result = await _collect_push(c, P.TIANTTI_RESULT)
    assert result is not None, "tiantti_result push"
    assert result.body[0] == 1, "win"
    items = result.body[1]
    assert isinstance(items, list) and len(items) == 2, "win reward items"
    assert result.body[2] == 1          # pre-rank 1 (fresh ladder)
    assert result.body[3] == 1          # post-win still rank 1
    assert result.body[4] == 1          # best rank 1

    reward = await _collect_push(c, P.RANK_PVP_REWARD)
    assert reward is not None
    assert reward.body[0] == economy.RANK_PVP["win_gold"]

    # 210 -> syn_rank_pvp_data push refreshes the ladder UI
    await c.send_request(P.REQUEST_RANK_PVP_DATA, {})
    syn = await _collect_push(c, P.SYN_RANK_PVP_DATA)
    assert syn is not None, "syn_rank_pvp_data push"
    assert syn.body[0] > 0              # combValue (combat power)
    assert syn.body[1] == economy.RANK_PVP["max_times"] - 1, "one fight used"
    assert syn.body[2] == 1             # rankPos
    assert syn.body[6] == 1             # winCount

    # history: request_rank_pvp_history is one-way; the server PUSHES
    # rank_pvp_history (546) with a string list of "<text>^<unix-sec>" lines
    # (PVPLogUIRootLogic.GetLogs splits on '^' and parses the last field)
    hist = await c.rpc(P.REQUEST_RANK_PVP_HISTORY, {})
    assert hist is not None and hist.type == P.RANK_PVP_HISTORY
    lines = _decode_string_list(hist.body[0])
    assert len(lines) == 1
    text, _, stamp = lines[0].rpartition("^")
    assert "defeated" in text
    assert int(stamp) > 0

    # win-count reward: 1 win -> not yet claimable (needs 5)
    resp = await c.rpc(P.TIANTI_REQ_WIN_COUNT_REWARDS, {})
    assert resp.body[0] == 2

    await c.close()


@pytest.mark.asyncio
async def test_rank_pvp_other_player_die_force_win(server):
    """Ladder win via rank_pvp_other_player_die (137, EMPTY request body):
    RankPVPLocalSceneManager.SuccessMission() fires it when the zombie
    opponent dies (the client request class has NO fields). The server forces
    the win and pushes tiantti_result + rank_pvp_reward."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "ZombieWin")
    try:
        await c.send_request(P.REQUEST_RANDOM_RANK_PVP_OPPONENT, {})
        ret = await _collect_push(c, P.RET_REQUEST_RANDOM_RANK_PVP_OPPONENT)
        assert ret is not None
        card = sproto.decode_typed(ret.body[1][0], {0: "i"})
        target = card[0]
        await c.send_request(P.SELECT_PK_CHARACTER, {0: target})
        assert await _collect_push(c, P.RANK_PVP_CREATE_ZOMBIE_USER) is not None
        assert await _collect_push(c, P.RANK_PVP_START) is not None

        # 137 empty body (success mission) -> ladder resolved as a win
        resp = await c.rpc(P.RANK_PVP_OTHER_PLAYER_DIE, {})
        assert resp.body[1] == 0, "opponent hp 0 after force kill"

        result = await _collect_push(c, P.TIANTTI_RESULT)
        assert result is not None
        assert result.body[0] == 1, "win"
        reward = await _collect_push(c, P.RANK_PVP_REWARD)
        assert reward is not None
        assert reward.body[0] == economy.RANK_PVP["win_gold"]
        wins = srv.db.get_progress(char_id, "pvp_wins")
        assert wins == 1
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_real_pvp_register_matches_pair(server):
    """real_pvp_register(138) toggles the live 1v1 queue; two queued players
    are paired and both receive real_pvp_state(548)+real_pvp_start(549).

    The v235 NetReceiver wires real_pvp_state and real_pvp_start as pushes
    (548 no-op, 549 -> SceneManager.StartGame) — this is the ONLY client-side
    entry to the live-pvp fight, so the match making must exercise those
    exact pushes with empty bodies (the client's request classes have no
    fields).
    """
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "LiveA")
    b, b_id = await login_and_pick(
        game_port, "LiveB", account=fresh_account(srv))
    c, c_id = await login_and_pick(
        game_port, "LiveC", account=fresh_account(srv))

    # one player joins the queue and waits (no partner yet)
    await a.rpc(P.REAL_PVP_REGISTER, {0: 1})
    assert await a.next_push(P.REAL_PVP_STATE, timeout=1.0) is None
    assert srv.real_pvp_queue == [a_id]

    # the second player's join pairs both: FIFO match, queue drained
    await b.rpc(P.REAL_PVP_REGISTER, {0: 1})
    for cli in (a, b):
        state = await cli.next_push(P.REAL_PVP_STATE, timeout=3.0)
        start = await cli.next_push(P.REAL_PVP_START, timeout=3.0)
        assert state is not None and state.body == {}, "548 empty push"
        assert start is not None and start.body == {}, "549 empty push"
    assert srv.real_pvp_queue == []

    # a third player leaves without ever matching
    await c.rpc(P.REAL_PVP_REGISTER, {0: 1})
    assert srv.real_pvp_queue == [c_id]
    await c.rpc(P.REAL_PVP_REGISTER, {0: 0})
    assert srv.real_pvp_queue == []

    await a.close()
    await b.close()
    await c.close()


@pytest.mark.asyncio
async def test_tower_climb_and_rewards(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Climber")
    srv.db.add_exp(char_id, 10**12)        # tower reward exp must stay raw
    # top up so the diamond wipe (10) + reset (20) fit, isolating the tower
    # state logic from the starting-currency default
    srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 100)

    TI = {0: "i", 1: "i", 4: "i", 5: "i", 6: "i"}   # tower_info decode
    # request_tower_copy_info(202) has no response class; the server PUSHES
    # ret_request_tower_copy_info(606) {tower_info(0), specials(2)}.
    resp = await c.push_rpc(P.REQUEST_TOWER_COPY_INFO, {},
                            P.RET_REQUEST_TOWER_COPY_INFO)
    tower = sproto.decode_typed(resp.body[0], TI)
    assert tower[0] == 0            # current floor (cleared top)
    assert tower[6] == economy.TOWER["max_floor"]

    # continue_tower_copy(205) deploys floor 1 (clears floor 0) and pushes
    # the floor NPC; nothing is echoed on the session.
    await c.send_request(P.CONTINUE_TOWER_COPY, {})
    f = await _collect_push(c, P.NPC_CREATE)
    assert f is not None, "tower floor npc spawned"
    assert srv.db.get_progress(char_id, "tower_floor") == 1

    # grant_tower_reward(203) {type 0} pays the real ShowRewardData of the
    # cleared floors [cur_floor..floor] via ret_grant_tower_reward(625).
    import server.game_data as GD
    exp0 = dict((int(i), int(n)) for i, _q, n in GD.show_reward("34001"))
    assert exp0[1001] > 0
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    exp_before = srv.db.get_character(char_id)["exp"]
    resp = await c.push_rpc(P.GRANT_TOWER_REWARD, {0: 0},
                            P.RET_GRANT_TOWER_REWARD)
    assert resp.body[0] == 0
    assert resp.body[1] == 0
    got = _decode_item_list(resp.body[2])
    assert got[str(1001)] == exp0[1001]
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        gold_before + exp0[1001]
    assert srv.db.get_character(char_id)["exp"] == exp_before + exp0[2001]
    assert srv.db.get_progress(char_id, "tower_paid_floor") == 1

    # wipe out blocks (wipeType 0 = free) clear the next 5 floors instantly
    # (ret_tower_wipe_out(607) tower_info), showing the rewards page state 2.
    resp = await c.push_rpc(P.TOWER_WIPE_OUT, {0: 0}, P.RET_TOWER_WIPE_OUT)
    tower = sproto.decode_typed(resp.body[0], TI)
    assert tower[0] == 6
    assert tower[4] == 2            # wipe_out_state 2 = rewards page shown
    assert srv.db.get_progress(char_id, "tower_floor") == 6

    # wipeType 1 (special) is diamond-paid with a state-1 countdown
    resp = await c.push_rpc(P.TOWER_WIPE_OUT, {0: 1}, P.RET_TOWER_WIPE_OUT)
    tower = sproto.decode_typed(resp.body[0], TI)
    assert tower[4] == 1
    assert tower[5] > 0  # wipe_time = server-now + block ExistTime

    # reset is blocked while a wipe is in progress (client also hides it)
    resp = await c.push_rpc(P.TOWER_RESET, {}, P.RET_TOWER_RESET)
    assert resp.body[0] is False

    # once the countdown completes (state 2), reset spends diamonds and
    # rewinds (ret_tower_reset(626)); a fresh account gets one free daily reset
    srv.db.set_progress(char_id, "tower_wipe_state", 2)
    srv.db.set_progress(char_id, "tower_wipe_time", 0)
    diamonds = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    resp = await c.push_rpc(P.TOWER_RESET, {}, P.RET_TOWER_RESET)
    assert resp.body[0] is True
    assert srv.db.get_progress(char_id, "tower_floor") == 0
    assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
        diamonds - economy.TOWER["reset_diamond_cost"]

    # the second reset is rejected (the free daily reset is used up)
    resp = await c.push_rpc(P.TOWER_RESET, {}, P.RET_TOWER_RESET)
    assert resp.body[0] is False
    await c.close()


@pytest.mark.asyncio
async def test_multi_tower_reward_claims(server):
    import server.game_data as GD
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "MTower")
    try:
        # open_multi_tower_reward(283) {index, floor}: index 0 picks
        # MultiTowerData floor 0's DropIDBox1 (34001); the grant rides
        # SHOW_REWARD_ITEMS_TIPS(638) — never a session reply (283 has no
        # client response class).
        row0 = next(r for r in GD.game_tables()["MultiTowerData"]
                    if r["FloorID"] == "0")
        exp = dict((int(i), int(n)) for i, _q, n in
                   GD.show_reward(row0["DropIDBox1"]))
        assert exp[1001] > 0
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        await c.send_request(P.OPEN_MULTI_TOWER_REWARD, {0: 0, 1: 0})
        tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
        assert tips is not None, "multi-tower box reward tip"
        assert _tip_items(tips).get("1001") == exp[1001]
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
            gold_before + exp[1001]

        # second open of the same box grants nothing (claim persisted)
        await c.send_request(P.OPEN_MULTI_TOWER_REWARD, {0: 0, 1: 0})
        dup = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=0.5)
        assert dup is None, "box cannot be claimed twice"

        # index 1 opens Box2 — same drop table, independent claim state
        await c.send_request(P.OPEN_MULTI_TOWER_REWARD, {0: 1, 1: 0})
        tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
        assert tips is not None
        assert _tip_items(tips).get("1001") == exp[1001]

        # index 3 selects SpecialDropId, which is empty on every real row
        await c.send_request(P.OPEN_MULTI_TOWER_REWARD, {0: 3, 1: 0})
        assert await c.next_push(P.SHOW_REWARD_ITEMS_TIPS,
                                 timeout=0.5) is None

        # unknown floor -> nothing granted
        await c.send_request(P.OPEN_MULTI_TOWER_REWARD, {0: 0, 1: 9999})
        assert await c.next_push(P.SHOW_REWARD_ITEMS_TIPS,
                                 timeout=0.5) is None
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_slot_machine_spin_and_pool(server):
    """Faithful slot flow (v235 client semantics): spins cost DIAMONDS per the
    SlotAutoData table, one tier-1 spin = one SlotData outcome whose real
    ShowRewardData items are granted and replayed in ret_spin_slot.slot_items.
    Retag 633/634/635 are pushes (the client's NetReceiver only decodes the
    ret_* tags), so every request is answered by a push, never a session echo.
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Gambler")
    srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 10000)

    SLOT_ITEM = {0: "s", 1: "s", 2: "oa"}
    # ret_slot_info(633) {slot_info(0), slot_datas(1), slot_items(2)}
    resp = await c.rpc(P.REQUEST_SLOT_INFO, {})
    assert resp.body[1] is not None
    datas = decode_object_array(resp.body[1])
    assert len(datas) == 31, "real SlotData rows surfaced"
    entries = [sproto.decode_typed(d, {0: "s", 7: "i"}) for d in datas]
    assert all(e[0] for e in entries)
    # slot_info: tag1 = free spins, tag2 = sum counter (decode order in the
    # decompiled slot_info class is case 1 then case 2)
    info = sproto.decode_typed(resp.body[0], {1: "i", 2: "i"})
    assert info[1] == 0 and info[2] == 0

    spins = 5
    cost = economy.SLOT["spin_cost"]
    dia_before = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    won_diamond = 0
    for _ in range(spins):
        resp = await c.rpc(P.SPIN_SLOT, {0: "1"})
        # ret_spin_slot(634) {slot_info(0), slot_items(1) map keyed by uuid}
        reels = [sproto.decode_typed(r, SLOT_ITEM)
                 for r in decode_object_array(resp.body[1])]
        assert len(reels) == 1, "tier-1 spin = one SlotData outcome"
        for r in reels:
            assert int(r[1]) > 0     # maps to a renderable SlotData row
            for itemb in decode_object_array(r[2] or b""):
                i = sproto.decode_typed(itemb, {0: "s", 1: "i", 3: "i"})
                assert i[0], "every reel's granted items carry an itemId"
                if i[0] == "1003":   # diamond currency wins are granted
                    won_diamond += i[1]
    # the server charged the diamond fee and granted exactly the announced
    # diamond wins (net balance reflects both, plus the non-diamond grants)
    dia_after = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
    assert dia_after == dia_before - spins * cost + won_diamond
    # the sum counter accrued and survives a re-open
    resp = await c.rpc(P.REQUEST_SLOT_INFO, {})
    assert sproto.decode_typed(resp.body[0], {2: "i"})[2] == spins

    # accumulate to the client's SumMaxLimit (10) then claim the pity bonus
    srv.db.set_progress(char_id, "slot_sum", 10)
    # ret_slot_sum_reward(635) {items(0 list<item>), sumNum(1)}
    resp = await c.rpc(P.REQUEST_SLOT_SUM_REWARD, {})
    items = [sproto.decode_typed(b, {0: "s", 1: "i"})
             for b in decode_object_array(resp.body[0])]
    assert len(items) == len(economy.SLOT["sum_bonus_items"])
    assert resp.body[1] == 0, "sum counter resets after the claim"
    assert srv.db.get_progress(char_id, "slot_sum") == 0
    await c.close()


@pytest.mark.asyncio
async def test_slot_roll_uses_real_slotdata_prob(server):
    """The slot outcome must be drawn against the REAL SlotData `Prob` /
    `Prob_Free` columns (SlotData.cs), not guessed weights: zero-weight rows
    are excluded and the 9999 no-reward row can never be returned."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "GamblerProb")
    try:
        handlers = srv.handlers
        # capture the weight list random.choices receives
        import random as _random
        captured = {}

        def fake_choices(population, weights=None, k=1):
            captured["w"] = list(weights or [1] * len(population))
            captured["pool"] = population
            item = population[0]
            return [item] * k

        orig = _random.choices
        _random.choices = fake_choices
        try:
            handlers._roll_slot_row()
        finally:
            _random.choices = orig
        rows = GD.slot_outcome_rows()
        probs = [int(r.get("Prob") or 0) for r in rows]
        assert captured["w"] == probs, (
            "paid spin must weight each row by SlotData.Prob"
        )
        # free spins weight by Prob_Free
        _random.choices = fake_choices
        try:
            handlers._roll_slot_row(free=True)
        finally:
            _random.choices = orig
        free_probs = [int(r.get("Prob_Free") or 0) for r in rows]
        assert captured["w"] == free_probs

        # row 9999 (no RewardMap) is never in the playable pool
        assert not any(str(r.get("ID")) == "9999" for r in captured["pool"])
        # every weight is non-negative
        assert all(w >= 0 for w in captured["w"])
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_slot_reward_claim_acks(server):
    """request_slot_reward {uuid(0 STRING)} is fire-and-forget.

    The real client has NO response/ret class for 249 (NetReceiver registers
    only ret_slot_info 633 / ret_spin_slot 634 / ret_slot_sum_reward 635), so
    the server must accept the claim WITHOUT emitting a frame — a reply would
    hit the client with no decoder and error out."""
    srv, gate_port, game_port = server
    c, _ = await login_and_pick(game_port, "SlotWinner")

    await c.drain(quiet=0.2, timeout=1.0)
    await c.send_request(P.REQUEST_SLOT_REWARD, {0: "u6af0c1e"})
    try:
        data = await asyncio.wait_for(c.reader.read(8192), 0.8)
    except asyncio.TimeoutError:
        data = None
    assert data is None or len(data) == 0, "server must not reply to 249"
    await c.close()


@pytest.mark.asyncio
async def test_map_and_line_helpers(server):
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "Mapper")
    b, _ = await login_and_pick(game_port, "LineHop",
                                account=fresh_account(srv))

    resp = await a.rpc(P.REQUEST_LINE_STATE, {0: "11"})
    counts = resp.body[2]             # UPDATE_LINE_STATE line_states (ia)
    assert sum(counts) == 2, "both players on the main map"

    # b switches to line 1 — a no longer sees b's line
    resp = await b.rpc(P.CHANGE_SCENE_LINE, {0: 1})
    assert resp.body[0] == 0
    resp = await a.rpc(P.REQUEST_LINE_STATE, {0: "11"})
    counts = resp.body[2]
    assert counts[0] == 1 and counts[1] == 1

    # enter_new_map to map "1" (must be a REAL MapInfoData id — "2" is
    # not defined in the APK's table, so the server refuses it silently)
    resp = await a.rpc(P.ENTER_NEW_MAP, {0: "1"})
    assert resp.body == {}, "fire-and-forget 106: an {0:0} ack would decode "\
        "as the STRING mapInfoId field and desync the client"
    assert a_id not in [p.char_id for p in
                        srv.world.maps.get("11", {}).values()]
    wp = srv.sessions[a_id].world_player
    assert wp.map_id == "1", "enter_new_map moved the player to map 1"
    pos_before = tuple(wp.pos[k] for k in ("x", "y", "z"))
    # enter_teleport_point is the survive run's transport tower: it respawns
    # IN PLACE (the map's RelifePos) and is never a scene switch home.
    resp = await a.rpc(P.ENTER_TELEPORT_POINT, {0: 1})
    assert resp.body[0] == 0
    assert wp.map_id == "1", \
        "teleport tower respawns inside the current map, not the city"
    assert tuple(wp.pos[k] for k in ("x", "y", "z")) == pos_before, \
        "map 1 has no RelifePos slots so the position is untouched"

    # request carries a characterId; response is {state, mapid(string)}
    resp = await a.rpc(P.UPDATE_PLAYER_MAP_INFO, {0: a_id})
    assert resp.body[0] == 0 and resp.body[1] == "1"
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_enter_new_map_scene_handoff(server):
    """enter_new_map (106) must hand the client off to the new scene:
    push enter_map(503) {mapInfoId} + main_player_create(504) so the client
    LoadScenes (enter_map_handler) and answers map_ready(100), which re-joins
    the player on the target map and pushes the aoi/npc burst. Swapping
    server state with aoi pushes against the OLD scene made teleports look
    like no-ops (wait box timed out at 10 s without a scene change)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Navigator")
    try:
        assert char_id in [p.char_id for p in
                           srv.world.maps.get("11", {}).values()]
        target = "101"          # any real MapInfoData row != the main city
        assert target != "11" and target in GD.map_ids()
        await c.drain(0.1)
        # fire-and-forget: reply stays empty (an int ack would decode as the
        # STRING mapInfoId field and desync sproto)
        resp = await c.rpc(P.ENTER_NEW_MAP, {0: target})
        assert resp.body == {}
        em = await c.next_push(P.ENTER_MAP, timeout=2.0)
        assert em is not None and em.body[0] == target
        mpc = await c.next_push(P.MAIN_PLAYER_CREATE, timeout=2.0)
        assert mpc is not None
        # not joined to the target map until map_ready confirms the scene is up
        assert char_id not in [p.char_id for p in
                               srv.world.maps.get(target, {}).values()]
        await c.send_request(P.MAP_READY, {})
        # sync_watch_video_info is pushed ONLY by h_map_ready (never by the
        # enter_new_map burst), so its arrival proves the scene handoff ran
        vid = await c.next_push(P.SYNC_WATCH_VIDEO_INFO, timeout=2.0)
        assert vid is not None
        await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2.0)
        assert char_id in [p.char_id for p in
                           srv.world.maps.get(target, {}).values()]
        assert char_id not in [p.char_id for p in
                               srv.world.maps.get("11", {}).values()]
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_use_skill_buff_empty_ack(server):
    """use_skill_buff (209) has NO response class and its request field 0 is
    List<buff> — an int ack decoded there throws 'invalid array value' and
    desyncs the client (caught by the real Mono sim in social_flow.json).
    The server must ack with an EMPTY body."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "BuffReporter")
    try:
        await c.drain(0.4)
        buff = sproto.encode_object({0: char_id, 1: "30001"})
        resp = await c.rpc(P.USE_SKILL_BUFF,
                           {0: sproto.encode_object_array([buff])})
        assert resp.body == {}, "empty ack; {0:0} would read as List<buff>"
        # a malformed (non-list) payload also gets the empty ack, not an int
        resp = await c.rpc(P.USE_SKILL_BUFF, {0: "bogus"})
        assert resp.body == {}
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_misc_progress_tags(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Progressor")

    resp = await c.rpc(P.TUTORIAL_FINISH, {})
    assert resp.body[0] == 0
    assert srv.db.get_progress(char_id, "tutorial_done") == 1

    resp = await c.rpc(P.UNLOCK_FUNCTION_COMPLETE, {0: "7"})
    assert resp.body[0] == "0"   # ack decodes via request class (field 0 str)
    assert srv.db.get_progress(char_id, "unlock_func_7") == 1

    resp = await c.rpc(P.RE_NAME, {0: "NewAlias"})
    assert resp.body[0] == "NewAlias"  # ret_re_name {newName, state}
    assert resp.body[1] == 1
    assert srv.db.get_character(char_id)["name"] == "NewAlias"

    resp = await c.rpc(P.CHANGE_SHOW_TYPE, {0: 2})
    assert resp.body[0] == 0

    resp = await c.rpc(P.START_DOWNLOAD, {})
    assert resp.body is not None
    resp = await c.rpc(P.DOWNLOAD_FINISH, {})
    assert resp.body is not None
    await c.close()
