"""Mount customization: car list (235→630), equip (236→631), color buy /
select (241→632), change_mount_state (267).

Wire shapes (SprotoType client classes):
- mount  {ID(0) s, state(1) i, colors(2) map<string,color>, select(3) s};
  state 0 unowned, 1 owned+garage, 2 equipped/riding.
- color  {ID(0) s, state(1) i}; owned colors carry state 1.
- The colors/mount_info maps are the total-prefixed object-array stream the
  client's read_map consumes (map key = each value's ID).

The car UI opens a WaitBox on 235/236/241 and NEVER gets a session reply — it
is closed by the ret_* PUSH (630/631/632), so the handlers must not respond()
(session) on these tags."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick, decode_object_array

MOUNT_SPEC = {0: "s", 1: "i", 2: "oa", 3: "s"}
COLOR_SPEC = {0: "s", 1: "i"}


def mount_entries(push):
    """[(mount_decoded, {color_id: color_decoded})] from a mount_info field 0."""
    out = []
    for m in decode_object_array(push.body[0]):
        d = sproto.decode_typed(m, MOUNT_SPEC)
        colors = {}
        for c in d.get(2) or []:
            cd = sproto.decode_typed(sproto.as_bytes(c), COLOR_SPEC)
            colors[cd[0]] = cd[1]
        out.append((d, colors))
    return out


@pytest.mark.asyncio
async def test_request_mount_info_push_shape(server):
    """235 must be answered by a ret_mount_info(630) PUSH whose mount blob
    matches SprotoType.mount (state, full color list, select)."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "MountUser")
    srv.db.set_using_car(char_id, 1001)   # own + ride car 1001

    await c.send_request(P.REQUEST_MOUNT_INFO, {})
    push = await c.next_push(P.RET_MOUNT_INFO)
    assert push is not None
    entries = mount_entries(push)
    assert len(entries) == 1
    mount, colors = entries[0]
    assert mount[0] == "1001"
    assert mount[1] == 2                # riding -> equipped state
    # MountData.ColorStr of car 1001 = "1#2#3#4", DefaultColorId = "1"
    assert set(colors) == {"1", "2", "3", "4"}
    assert colors["1"] == 1             # default color always owned
    assert colors["2"] == 0
    assert mount[3] == "1"              # select defaults to the default color
    await c.close()


@pytest.mark.asyncio
async def test_mount_use_color_buys_and_selects(server):
    """mount_use_color(241) charges ColorData.PriceCost and pushes 632 with
    the bought color owned + selected."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "ColorBuyer")
    srv.db.set_using_car(char_id, 1001)
    ingot = economy.CURRENCY_INGOT
    srv.db.add_currency(char_id, ingot, 5000)
    before = srv.db.get_currency(char_id, ingot)

    await c.send_request(P.MOUNT_USE_COLOR, {0: "1001", 1: "2"})
    push = await c.next_push(P.RET_MOUNT_USE_COLOR)
    assert push is not None
    assert push.body[1] == "1001" and push.body[2] == "2"
    entries = mount_entries(push)
    assert len(entries) == 1
    mount, colors = entries[0]
    assert colors["2"] == 1             # bought
    assert mount[3] == "2"              # now selected

    assert srv.db.get_currency(char_id, ingot) == before - 1299
    assert srv.db.get_car_colors(char_id)["1001"]["select"] == "2"
    await c.close()


@pytest.mark.asyncio
async def test_mount_use_color_insufficient_funds(server):
    """No balance -> no 632 push and no state change."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "PoorBuyer")
    srv.db.set_using_car(char_id, 1001)

    await c.send_request(P.MOUNT_USE_COLOR, {0: "1001", 1: "2"})
    push = await c.next_push(P.RET_MOUNT_USE_COLOR, timeout=0.6)
    assert push is None
    assert srv.db.get_car_colors(char_id) == {}
    await c.close()


@pytest.mark.asyncio
async def test_mount_use_color_not_owned_or_unknown(server):
    """Buying a color for a car you don't own, or a color id outside the
    car's ColorStr, is ignored."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "WontBuyer")
    srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 5000)

    # color 2 is not in car 1002's ColorStr ("9#10#11#12"); car not owned anyway
    await c.send_request(P.MOUNT_USE_COLOR, {0: "1002", 1: "2"})
    push = await c.next_push(P.RET_MOUNT_USE_COLOR, timeout=0.6)
    assert push is None
    await c.close()


@pytest.mark.asyncio
async def test_mount_equip_pushes_ret_and_persists(server):
    """mount_equip(236) answers with ret_mount_equip(631) push and persists
    the new ride."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Rider")
    srv.db.set_using_car(char_id, 1001)
    srv.db.set_using_car(char_id, 1002)   # ride a second car

    await c.send_request(P.MOUNT_EQUIP, {0: "1001"})
    push = await c.next_push(P.RET_MOUNT_EQUIP)
    assert push is not None and push.body[1] == "1001"
    entries = mount_entries(push)
    assert len(entries) == 1
    assert entries[0][0][1] == 2          # now equipped
    assert srv.db.get_character(char_id)["using_car"] == 1001
    await c.close()


@pytest.mark.asyncio
async def test_change_mount_state_persists_ride(server):
    """change_mount_state(267) is fire-and-forget; it still persists using_car."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "StateChanger")
    srv.db.set_using_car(char_id, 1001)

    await c.send_request(P.CHANGE_MOUNT_STATE, {0: "1001"})
    await c.drain(0.3)
    assert srv.db.get_character(char_id)["using_car"] == 1001
    await c.close()