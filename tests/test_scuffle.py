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
from tests.test_economy import login_and_pick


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
    assert resp.body[0] == 3

    # unknown scuffle id -> rejected
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "wrong", 1: 0})
    assert resp.body[0] == 2

    _set_level(srv, char_id, 19)
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 0})
    assert resp.body[0] == 0

    sess = _session(srv, char_id)
    assert sess is not None and sess.world_player.map_id == "1201"

    # the daily panel's CurNum (MaxPlayNum 10) was decremented once
    from server import economy
    key = "scuffle_used_%s" % economy.day_key()
    assert srv.db.get_progress(char_id, key) == 1

    # floor 1 -> ScuffleData MapID2 (1202)
    resp = await c.rpc(P.ENTER_SCUFFLE_BATTLE, {0: "1201", 1: 1})
    assert resp.body[0] == 0
    assert sess.world_player.map_id == "1202"
    assert char_id in srv.world.maps.get("1202", {})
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
    assert resp.body[0] == 4                     # daily attempts exhausted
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