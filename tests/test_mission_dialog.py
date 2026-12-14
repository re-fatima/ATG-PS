"""Dialog-driven mission completion (update_misison_parm 178 /
update_misison_complete 182).

DialogMissionUIRoot / DialogUILogic (multi-delivery OK) and
SurveyItemManager.FinishSurveyItem send update_misison_parm
{missionId, paramType:1, paramValue:1} to advance one sub-step;
DialogMissionUIRoot.OnClickOkBtn / StoryDialogRootLogic send
update_misison_complete {missionId} when the mission's objectives are done.
Neither has a response class (fire-and-forget) — the server pushes the
mission state / backpack / reward-tip updates.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick


def _mission_row(db, char_id, mission_id):
    return db.get_mission(char_id, mission_id)


@pytest.mark.asyncio
async def test_update_misison_parm_advances_substeps(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogBob")
    try:
        # mission 1001 "Stock Up" needs 2 buys; the client bumps one sub-step
        # per dialog OK, mirroring MULTI_DELIVERY advancement
        assert srv.db.accept_mission(char_id, 1001)
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        c.pushes.clear()

        await c.send_request(P.UPDATE_MISISON_PARM,
                             {0: "1001", 1: 1, 2: 1})
        syn = await c.next_push(P.SYNC_MISSION, timeout=3)
        assert syn is not None, "param advance must sync mission state"
        row = _mission_row(srv.db, char_id, 1001)
        assert row["progress"] == 1 and row["state"] == 0

        await c.send_request(P.UPDATE_MISISON_PARM,
                             {0: "1001", 1: 1, 2: 1})
        await c.next_push(P.SYNC_MISSION, timeout=3)
        row = _mission_row(srv.db, char_id, 1001)
        assert row["progress"] == 2 and row["state"] == 1, \
            "reaching the target must flip the mission to COMPLETE"
        # advancing must NOT pay out by itself — complete does
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == before
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_update_misison_complete_pays_and_chains_next(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogAlice")
    try:
        assert srv.db.accept_mission(char_id, 1001)
        srv.db.set_mission_progress(char_id, 1001, 2, 1)
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        c.pushes.clear()

        await c.send_request(P.UPDATE_MISISON_COMPLETE, {0: "1001"})
        tip = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=3)
        assert tip is not None, "reward tips must be pushed"
        assert _mission_row(srv.db, char_id, 1001) is None, \
            "completed mission must be removed"
        nxt = _mission_row(srv.db, char_id, 1002)
        assert nxt is not None, "the chain must auto-accept the next mission"
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
            before + 1000
        assert srv.db.get_item_count(char_id, 9002) >= 2   # real potion reward
        assert await c.next_push(P.SYNC_MISSION, timeout=3) is not None
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_update_misison_complete_ignored_when_not_met(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogCarl")
    try:
        assert srv.db.accept_mission(char_id, 1002)
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        c.pushes.clear()

        # objectives not met -> fire-and-forget denial: no payout, no finish
        await c.send_request(P.UPDATE_MISISON_COMPLETE, {0: "1002"})
        await c.drain(0.2)
        assert _mission_row(srv.db, char_id, 1002) is not None
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == before
        tip = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=0.8)
        assert tip is None, "incomplete mission must not pay out"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_update_misison_parm_unknown_mission_noop(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogDana")
    try:
        c.pushes.clear()
        await c.send_request(P.UPDATE_MISISON_PARM,
                             {0: "999999", 1: 1, 2: 1})
        await c.send_request(P.UPDATE_MISISON_COMPLETE, {0: "999999"})
        await c.drain(0.1)
        assert srv.db.list_missions(char_id) == []
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_legacy_complete_still_works(server):
    """tag 113 complete_mission (int mission id) remains functional."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogEve")
    try:
        assert srv.db.accept_mission(char_id, 1001)
        srv.db.set_mission_progress(char_id, 1001, 2, 1)
        c.pushes.clear()

        resp = await c.rpc(P.COMPLETE_MISSION, {0: "1001"})
        assert resp.body[0] == "1001"     # ret_complete_mission {missionId, ret}
        assert resp.body[1] == 0
        assert _mission_row(srv.db, char_id, 1001) is None
        # reward chain: gold +1000 and next mission accepted
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) \
            == 5000 + 1000
        assert _mission_row(srv.db, char_id, 1002) is not None
    finally:
        await c.close()