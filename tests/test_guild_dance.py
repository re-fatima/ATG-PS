"""Guild dance scheduling (CityDanceData 103): slot selection persistence.

Flow (decompiled client):
  * GuildActivityRootLogic.OnClickChangeTimeBtn (chief only, dance not running)
    opens ChangeTimeRootLogic with the 8 StartTime slots; OnClickConfirmBtn
    sends update_guild_dance_time {index} (1-based).
  * The guild-dance line is fed by ret_request_guild_boss (599) field 3
    (dance_state_info): parm = selected slot (1-based), state 1 while the
    chosen daily window runs, and the free daily dance (101) stays available
    via sync_dance_state_info (686).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick  # noqa
from tests.test_guild_economy import _new_guild  # noqa

DANCE_SPEC = {0: "i", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i", 6: "i",
              7: "i", 8: "i"}


def _dance_typed(blob):
    return sproto.decode_typed(sproto.as_bytes(blob), DANCE_SPEC)


def _find_blob(blobs, did):
    for raw in blobs:
        d = _dance_typed(raw)
        if d[1] == str(did):
            return d
    return None


@pytest.mark.asyncio
async def test_guild_dance_slot_selection_and_persistence(server):
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Dance")
    try:
        # 195/599: no slot selected yet -> dance_state_info ID 103, parm 0
        frame = await leader.rpc(P.REQUEST_GUILD_BOSS, {})
        dance = _dance_typed(frame.body[3])
        assert dance[1] == "103"
        assert dance[5] == 0                  # parm 0 = nothing chosen
        assert dance[4] in (0, 1)

        # chief picks slot 2 -> persisted + 599 re-push reflects parm 2
        resp = await leader.rpc(P.UPDATE_GUILD_DANCE_TIME, {0: 2})
        assert resp is not None
        assert srv.db.get_guild_dance_state(guild_id)["dance_index"] == 2
        frame = await leader.next_push(P.RET_REQUEST_GUILD_BOSS)
        assert frame is not None
        dance = _dance_typed(frame.body[3])
        assert dance[1] == "103"
        assert dance[5] == 2
        # the selected window is daily-start based; start/end are present
        assert dance[2] > 0 and dance[3] > 0

        # sync_dance_state_info (686) lists the guild slot too
        frame = await leader.rpc(P.REQUEST_DANCE_STATE_INFO, {})
        dance = _find_blob(frame.body[2], "103")
        assert dance is not None
        assert dance[5] == 2
        # a non-guild player sees the guild slot as unset
        solo, solo_id = await login_and_pick(game_port, "DanceSolo",
                                             account=fresh_account(srv))
        frame = await solo.rpc(P.REQUEST_DANCE_STATE_INFO, {})
        dance = _find_blob(frame.body[2], "103")
        assert dance is not None and dance[5] == 0
        await solo.close()

        # 315 is chief-only: a member's change is ignored
        resp = await member.rpc(P.UPDATE_GUILD_DANCE_TIME, {0: 3})
        assert srv.db.get_guild_dance_state(guild_id)["dance_index"] == 2
    finally:
        await leader.close()
        await member.close()


@pytest.mark.asyncio
async def test_guild_dance_slot_out_of_range_and_no_guild(server):
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Dance2")
    try:
        # slot index outside the 8 StartTime windows is rejected
        resp = await leader.rpc(P.UPDATE_GUILD_DANCE_TIME, {0: 99})
        assert srv.db.get_guild_dance_state(guild_id)["dance_index"] == 0
        # player with no guild: 599 dance_state_info is unset (parm 0)
        solo, solo_id = await login_and_pick(game_port, "DanceNog",
                                             account=fresh_account(srv))
        frame = await solo.rpc(P.REQUEST_GUILD_BOSS, {})
        dance = _dance_typed(frame.body[3])
        assert dance[1] == "103" and dance[5] == 0
        await solo.close()
    finally:
        await leader.close()
        await member.close()