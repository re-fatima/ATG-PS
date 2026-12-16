"""Server-side mount visuals: riding a car must be painted onto the player's
character visual (MountId/mount_state/mount_color) for BOTH the rider's own
session and every map observer.

Client consumers (verified in analysis/):
- ObjMainPlayer.InitData / aoi_update_attribute_handler read
  visual.mount_state == 1, visual.MountId, visual.mount_color and call
  MountCar — the local client draws the ridden car from the SERVER visual.
- ObjOtherPlayer.ResetOtherPlayer reads the same from the aoi_add blob, and
  the aoi_update_attribute_handler calls DisMountCar / MountCar on
  visual.mount_state for nearby players, so they see the car.
- characterVisual wire tags (client decode switch): 12=MountId, 13=mount_state,
  14=mount_color (the property set_field tags are offset by one — this is the
  known client tag drift).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import economy
from server import protocol as P
from server import sproto
from server import world as W

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick

VISUAL_SPEC = {0: "s", 1: "s", 2: "s", 3: "s", 4: "s", 5: "s",
               10: "i", 12: "s", 13: "i", 14: "s", 15: "s"}


def _ride_of(push):
    """(MountId, mount_state, mount_color) from an aoi_update_attribute push
    body {character(0).visual(4)}."""
    character = sproto.decode_typed(push.body[0],
                                    {0: "i", 1: "o", 2: "o", 4: "o", 5: "o"})
    visual = sproto.decode_typed(character.get(4, b""), VISUAL_SPEC)
    return (visual.get(12, ""), visual.get(13, 0), visual.get(14, ""))


@pytest.mark.asyncio
async def test_use_mount_pushes_ride_visual(server):
    """use_mount must echo an aoi_update_attribute (self) whose visual carries
    MountId/state=1/color — the local client mounts the car from it."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "MountVisual")
    srv.db.set_using_car(char_id, 1001)          # own + ride car 1001
    c.pushes.clear()

    resp = await c.rpc(P.USE_MOUNT, {0: 1001})
    assert resp.body[0] == 0
    push = await c.next_push(P.AOI_UPDATE_ATTRIBUTE)
    assert push is not None, "use_mount must push an attribute update"
    mount_id, state, color = _ride_of(push)
    assert mount_id == "1001"
    assert state == 1
    assert color == "1"                          # default color

    # observers spawning near the rider see the car in the aoi_add blob too
    wp = srv.world.get_player_anywhere(char_id)
    assert wp is not None
    aoi = sproto.decode_typed(W.encode_aoi_add(wp), {0: "o"})
    char_aoi = sproto.decode_typed(aoi.get(0, b""), {1: "o"})
    v = sproto.decode_typed(char_aoi.get(1, b""), VISUAL_SPEC)
    assert v.get(12) == "1001" and v.get(13) == 1
    await c.close()


@pytest.mark.asyncio
async def test_unuse_mount_clears_ride_visual(server):
    """unuse_mount must push a foot-visual (no MountId) so riders get off."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "MountDismount")
    srv.db.set_using_car(char_id, 1001)
    await c.rpc(P.USE_MOUNT, {0: 1001})
    c.pushes.clear()

    resp = await c.rpc(P.UNUSE_MOUNT, {0: 1001})
    assert resp.body[0] == 0
    push = await c.next_push(P.AOI_UPDATE_ATTRIBUTE)
    assert push is not None
    mount_id, state, _color = _ride_of(push)
    assert state == 0 and mount_id == ""
    await c.close()


@pytest.mark.asyncio
async def test_observer_sees_rider_mount_broadcast(server):
    """A second client on the same map must receive the rider's mount visual
    through the aoi_update_attribute broadcast."""
    srv, _gate, game_port = server
    rider, rider_id = await login_and_pick(game_port, "RideBroadcast")
    srv.db.set_using_car(rider_id, 1001)

    # observer logs in on a FRESH account so the two can never share state
    obs_acc = fresh_account(srv)
    observer, _obs_id = await login_and_pick(game_port, "ObserveRide",
                                             account=obs_acc)
    observer.pushes.clear()

    await rider.rpc(P.USE_MOUNT, {0: 1001})
    push = await observer.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2)
    assert push is not None, "observer must get the ride visual broadcast"
    mount_id, state, _color = _ride_of(push)
    assert mount_id == "1001" and state == 1
    await rider.close()
    await observer.close()