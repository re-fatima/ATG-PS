"""use_item wire-fidelity tests against the REAL v1.19 request shape.

SprotoType.use_item is {indexId(0), x(1), z(2)} — field 1/2 are the
DANCE_TOOL placement position, NOT a quantity. A use always consumes exactly
one item. The dance tool's Function column is a CityDanceData id whose NpcID
(80001/80002 Sound1/Sound2) spawns the world-visible sound box; EXCHANGE
vouchers (9301..9307) unlock the CarData mount (Function = mount id).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick


@pytest.mark.asyncio
async def test_dance_tool_use_places_sound_box(server):
    """use_item {indexId, x, z} for a DANCE_TOOL (6001) consumes exactly one
    item, treats field 1/2 as position (NOT a count), and spawns the
    Sound1 (80001) NPC in the world via npc_create."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "DanceBox")
    db = srv.db
    db.add_item(char_id, 6001, 1)
    idx = db.get_item_index(char_id, 6001)

    # x*100/z*100 as the client sends them (ObjMainPlayer.UseDanceItem).
    resp = await c.push_rpc(P.USE_ITEM, {0: idx, 1: 3000, 2: 2000},
                            P.RET_USE_ITEM)
    assert resp.body[0] == 1, "dance tool use must succeed"
    assert db.get_item_count(char_id, 6001) == 0, \
        "exactly one tool consumed (field 1 is x, not count)"

    npc = await c.next_push(P.NPC_CREATE, timeout=3)
    assert npc is not None, "placing a sound box must spawn the box NPC"
    blob = sproto.as_bytes(npc.body[0])
    npcdataid = sproto.decode_typed(blob, {1: "s"})[1]
    assert npcdataid == "80001", "tool 6001 -> CityDanceData 102 -> Sound1"

    boxes = [n for n in srv.world.npcs.get("11", {}).values()
             if n.kind == 80001]
    assert boxes, "sound box must be registered in the world"
    assert abs(boxes[0].pos["x"] - 30.0) < 0.01, \
        "box sits at x/100 (client units -> meters)"
    assert abs(boxes[0].pos["z"] - 20.0) < 0.01
    await c.close()


@pytest.mark.asyncio
async def test_car_voucher_use_persists_mount(server):
    """EXCHANGE voucher (9301 [北极星], Function 1001) consumed via use_item
    must persist the CarData mount (characters.car_id) so request_mount_info
    still returns it after the client's local GetCarUIRoot exchange."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "VoucherUser")
    db = srv.db
    db.add_item(char_id, 9301, 1)
    idx = db.get_item_index(char_id, 9301)

    resp = await c.push_rpc(P.USE_ITEM, {0: idx}, P.RET_USE_ITEM)
    assert resp.body[0] == 1, "voucher use must succeed"
    assert db.get_item_count(char_id, 9301) == 0

    row = db.get_character(char_id)
    assert row["car_id"] == 1001, "voucher Function 1001 -> North Star mount"

    # re-fetch the mount list: it must still list the exchanged car
    await c.rpc(P.REQUEST_MOUNT_INFO, {})
    mi = await c.next_push(P.RET_MOUNT_INFO, timeout=3)
    assert mi is not None, "request_mount_info must push the mount list"
    mounts = b"".join(sproto.as_bytes(x) for x in mi.body[0])
    assert b"1001" in mounts, "the exchanged mount must be in the list"
    await c.close()


@pytest.mark.asyncio
async def test_guild_sound_box_uses_gang_row(server):
    """Guild tool 6002 -> CityDanceData 104 -> Sound2 (80002)."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "GangBox")
    db = srv.db
    db.add_item(char_id, 6002, 1)
    idx = db.get_item_index(char_id, 6002)

    resp = await c.push_rpc(P.USE_ITEM, {0: idx, 1: 500, 2: 600},
                            P.RET_USE_ITEM)
    assert resp.body[0] == 1
    boxes = [n for n in srv.world.npcs.get("11", {}).values()
             if n.kind == 80002]
    assert boxes, "guild tool must spawn Sound2"
    assert abs(boxes[0].pos["x"] - 5.0) < 0.01
    await c.close()