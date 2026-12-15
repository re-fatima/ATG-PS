"""End-to-end tests for wild boss (raid boss) and survive mode — using the
real decompiled tag flows: request_wild_boss_info(200)/enter_wild_boss(201)
and request_survive_top(245)/enter_survive_batttle(246)/
survive_battle_finish(637)."""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import decode_object_array, login_and_pick


@pytest.mark.asyncio
async def test_wild_boss_info_and_enter(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BossHunter")

    kind_def = economy.NPC_KINDS[economy.WILD_BOSS["kind"]]
    boss_npcdataid = kind_def["npcdataid"]

    # ret_request_wild_boss_info(605) {activity_info(0)} — every PVP==0 row
    # (activity Type 5) surfaces; state is 1 while its daily window is open
    resp = await c.rpc(P.REQUEST_WILD_BOSS_INFO, {})
    acts = [sproto.decode_typed(b, {0: "s", 2: "i", 3: "i", 8: "i"})
            for b in decode_object_array(resp.body[0])]
    assert acts, "at least one wild-boss activity row"
    assert all(a[0] and a[2] == 5 for a in acts)   # ID strings, Type 5
    # every ID must be a real WildBossData row the client can look up; the
    # "PVE-BOSS"/"PVP-BOSS" category headers are not in the client table and
    # crashed SyncWildBossInfoData with a NullReference on boss-panel open.
    assert all(str(a[0]).isdigit() for a in acts), acts
    from server import game_data as GD
    real_ids = {str(r.get("ID")) for r in
                (GD.game_tables().get("WildBossData") or [])
                if str(r.get("ID") or "").isdigit()}
    assert {str(a[0]) for a in acts} <= real_ids
    assert any(a[3] in (0, 1) for a in acts)

    resp = await c.rpc(P.ENTER_WILD_BOSS, {})
    assert resp.body[0] == ""   # echoes ID through enter_wild_boss.request

    # the boss sync arrives as npc_create + countdown pushes (older map-npc
    # pushes from login may still be queued, so match on the boss kind)
    boss_kind = economy.WILD_BOSS["kind"]
    npc = await c.next_push(P.NPC_CREATE)
    deadline = asyncio.get_event_loop().time() + 3.0
    while npc is not None:
        blob = sproto.decode_typed(sproto.as_bytes(npc.body[0]),
                                   {0: "i", 1: "s", 2: "i", 3: "i", 4: "i",
                                    15: "i", 16: "i", 17: "i", 18: "i"})
        if blob[1] == boss_npcdataid:
            break
        npc = await c.next_push(P.NPC_CREATE, timeout=1.0) if \
            asyncio.get_event_loop().time() < deadline else None
    assert blob[1] == boss_npcdataid
    assert blob[3] == kind_def["max_hp"]
    cd = await c.next_push(P.COUNT_DOWN)
    assert cd is not None and cd.body[0] == economy.WILD_BOSS["countdown"]

    # the boss exists in the world registry for map 1
    map_bosses = srv.world.bosses.get("11")
    assert map_bosses is not None

    # the boss scene polls request_battle_info(231); the server pushes
    # ret_battle_info(627) {battle_info, type} with the participant seeded
    frame = await c.rpc(P.REQUEST_BATTLE_INFO, {})
    assert frame is not None and frame.type == P.RET_BATTLE_INFO
    assert frame.body[1] == 0, "non-bar-fight battle uses the generic type"
    info = sproto.decode_typed(sproto.as_bytes(frame.body[0]),
                               {0: "oa", 1: "i", 2: "i", 5: "i"})
    rows = [sproto.decode_typed(r, {0: "s", 1: "i", 2: "i"})
            for r in info[0]]
    assert len(rows) == 1 and rows[0][2] == char_id
    assert rows[0][1] == 0 and info[1] == 1

    # killing the boss credits its real HP to the board (attack_local_npc ->
    # the kill path -> battle board)
    b = srv.world.bosses.get("11")
    b.hp = 1
    resp = await c.rpc(P.ATTACK_LOCAL_NPC, {0: b.npc_id, 1: "1"})
    assert resp.body[0] == 0
    frame = await c.rpc(P.REQUEST_BATTLE_INFO, {})
    info = sproto.decode_typed(sproto.as_bytes(frame.body[0]),
                               {0: "oa", 1: "i", 2: "i", 3: "i", 4: "s"})
    rows = [sproto.decode_typed(r, {0: "s", 1: "i", 2: "i"})
            for r in info[0]]
    assert rows[0][1] == kind_def["max_hp"], "boss kill = real NpcData HP"
    assert info[2] == kind_def["max_hp"] and info[3] == kind_def["max_hp"]
    assert info[4] == "BossHunter", "lastKill is the killer's name"
    await c.close()


@pytest.mark.asyncio
async def test_survive_run_full_flow(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "Survivor")
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

    # leaderboard starts empty for this character
    # ret_request_survive_top(636) {score_infos(0), my_rank, my_score, end_time}
    resp = await c.rpc(P.REQUEST_SURVIVE_TOP, {})
    entries = resp.body[0]              # decoded "oa"
    if entries:
        elems = entries if isinstance(entries, list) else [entries]
        for e in elems:
            d = sproto.decode_typed(sproto.as_bytes(e), {0: "i", 1: "s", 2: "i"})
            assert d[1] != "Survivor"
    assert resp.body[1] == 0            # not yet ranked

    # shrink the run's countdown so the server-side finish fires in-test; the
    # real client's enter_survive_batttle {id, floor, type} is honored (id is
    # a STRING on the wire)
    old = economy.SURVIVE["countdown"]
    economy.SURVIVE["countdown"] = 1
    try:
        # enter survive floor 0 -> 2 thugs spawn
        resp = await c.rpc(P.ENTER_SURVIVE_BATTLE, {0: "1001", 1: 0})
        assert resp.body[0] == "1001"   # echoes ID through the request class
        em = await c.next_push(P.ENTER_MAP)
        assert em is not None and em.body[0] == "1101", \
            "survive battles must hand off to the survival scene (1101)"
        cd = await c.next_push(P.COUNT_DOWN)
        assert cd is not None and cd.body[0] == 1

        # server session owns the wave npc ids
        sess = None
        for m in srv.world.maps.values():
            for wp in m.values():
                if wp.char_id == char_id:
                    sess = wp.conn
        assert sess is not None and sess.copy_scene is not None
        npc_ids = list(sess.copy_scene["npc_ids"])
        assert len(npc_ids) == 2

        # kill the wave before the countdown expels the run (real wire:
        # characterId(0) = npc ServerId, npcdataid(1) = NpcData row string)
        for npc_id in npc_ids:
            resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                               {0: npc_id, 1: "21131", 2: 0, 3: 0, 4: 0})
            assert resp.body[0] == 0

        # when the countdown elapses the server finalizes the run by itself:
        # survive_battle_finish {info(string)} is pushed (the client never
        # sends this tag) with the floor-scaled payout
        fin = await c.next_push(P.SURVIVE_BATTLE_FINISH)
        assert fin is not None
        assert isinstance(fin.body[0], str) and "floor 0" in fin.body[0]
        reward_gold = economy.SURVIVE["reward"]["gold"]  # floor 0 x1
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
            gold_before + reward_gold - 10   # per-kill gold also credited

        # leaderboard now records the floor as the character's best
        resp = await c.rpc(P.REQUEST_SURVIVE_TOP, {})
        elems = resp.body[0] if isinstance(resp.body[0], list) \
            else [resp.body[0]]
        found = False
        for e in elems:
            d = sproto.decode_typed(sproto.as_bytes(e),
                                    {0: "i", 1: "s", 2: "i"})
            if d[1] == "Survivor":
                assert d[2] == 0
                found = True
        assert found, "survivor appears on the leaderboard"
        assert resp.body[1] >= 1            # my_rank is 1..N after scoring
    finally:
        economy.SURVIVE["countdown"] = old
    await c.close()


@pytest.mark.asyncio
async def test_survive_enter_spawns_escalating_waves(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DeepWave")

    # long countdown so the run stays live while we inspect the spawn
    old = economy.SURVIVE["countdown"]
    economy.SURVIVE["countdown"] = 60
    try:
        # floor 4 -> 6 npcs, kinds include enforcers (kind 2)
        resp = await c.rpc(P.ENTER_SURVIVE_BATTLE, {0: "1002", 1: 4})
        assert resp.body[0] == "1002"   # echoes ID through the request class
        sess = None
        for m in srv.world.maps.values():
            for wp in m.values():
                if wp.char_id == char_id:
                    sess = wp.conn
        state = sess.copy_scene
        assert state["survive_id"] == "1002"
        assert len(state["npc_ids"]) == 6
    finally:
        economy.SURVIVE["countdown"] = old
    await c.close()


@pytest.mark.asyncio
async def test_teleport_tower_respawns_in_survive_map(server):
    """enter_teleport_point (251) must respawn INSIDE the current map.

    SurvivalBattleSceneManager.OnArriveTelePortPoint sends it on reaching a
    transport tower mid-run. The old handler expelled the player to the main
    city while the run kept playing client-side; now it picks a random
    RelifePos slot of the survive map and never switches scenes.
    """
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TowerHop")
    assert c is not None and char_id
    old = economy.SURVIVE["countdown"]
    economy.SURVIVE["countdown"] = 60
    try:
        resp = await c.rpc(P.ENTER_SURVIVE_BATTLE, {0: "1001", 1: 0})
        assert resp.body[0] == "1001"
        await c.next_push(P.ENTER_MAP)      # drain the handoff

        sess = None
        for m in srv.world.maps.values():
            for wp in m.values():
                if wp.char_id == char_id:
                    sess = wp.conn
        wp = sess.world_player
        assert wp.map_id == "1101", "survive run holds the player on map 1101"

        resp = await c.rpc(P.ENTER_TELEPORT_POINT, {0: 99})
        assert resp.body[0] == 0
        assert wp.map_id == "1101", \
            "teleport tower respawns inside the survive map, not the city"
        assert (wp.pos["x"], wp.pos["y"], wp.pos["z"]) in {
            p[:3] for p in _relife_points(srv, "1101")}, \
            "the new position is one of map 1101's RelifePos slots"
    finally:
        economy.SURVIVE["countdown"] = old
    await c.close()


def _relife_points(srv, map_id):
    from server import game_data as GD
    row = next((r for r in (GD.game_tables().get("MapInfoData") or [])
                if r.get("ID") == map_id), None)
    vals = [int(v) for v in (row or {}).get("RelifePos", "").split("#") if v]
    return [tuple(vals[i:i + 4]) for i in range(0, len(vals), 4)]
