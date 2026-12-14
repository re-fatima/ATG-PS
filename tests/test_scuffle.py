"""Scuffle (violent-street PVP copy) tests.

Client flow (DailyCopyUIRootLogic / ScuffleAreaInfoRoot):
  enter_scuffle_batttle(273) {ID, floor} with CopySceneChange=true
  -> the server ports the player to ScuffleData MapID (floor 0) or
     MapID2 (floor 1) like any map switch. ScuffleData ID 1201,
     CopySceneData 1201: MinLevel 19, MaxLevel 80, MaxPlayNum 10/day.
A registered-but-unused client pickup (ask_pickup_item 119, no decompiled
send site) is also exercised to prove the server accepts it.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                 login_and_pick)


def _scuffle_blob(elems):
    """Decode the copyscene_info blob whose copy id is 1201 (the scuffle)."""
    if not isinstance(elems, list):
        elems = decode_object_array(sproto.as_bytes(elems))
    for e in elems:
        d = sproto.decode_typed(e, {0: "s", 1: "i", 2: "i", 3: "i",
                                    4: "s", 5: "i", 6: "i"})
        if d[0] == "1201":
            return d
    return None


async def _ask_copyscenes(c):
    resp = await c.rpc(P.ASK_COPYSCENES_INFO, {})
    return _scuffle_blob(resp.body[0])


def _set_level(srv, char_id, level):
    srv.db._conn.execute(
        "UPDATE characters SET level=? WHERE id=?", (level, char_id))
    srv.db._conn.commit()


def _session(srv, char_id):
    for s in srv.sessions.values():
        wp = getattr(s, "world_player", None)
        if wp is not None and wp.char_id == char_id:
            return s
    return None


@pytest.mark.asyncio
async def test_scuffle_level_gate_then_enter(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Scuffler")

    # characters are seeded at level 80; drop to 5 -> below the 19-80 gate
    _set_level(srv, char_id, 5)
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 0})
    assert resp.body[0] == "3"   # string ack via request class {ID, floor}

    # unknown scuffle id -> rejected
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "wrong", 1: 0})
    assert resp.body[0] == "2"   # string ack via request class {ID, floor}

    _set_level(srv, char_id, 19)
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 0})
    assert resp.body[0] == "1201"   # echoes ID through the request class

    sess = _session(srv, char_id)
    assert sess is not None and sess.world_player.map_id == "1201"
    em = await c.next_push(P.ENTER_MAP)
    assert em is not None and em.body[0] == "1201", \
        "scuffle entry must hand off the scene via enter_map"

    # the daily panel's CurNum (MaxPlayNum 10) was decremented once
    from server import economy
    key = "scuffle_used_%s" % economy.day_key()
    assert srv.db.get_progress(char_id, key) == 1

    # floor 1 -> ScuffleData MapID2 (1202)
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 1})
    assert resp.body[0] == "1201"   # echoes ID through the request class
    assert sess.world_player.map_id == "1202"
    assert char_id in srv.world.maps.get("1202", {})
    em2 = await c.next_push(P.ENTER_MAP)
    assert em2 is not None and em2.body[0] == "1202", \
        "scuffle floor 1 handoff targets map 1202"
    await c.close()


@pytest.mark.asyncio
async def test_scuffle_leave_warps_back_to_origin(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "ScuffleLeave")
    _set_level(srv, char_id, 19)
    wp = _session(srv, char_id).world_player
    city = wp.map_id
    assert city in srv.world.maps and char_id in srv.world.maps[city], \
        "sanity: the player starts registered in the city roster"

    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 0})
    assert resp.body[0] == "1201"
    assert wp.map_id == "1201"
    assert char_id in srv.world.maps.get("1201", {}), \
        "scuffle entry moved the roster into the scuffle map"
    assert char_id not in srv.world.maps.get(city, {}), \
        "...and left the city roster"
    em0 = await c.next_push(P.ENTER_MAP)
    assert em0 is not None and em0.body[0] == "1201", \
        "drain the entry-handoff push first"

    resp = await c.rpc(P.LEAVE_COPY_SCENE, {})
    assert resp.body[0] == 0
    assert wp.map_id == city, "leave_copy_scene must warp back to the origin"
    assert char_id in srv.world.maps.get(city, {}), \
        "the player is re-registered in the city roster"
    assert char_id not in srv.world.maps.get("1201", {}), \
        "and removed from the scuffle roster"
    em = await c.next_push(P.ENTER_MAP)
    assert em is not None and em.body[0] == city, \
        "the return handoff pushes enter_map to the origin map"
    await c.close()


@pytest.mark.asyncio
async def test_scuffle_daily_cap(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Scuffler2")
    _set_level(srv, char_id, 19)

    from server import economy
    key = "scuffle_used_%s" % economy.day_key()
    srv.db.set_progress(char_id, key, 9)         # 9 of 10 used today

    for _ in range(3):
        resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 0})
    assert resp.body[0] == "4"                   # daily attempts exhausted
    await c.close()


@pytest.mark.asyncio
async def test_ask_pickup_item_accepted(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Looter")

    # the client registers ask_pickup_item (119) but has no decompiled send
    # site and no response class; the server must accept the frame and keep
    # the session alive (fire-and-forget send).
    await c.send_request(P.ASK_PICKUP_ITEM, {0: 9999})   # a phantom drop
    await c.send_request(P.ASK_PICKUP_ITEM, {0: 1})      # an npc corpse id
    # explicit close proves the session survived the two junk pickups
    await c.close()


# -- online missions (scuffle pane, Class-7 kill missions) -------------------

def _online_key(srv, char_id, suffix=""):
    from server import economy
    return "online_mission_%s%s" % (economy.day_key(), suffix)


@pytest.mark.asyncio
async def test_online_mission_roll_in_copy_info(server):
    """The scuffle's copyscene_info.str carries the rolled OnlineMissionData
    id and state=0 (idle) before anything is accepted."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineRoll")
    from server import economy

    d = await _ask_copyscenes(c)
    assert d is not None
    assert d[4] in economy.ONLINE_MISSIONS, "str must be a real OnlineMissionData id"
    assert d[6] == 0, "fresh roll is idle"
    # the roll persists under today's progress key (int stored, str read)
    assert str(srv.db.get_progress(char_id, _online_key(srv, char_id))) == d[4]
    await c.close()


@pytest.mark.asyncio
async def test_online_mission_accept_abandon(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineAccept")
    from server import economy

    d = await _ask_copyscenes(c)
    online_id, mid = d[4], int(economy.ONLINE_MISSIONS[d[4]]["mission_id"])

    # accept via accept_mission{missionId, onlineId}; the response resolves to
    # the ret_accept_mission push carrying the ownmission blob.
    resp = await c.rpc(P.ACCEPT_MISSION, {0: str(mid), 1: online_id})
    assert sproto.as_str(resp.body[0]) == str(mid)
    assert resp.body[2] == 0
    assert resp.body[3], "v235 handler needs the ownmission at field 3"
    om = sproto.as_bytes(resp.body[3])
    parsed = sproto.decode_typed(om, {0: "s", 1: "i", 2: "i", 3: "ia"})
    assert parsed[0] == str(mid)
    assert parsed[3][1] == int(online_id), "parm[1] feeds CompleteMissionSuccess"

    # mission accepted into the table + copy state flips to 1
    assert srv.db.get_mission(char_id, mid) is not None
    d = await _ask_copyscenes(c)
    assert d[6] == 1, "active online mission state"
    assert srv.db.get_progress(char_id, _online_key(srv, char_id, "_state")) == 1

    # give up -> state back to idle and mission row dropped
    resp = await c.rpc(P.ABANDON_MISSION, {0: str(mid)})
    assert resp.body[1] == 0
    assert srv.db.get_mission(char_id, mid) is None
    d = await _ask_copyscenes(c)
    assert d[6] == 0
    await c.close()


@pytest.mark.asyncio
async def test_online_mission_refresh_costs_ingots(server):
    """refresh_online_misison(309) re-rolls for HangupMissionCost GOLD
    (= ingots), drops the accepted mission and pushes a fresh copy list."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineRefresh")
    from server import economy

    cost = economy.HANGUP_MISSION_COST
    srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 100)
    ingot_before = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)
    assert ingot_before >= cost

    d = await _ask_copyscenes(c)
    online_id, mid = d[4], int(economy.ONLINE_MISSIONS[d[4]]["mission_id"])
    await c.rpc(P.ACCEPT_MISSION, {0: str(mid), 1: online_id})
    assert srv.db.get_mission(char_id, mid) is not None

    # fire-and-forget: no response class, the panel refreshes from the
    # sync_copyscenes_info push.
    await c.send_request(P.REFRESH_ONLINE_MISISON, {})
    push = await c.next_push(P.SYNC_COPYSCENES_INFO)
    fresh = _scuffle_blob(push.body[0])
    assert fresh is not None
    assert srv.db.get_mission(char_id, mid) is None, "old mission dropped"
    assert srv.db.get_currency(char_id, economy.CURRENCY_INGOT) == \
        ingot_before - cost
    assert fresh[6] == 0                    # reroll is idle again
    assert srv.db.get_progress(char_id, _online_key(srv, char_id, "_state")) == 0
    await c.close()


@pytest.mark.asyncio
async def test_online_mission_kill_bump_then_claim(server):
    """Killing the target NPC advances the mission; when the count reaches
    RequireNum the client is pushed COMPLETE and complete_mission pays the
    real ShowRewardData reward."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineKiller")
    from server import economy

    d = await _ask_copyscenes(c)
    online_id, mid = d[4], int(economy.ONLINE_MISSIONS[d[4]]["mission_id"])
    target_npc = economy.online_mission_target(online_id)
    require = economy.online_mission_require(online_id)
    assert target_npc and require > 1

    await c.rpc(P.ACCEPT_MISSION, {0: str(mid), 1: online_id})
    # seed progress to require-1 (state 0 = in progress) so a single kill
    # finishes the mission
    srv.db.set_mission_progress(char_id, mid, require - 1, 0)

    sess = _session(srv, char_id)
    assert sess is not None
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

    srv.handlers._bump_online_mission(sess, char_id, target_npc,
                                      sess.world_player.map_id)
    # progress push + completion push reach the client
    param = await c.next_push(P.SET_MISSION_PARAM)
    assert sproto.as_str(param.body[0]) == str(mid)
    assert param.body[2] == require
    state = await c.next_push(P.SET_MISSION_STATE)
    assert sproto.as_str(state.body[0]) == str(mid)
    assert state.body[1] == 2                 # MISSION_STATE.COMPLETE
    assert srv.db.get_progress(char_id, _online_key(srv, char_id, "_state")) == 2

    # the client auto-sends complete_mission for Class-7 missions
    resp = await c.rpc(P.COMPLETE_MISSION, {0: str(mid)})
    assert resp.body[1] == 0
    assert srv.db.get_mission(char_id, mid) is None
    reward = srv.handlers._online_mission_reward(char_id)
    granted_gold = sum(cnt for i, cnt in reward if i == economy.CURRENCY_CASH)
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
        gold_before + granted_gold, "online reward paid into the balance"
    await c.close()


@pytest.mark.asyncio
async def test_online_mission_state_isolated_per_char(server):
    """Two characters see independent online-mission rolls/states."""
    srv, _gate, game_port = server
    c1, char1 = await login_and_pick(game_port, "OnlineIsolA")
    c2, char2 = await login_and_pick(game_port, "OnlineIsolB",
                                     account=fresh_account(srv))
    from server import economy

    d1 = await _ask_copyscenes(c1)
    d2 = await _ask_copyscenes(c2)
    assert d1[4] in economy.ONLINE_MISSIONS and d2[4] in economy.ONLINE_MISSIONS
    assert d2[6] == 0
    # states are independent: accepting on A leaves B idle
    mid1 = int(economy.ONLINE_MISSIONS[d1[4]]["mission_id"])
    await c1.rpc(P.ACCEPT_MISSION, {0: str(mid1), 1: d1[4]})
    assert srv.db.get_progress(char1, _online_key(srv, char1, "_state")) == 1
    assert srv.db.get_progress(char2, _online_key(srv, char2, "_state")) == 0
    await c1.close()
    await c2.close()


@pytest.mark.asyncio
async def test_online_mission_target_spawns_in_scuffle(server):
    """Entering the scuffle spawns the accepted mission's REAL NpcData target
    (41011 on map 1201, 420xx on floor-1 1202) so the kill count advances."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineSpawn")
    from server import economy

    _set_level(srv, char_id, 19)     # inside the 1-20 band (both scuffle maps)
    d = await _ask_copyscenes(c)
    online_id = d[4]
    target = economy.online_mission_target(online_id)
    tmap = economy.online_mission_map(online_id)
    mid = int(economy.ONLINE_MISSIONS[online_id]["mission_id"])
    assert tmap in ("1201", "1202")
    await c.rpc(P.ACCEPT_MISSION, {0: str(mid), 1: online_id})

    floor = 1 if tmap == "1202" else 0
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: floor})
    assert resp.body[0] == "1201"    # echoes ID through the request class
    # the copy map has no static spawns, so the only npc_create is the target
    npc = await c.next_push(P.NPC_CREATE)
    parsed = sproto.decode_typed(sproto.as_bytes(npc.body[0]),
                                 {0: "i", 1: "s"})
    assert parsed[1] == target, "target NpcData row id rides npc_create"
    kind = int(parsed[1])
    npc_obj = next(n for n in srv.world.npcs_in(tmap) if n.kind == kind)
    assert npc_obj is not None and npc_obj.max_hp == \
        int(economy.npc_kind_for_row(target)["max_hp"])
    assert srv.world.get_npc(tmap, npc_obj.npc_id) is npc_obj
    await c.close()


@pytest.mark.asyncio
async def test_online_mission_kill_advances_in_world(server):
    """Attacking the spawned target in the scuffle until it dies advances the
    accepted mission's kill count in-world (attack_local_npc -> the kill path
    -> _bump_online_mission -> set_mission_param progress push)."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "OnlineInWorld")
    from server import economy

    _set_level(srv, char_id, 19)
    d = await _ask_copyscenes(c)
    online_id = d[4]
    target = economy.online_mission_target(online_id)
    tmap = economy.online_mission_map(online_id)
    mid = int(economy.ONLINE_MISSIONS[online_id]["mission_id"])
    await c.rpc(P.ACCEPT_MISSION, {0: str(mid), 1: online_id})

    floor = 1 if tmap == "1202" else 0
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: floor})
    assert resp.body[0] == "1201"    # echoes ID through the request class
    npc = await c.next_push(P.NPC_CREATE)
    npc_id = sproto.decode_typed(sproto.as_bytes(npc.body[0]),
                                 {0: "i", 1: "s"})[0]

    # soften the target so a single attack kills it
    tgt = srv.world.get_npc(tmap, npc_id)
    tgt.hp = 1
    resp = await c.rpc(P.ATTACK_LOCAL_NPC, {0: npc_id, 1: "1"})
    assert resp.body[0] == 0
    assert tgt.hp == 0 and tgt.dead, "attack killed the target"
    param = await c.next_push(P.SET_MISSION_PARAM)
    assert sproto.as_str(param.body[0]) == str(mid)
    assert param.body[2] == 1, "one in-world kill bumps progress to 1"
    mrow = srv.db.get_mission(char_id, mid)
    assert mrow["progress"] == 1 and mrow["state"] == 0
    await c.close()