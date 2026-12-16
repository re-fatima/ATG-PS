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

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import decode_object_array, login_and_pick


def _mission_row(db, char_id, mission_id):
    return db.get_mission(char_id, mission_id)


@pytest.mark.asyncio
async def test_pick_backfills_main_quest_for_empty_low_level_save(server):
    """A legacy save with an EMPTY mission table gets the main-story chain
    start re-granted at character_pick, so the quest HUD shows something
    (the client only renders the panel from accepted Class-1 missions)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogFaye")
    try:
        # wipe the seeded chain to emulate a pre-fix save
        srv.db.finish_mission(char_id, 1001)
        assert _mission_row(srv.db, char_id, 1001) is None
        c.pushes.clear()

        # re-picking the character must backfill 1001 (level 1, empty table)
        await c.send_request(P.CHARACTER_PICK, {0: char_id})
        await c.drain(0.3)
        assert _mission_row(srv.db, char_id, 1001) is not None, \
            "low-level empty save must regain the main quest on pick"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_pick_keeps_high_level_empty_save_chainless(server):
    """High-level saves that have long finished the starter chain must NOT be
    regressed to mission 1001 by the pick-time backfill (level gate)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogGwen")
    try:
        srv.db.add_exp(char_id, 10 ** 18)   # farm straight to the level cap
        srv.db.finish_mission(char_id, 1001)
        assert _mission_row(srv.db, char_id, 1001) is None
        assert srv.db.get_character(char_id)["level"] > 5
        c.pushes.clear()

        await c.send_request(P.CHARACTER_PICK, {0: char_id})
        await c.drain(0.3)
        assert _mission_row(srv.db, char_id, 1001) is None, \
            "level-gated backfill must leave progressed saves chainless"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_update_misison_parm_advances_substeps(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogBob")
    try:
        # mission 1001 "Stock Up" needs 2 buys; the client bumps one sub-step
        # per dialog OK, mirroring MULTI_DELIVERY advancement. Fresh
        # characters are seeded with 1001 already ACCEPTED so the HUD has a
        # main quest from the first spawn.
        assert _mission_row(srv.db, char_id, 1001) is not None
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
        assert _mission_row(srv.db, char_id, 1001) is not None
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
        # unknown missions stay a no-op; only the seeded 1001 remains
        rows = srv.db.list_missions(char_id)
        assert [r["mission_id"] for r in rows] == [1001]
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_legacy_complete_still_works(server):
    """tag 113 complete_mission (int mission id) remains functional."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogEve")
    try:
        assert _mission_row(srv.db, char_id, 1001) is not None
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


@pytest.mark.asyncio
async def test_accept_real_missiondata_row(server):
    """Any real MissionData row (not just the curated 13) can now be
    accepted: e.g. side mission 50001 (MapSideMission1, kill 4 of Npc 604).
    Previously the server returned ret=2 ("mission not found") and the chain
    stalled."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogFran")
    try:
        c.pushes.clear()
        resp = await c.rpc(P.ACCEPT_MISSION, {0: "50001"})
        assert resp.body[0] == "50001"
        assert resp.body[2] == 0, "real MissionData row must accept (ret 0)"
        row = _mission_row(srv.db, char_id, 50001)
        assert row is not None and row["progress"] == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_kill_mission_progress_and_complete(server):
    """Kill-type missions advance on the target monster: local_npc_die of
    NpcData 604 bumps side mission 50001 (RequireNum 4) via
    set_mission_param(524); at the target it pushes set_mission_state(523)
    COMPLETE, and complete_mission pays the REAL ShowRewardData 40062
    (gold +300) then chains to the next row."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogGrace")
    try:
        assert srv.db.accept_mission(char_id, 50001)

        # place the mission's target monster (NpcData 604) on the map
        x, z = 400, 400
        economy.npc_kind_for_row("604")   # register the row as a spawn kind
        srv.world.spawn_npc(604, "11", {"x": x, "y": 0, "z": z, "o": 0})

        # The server also advances the REAL daily board on kills (band-1
        # "Defeat the Enemy" rows target NpcData 604), so each kill pushes
        # set_mission_param for the side mission AND several daily rows.
        # Pacing a read per kill would stall on a daily param, so poll the
        # DB (authoritative) for the side mission to reach its target.
        c.pushes.clear()
        for _ in range(4):
            await c.send_request(P.LOCAL_NPC_DIE,
                                 {0: "604", 1: x, 2: z, 3: 0})
        row = None
        for _ in range(40):
            await asyncio.sleep(0.1)
            row = _mission_row(srv.db, char_id, 50001)
            if row and row["progress"] == 4:
                break
        assert row is not None and row["progress"] == 4 and row["state"] == 1
        state = await c.next_push(P.SET_MISSION_STATE, timeout=2)
        assert state is not None and state.body[1] == 2
        # kills also paid NPC gold; measure the balance right before the claim
        mid0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        # claim -> real payout (gold) and removal
        resp = await c.rpc(P.COMPLETE_MISSION, {0: "50001"})
        assert resp.body[1] == 0
        assert _mission_row(srv.db, char_id, 50001) is None
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) \
            == mid0 + 300
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_kill_mission_ignores_other_npcs(server):
    """A kill of a DIFFERENT monster must not advance any kill mission."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DialogHeidi")
    try:
        assert srv.db.accept_mission(char_id, 50001)
        x, z = 400, 400
        economy.npc_kind_for_row("21131")  # register the harmless citizen
        srv.world.spawn_npc(21131, "11",
                            {"x": x, "y": 0, "z": z, "o": 0})
        c.pushes.clear()
        await c.send_request(P.LOCAL_NPC_DIE,
                             {0: "21131", 1: x, 2: z, 3: 0})
        await c.drain(0.2)
        row = _mission_row(srv.db, char_id, 50001)
        assert row["progress"] == 0, "unmatched kills must not count"
        assert not any(p.type == P.SET_MISSION_PARAM for p in c.pushes)
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_class8_time_limit_chain_pays_star_milestones(server):
    """Class-8 time-limit mission: complete_mission.parm is the earned star
    (GetTimeLimitMissionStar). The server pays the base TimeLimit
    ShowRewardId bundle plus, per star, the Reward1/2/3 milestone bundles —
    all real ShowRewardData / ItemData grants (client toast crash invariant).
    """
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "TimeLimitDawn")
    await c.drain(0.2)
    try:
        # accept the Class-8 chain mission and drive it to COMPLETE
        assert srv.db.accept_mission(char_id, 46001)
        srv.db.set_mission_progress(char_id, 46001, 1, state=1)
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        await c.send_request(P.COMPLETE_MISSION, {0: "46001", 1: 3})
        resp = await c.next_push(P.RET_COMPLETE_MISSION, timeout=3.0)
        assert resp is not None
        assert sproto.as_str(resp.body[0]) == "46001"
        assert resp.body[1] == 0
        tip = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=3.0)
        assert tip is not None
        items = [sproto.decode_typed(e, {0: "s", 1: "i", 2: "i"})
                 for e in decode_object_array(tip.body[0])]
        ids = {e[0] for e in items}
        assert "2001" in ids and "1001" in ids
        # base (70001: 1 each) + R1 47101 (1500) + R2 47201 (2500) +
        # R3 47301 (4000) -> 8001 cash total
        gained = (srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
                  - gold_before)
        assert gained == 1 + 1500 + 2500 + 4000
        # only real ItemData ids may ride the toast
        from server import game_data as GD
        real = {int(x) for x in GD.item_table().keys() if str(x).isdigit()}
        assert all(int(i) in real for i in ids) and all(
            int(i) in economy.VALID_ITEM_IDS for i in ids)

        # a Class-8 complete WITHOUT parm (starless client) must not crash:
        # it defaults to star 0 and pays only the base bundle. 46002's handle
        # is 46001's chain NextID, so it was auto-accepted on the completion.
        cnt2 = economy.mission_def(46002)["count"]
        srv.db.set_mission_progress(char_id, 46002, cnt2, state=1)
        gold2 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        await c.send_request(P.COMPLETE_MISSION, {0: "46002"})
        resp2 = await c.next_push(P.RET_COMPLETE_MISSION, timeout=3.0)
        assert resp2 is not None and resp2.body[1] == 0
        assert (srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
                - gold2) == 1   # base 70001 cash only
    finally:
        await c.close()