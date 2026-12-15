"""Reconnect regressions: session registry + current character after reload.

The real client drops the gate connection after character_pick and opens a
fresh game connection that re-logs in and sends map_ready. Before the fix the
gate's on_disconnect left the dead session in server.sessions, h_map_ready's
from_db path never re-registered the new session nor set picked_character,
and character_create never set the account's current character.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)

OVERVIEW_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 4: "i", 5: "i"}
CHAR_SPEC = {0: "i", 1: "o"}


async def _register(c):
    resp = await c.rpc(P.VISITOR, {})
    account = (sproto.as_str(resp.body[0]), sproto.as_str(resp.body[1]))
    return account


async def _login(c, account):
    aid, key = account
    resp = await c.rpc(P.VERFIY, {0: aid, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: aid, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})


async def _create(c, name):
    general = sproto.encode_object({0: name, 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    assert resp.body[1] == 0
    return sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                               OVERVIEW_SPEC)[0]


@pytest.mark.asyncio
async def test_reconnect_after_pick_binds_new_session_and_character(server):
    srv, gate_port, game_port = server
    gate = await _connect(gate_port)
    account = await _register(gate)
    await _login(gate, account)
    char_id = await _create(gate, "RePick")
    await gate.rpc(P.CHARACTER_PICK, {0: char_id})
    await gate.close()
    await asyncio.sleep(0.05)
    assert srv.sessions.get(char_id) is None, \
        "closed gate session must be unregistered"

    game = await _connect(game_port)
    try:
        await _login(game, account)
        await game.send_request(P.MAP_READY, {})
        mpc = await game.next_push(P.MAIN_PLAYER_CREATE, timeout=3.0)
        assert mpc is not None, "reconnect map_ready must spawn the character"
        char = sproto.decode_typed(sproto.as_bytes(mpc.body[0]), CHAR_SPEC)
        assert char[0] == char_id
        assert srv.sessions.get(char_id) is not None
        assert srv.sessions[char_id] is not game  # registry holds a Session
        assert (srv.sessions[char_id].writer.get_extra_info("peername")
                == game.writer.get_extra_info("sockname"))
        sess = srv.sessions[char_id]
        assert sess.picked_character is not None
        assert sess.picked_character["id"] == char_id
    finally:
        await game.close()


@pytest.mark.asyncio
async def test_reconnect_uses_second_character_of_multi_char_account(server):
    srv, gate_port, game_port = server
    gate = await _connect(gate_port)
    account = await _register(gate)
    await _login(gate, account)
    first = await _create(gate, "FirstOne")
    second = await _create(gate, "SecondOne")
    assert first != second
    await gate.rpc(P.CHARACTER_PICK, {0: second})
    await gate.close()
    await asyncio.sleep(0.05)

    game = await _connect(game_port)
    try:
        await _login(game, account)
        await game.send_request(P.MAP_READY, {})
        mpc = await game.next_push(P.MAIN_PLAYER_CREATE, timeout=3.0)
        assert mpc is not None
        char = sproto.decode_typed(sproto.as_bytes(mpc.body[0]), CHAR_SPEC)
        assert char[0] == second, "reconnect must resume the picked character"
        assert srv.sessions[second].picked_character["id"] == second
    finally:
        await game.close()


@pytest.mark.asyncio
async def test_reconnect_after_create_without_pick_enters_new_character(server):
    srv, gate_port, game_port = server
    gate = await _connect(gate_port)
    account = await _register(gate)
    await _login(gate, account)
    char_id = await _create(gate, "JustMade")
    await gate.close()
    await asyncio.sleep(0.05)

    game = await _connect(game_port)
    try:
        await _login(game, account)
        await game.send_request(P.MAP_READY, {})
        mpc = await game.next_push(P.MAIN_PLAYER_CREATE, timeout=3.0)
        assert mpc is not None
        char = sproto.decode_typed(sproto.as_bytes(mpc.body[0]), CHAR_SPEC)
        assert char[0] == char_id
    finally:
        await game.close()


@pytest.mark.asyncio
async def test_old_gate_close_does_not_unregister_new_session(server):
    srv, gate_port, game_port = server
    gate = await _connect(gate_port)
    account = await _register(gate)
    await _login(gate, account)
    char_id = await _create(gate, "TwoSocks")
    await gate.rpc(P.CHARACTER_PICK, {0: char_id})

    game = await _connect(game_port)
    try:
        await _login(game, account)
        await game.send_request(P.MAP_READY, {})
        await game.next_push(P.MAIN_PLAYER_CREATE, timeout=3.0)
        new_sess = srv.sessions[char_id]
        # the gate socket closes after the handoff; it must not remove the
        # live game session from the registry
        await gate.close()
        await asyncio.sleep(0.1)
        assert srv.sessions.get(char_id) is new_sess
    finally:
        await game.close()


@pytest.mark.asyncio
async def test_reconnect_after_accepting_mission_resyncs_missions(server):
    srv, gate_port, game_port = server
    gate = await _connect(gate_port)
    account = await _register(gate)
    await _login(gate, account)
    char_id = await _create(gate, "MissionGuy")
    assert srv.db.accept_mission(char_id, 1001)
    await gate.rpc(P.CHARACTER_PICK, {0: char_id})
    await gate.close()
    await asyncio.sleep(0.05)

    game = await _connect(game_port)
    try:
        await _login(game, account)
        await game.send_request(P.MAP_READY, {})
        await game.next_push(P.MAIN_PLAYER_CREATE, timeout=3.0)
        # drain until the mission resync arrives
        from tests.test_economy import decode_object_array
        ids = None
        deadline = asyncio.get_event_loop().time() + 3.0
        while asyncio.get_event_loop().time() < deadline:
            push = await game.next_push(P.SYNC_MISSION, timeout=0.5)
            if push is None:
                continue
            blobs = decode_object_array(push.body[0])
            got = {sproto.decode_typed(sproto.as_bytes(b),
                                       {0: "s"})[0] for b in blobs}
            if got:
                ids = got
                break
        assert ids is not None, "reconnect must push sync_mission"
        assert str(1001) in ids, ids
    finally:
        await game.close()
