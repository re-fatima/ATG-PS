"""Enemy-revenge warp (gather_other_player, tag 321).

EnemyRevengeRootLogic.OnClickWarpBtn consumes GameDefine.EnemyWarpToolItem
(5025) and sends gather_other_player {characterid}; SprotoType.
gather_other_player has NO response class, so the server performs the warp
and pushes a fresh enter_map + main_player_create instead of replying.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick


async def _make_player(game_port, name, map_id="11", pos=(0, 0, 0, 0),
                       account=None):
    """Full login -> create -> pick -> enter @ map, like login_and_pick but
    with an explicit destination map + pre-seeded DB position."""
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
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  {0: "i", 1: "o", 2: "o", 3: "o",
                                   4: "i", 5: "i"})[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    return c, char_id


@pytest.mark.asyncio
async def test_gather_other_player_warps_to_online_target(server):
    srv, gate_port, game_port = server
    # caller joins the main city
    caller, caller_id = await login_and_pick(game_port, "RevengeOne")

    # target: fresh account, seeded position on the DSJ_zhuCheng big-world
    # map (MapInfoData type 1), then enters it so it is ONLINE in the world
    x, y, z, o = 11220, 10, 8440, 45
    t_acc = fresh_account(srv)
    target, target_id = await _make_player(game_port, "VictimOne",
                                           account=t_acc)
    srv.db.save_position(target_id, "102", x, y, z, o)
    await target.rpc(P.ENTER_MAP, {0: "102", 1: 0, 2: 1})
    await target.drain(0.4)

    # caller needs an enemy-warp tool in the bag
    srv.db.add_item(caller_id, economy.ENEMY_WARP_TOOL_ITEM, 1)
    assert srv.db.get_item_count(caller_id,
                                 economy.ENEMY_WARP_TOOL_ITEM) == 1

    # drop any stale queued pushes (the pick/enter rpcs queue their own)
    caller.pushes.clear()

    # fire-and-forget: no session reply, but enter_map + spawn follow
    await caller.send_request(P.GATHER_OTHER_PLAYER, {0: target_id})
    em = await caller.next_push(P.ENTER_MAP, timeout=3)
    assert em is not None, "warp must push enter_map to the caller"
    assert sproto.as_str(em.body[0]) == "102"
    mpc = await caller.next_push(P.MAIN_PLAYER_CREATE, timeout=3)
    assert mpc is not None, "warp must push main_player_create"

    # tool consumed + caller relocated to the target's exact position
    assert srv.db.get_item_count(caller_id,
                                 economy.ENEMY_WARP_TOOL_ITEM) == 0
    row = srv.db.get_character(caller_id)
    assert row["map_id"] == "102"
    assert row["pos_x"] == x and row["pos_z"] == z and row["pos_o"] == o

    # the pending world player is reparented: the client's map_ready
    # re-joins the caller at the warp destination without errors
    await caller.send_request(P.MAP_READY, {})
    push = await caller.next_push(P.AOI_ADD, timeout=3)
    assert push is not None, "map_ready after warp must ack the world"
    await caller.close()
    await target.close()


@pytest.mark.asyncio
async def test_gather_other_player_requires_tool(server):
    srv, gate_port, game_port = server
    caller, caller_id = await login_and_pick(game_port, "RevengeTwo")

    t_acc = fresh_account(srv)
    target, target_id = await _make_player(game_port, "VictimTwo",
                                           account=t_acc)
    srv.db.save_position(target_id, "102", 1, 2, 3, 4)
    await target.rpc(P.ENTER_MAP, {0: "102", 1: 0, 2: 1})
    await target.drain(0.4)

    # no warp tool -> warp must be silently denied (fire-and-forget), no
    # teleport and no tool consumption
    caller.pushes.clear()
    await caller.send_request(P.GATHER_OTHER_PLAYER, {0: target_id})
    em = await caller.next_push(P.ENTER_MAP, timeout=1.5)
    assert em is None, "warp without a tool must not teleport"
    row = srv.db.get_character(caller_id)
    assert row["map_id"] == "11"
    assert srv.db.get_item_count(caller_id,
                                 economy.ENEMY_WARP_TOOL_ITEM) == 0
    await caller.close()
    await target.close()


@pytest.mark.asyncio
async def test_gather_other_player_non_big_world_denied(server):
    """The client's OnClickWarpBtn only enables warping when the enemy is on
    a MAPTYPE.BIG_WORLD map (EnemyRevengeRootLogic gates on MapType ==
    BIG_WORLD). A target still in the main city (type 10 tutorial) must be
    refused server-side too: no teleport, tool kept."""
    srv, gate_port, game_port = server
    caller, caller_id = await login_and_pick(game_port, "RevengeCity")

    t_acc = fresh_account(srv)
    target, target_id = await _make_player(game_port, "VictimCity",
                                           account=t_acc)
    # target stays on the main city (map "11", the recreate-town type 10)
    await target.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await target.drain(0.4)
    srv.db.add_item(caller_id, economy.ENEMY_WARP_TOOL_ITEM, 1)

    caller.pushes.clear()
    await caller.send_request(P.GATHER_OTHER_PLAYER, {0: target_id})
    em = await caller.next_push(P.ENTER_MAP, timeout=1.5)
    assert em is None, "warp to a non-big-world target must not teleport"
    assert srv.db.get_item_count(caller_id,
                                 economy.ENEMY_WARP_TOOL_ITEM) == 1
    assert srv.db.get_character(caller_id)["map_id"] == "11"
    await caller.close()
    await target.close()


@pytest.mark.asyncio
async def test_update_player_map_info_state(server):
    """update_player_map_info (324, with a callback) returns {state, mapid,
    pos}; state must be 1 only when the target is on a BIG_WORLD map — the
    client's Trace/Warp buttons unlock on state == 1 and show #{103318}
    otherwise."""
    srv, gate_port, game_port = server
    caller, caller_id = await login_and_pick(game_port, "RevengeState")
    acc_b = fresh_account(srv)
    target, target_id = await _make_player(game_port, "VictimState",
                                           account=acc_b)

    # main city -> state 0 (not a big-world map)
    resp = await caller.rpc(P.UPDATE_PLAYER_MAP_INFO, {0: target_id})
    assert int(resp.body[0]) == 0
    assert sproto.as_str(resp.body[1]) == "11"

    # move the target to a big-world map (DSJ_zhuCheng type 1) -> state 1
    srv.db.save_position(target_id, "101", 500, 0, 800, 0)
    await target.rpc(P.ENTER_MAP, {0: "101", 1: 0, 2: 1})
    await target.drain(0.4)
    resp = await caller.rpc(P.UPDATE_PLAYER_MAP_INFO, {0: target_id})
    assert int(resp.body[0]) == 1
    assert sproto.as_str(resp.body[1]) == "101"
    # the response carries a position object {x,y,z,o}
    pos = sproto.decode_typed(sproto.as_bytes(resp.body[2]),
                              {0: "i", 1: "i", 2: "i", 3: "i"})
    assert pos[0] == 500 and pos[2] == 800
    await caller.close()
    await target.close()


@pytest.mark.asyncio
async def test_gather_other_player_unknown_target(server):
    srv, gate_port, game_port = server
    caller, caller_id = await login_and_pick(game_port, "RevengeThree")
    srv.db.add_item(caller_id, economy.ENEMY_WARP_TOOL_ITEM, 1)

    caller.pushes.clear()
    await caller.send_request(P.GATHER_OTHER_PLAYER, {0: 999999})
    em = await caller.next_push(P.ENTER_MAP, timeout=1.5)
    assert em is None, "warp to an unknown target must not teleport"
    assert srv.db.get_item_count(caller_id,
                                 economy.ENEMY_WARP_TOOL_ITEM) == 1
    await caller.close()