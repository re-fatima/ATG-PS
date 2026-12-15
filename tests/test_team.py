"""Team system (M14): create/invite/join/apply/kick/leave, search, goal
reconfig, matchmaking-state pushes and the copy-entry confirm handshake.

Protocol facts (from analysis/SprotoType/{team,teammember,invite_join_team,
apply_join_team,sync_random_team_state,...}.cs + NetReceiver.cs):
- team  {id(0), teamleader(1) teammember, count(2), isVerfiy(3),
         teammembers(4) map<id,teammember>, goalId(5), minLevel(6),
         maxLevel(7), recruit(8)}.
- teammember {id(0), teamid(1), name(2), level(3), profession(4),
  combValue(5), mapInfoId(6), lineIndex(7), memberType(8), hp(9),
  max_hp(10), vip(11), time(12), apply_time(13), visual(14), curNum(15),
  guildId(16), guildName(17)}.
- Membership changes are pushed as full update_team(518){team}; a leaving /
  kicked member receives an EMPTY update_team (client clears TeamInfo).
- req_join_team.isapply: chat-link join = false, invite accept = true."""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick

TEAM_SPEC = {0: "i", 1: "o", 2: "i", 3: "i", 4: "oa", 5: "s",
             6: "i", 7: "i", 8: "i"}
MEMBER_SPEC = {0: "i", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i", 6: "i",
               7: "i", 8: "i", 9: "i", 10: "i", 11: "i", 12: "i",
               13: "i", 14: "o", 15: "i", 16: "i", 17: "s"}

GOAL = "1"          # a real economy.COPY_SCENES key ("Back Alley Brawl")


def team_members(frame):
    team = sproto.decode_typed(sproto.as_bytes(frame.body[0]), TEAM_SPEC)
    members = {}
    for m in team.get(4) or []:          # map<id,teammember> element bytes
        d = sproto.decode_typed(sproto.as_bytes(m), MEMBER_SPEC)
        members[d[0]] = d
    return team, members


def member_names(frame):
    return {v[2] for v in team_members(frame)[1].values()}


def as_elements(blob) -> list:
    """Parse a consecutive u32-len + object stream (the client's read_map
    wire shape) into raw element bytes."""
    blob = sproto.as_bytes(blob)
    out, off = [], 0
    while off + 4 <= len(blob):
        n = int.from_bytes(blob[off:off + 4], "little")
        off += 4
        if off + n > len(blob):
            break
        out.append(blob[off:off + n])
        off += n
    return out


async def _close(client):
    if client is not None:
        try:
            await client.close()
        except Exception:
            pass


@pytest.mark.asyncio
async def test_team_create_reconfig_and_join(server):
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "TLead")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "TJoin", b_acc)

        # A creates a team for copy goal "1"
        resp = await a.rpc(P.REQ_INVITE_TEAM, {
            0: -1, 1: GOAL, 2: 1, 3: 99, 4: 1, 5: 1})
        assert resp.body is not None
        team_frame = await a.next_push(P.UPDATE_TEAM)
        team, members = team_members(team_frame)
        assert team[0] > 0 and len(members) == 1
        assert members[a_id][2] == "TLead"
        assert team[8] == 1                      # recruit
        team_id = team[0]

        # A reconfigures the team (open membership kept so B can join)
        await a.rpc(P.REQ_CHANGE_TEAM_GOAL, {
            0: GOAL, 1: 10, 2: 30, 3: 1, 4: 1})
        gauge = await a.next_push(P.UPDATE_TEAM)
        gteam, _ = team_members(gauge)
        assert gteam[6] == 10 and gteam[7] == 30 and gteam[3] == 1

        # B joins directly (chat-link: isapply=false)
        await b.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        repush = await b.next_push(P.UPDATE_TEAM)
        names = member_names(repush)
        assert names == {"TLead", "TJoin"}
        # A also refreshed
        aframe = await a.next_push(P.UPDATE_TEAM)
        assert member_names(aframe) == {"TLead", "TJoin"}
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_team_verify_apply_flow(server):
    """On a verify-locked team (isVerfiy 0) a chat-link join queues as an
    application; the leader approves/denies with apply_join_result."""
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "TAppLead")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "TAppB", b_acc)

        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 0, 5: 1})   # verify locked
        team_frame = await a.next_push(P.UPDATE_TEAM)
        team_id = team_members(team_frame)[0][0]

        # B "joins" but lands in the application queue
        await b.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        apply_frame = await a.next_push(P.APPLY_JOIN_TEAM)
        applicant = sproto.decode_typed(sproto.as_bytes(apply_frame.body[0]),
                                        MEMBER_SPEC)
        assert applicant[0] == b_id and applicant[2] == "TAppB"
        assert applicant[12] > 0                  # application time

        # A accepts B -> B's pending-application clears via
        # apply_join_state(576) {teamid, isAgree=1}
        await a.rpc(P.APPLY_JOIN_RESULT, {0: b_id, 1: 1})
        both = await a.next_push(P.UPDATE_TEAM)
        assert member_names(both) == {"TAppLead", "TAppB"}
        assert srv.db.team_apply_count(team_id) == 0
        b_state = await b.next_push(P.APPLY_JOIN_STATE)
        assert b_state.body[0] == team_id and b_state.body[1] == 1

        # C applies but is rejected -> cancel_apply_join_team push to leader
        # AND apply_join_state {isAgree=0} to the applicant (clears C's
        # "requested" badge — apply_join_state_handler RemoveApplyTeam)
        c_acc = fresh_account(srv)
        c, c_id = await login_and_pick(game_port, "TAppC", c_acc)
        await c.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        await a.next_push(P.APPLY_JOIN_TEAM)
        await a.rpc(P.APPLY_JOIN_RESULT, {0: c_id, 1: 0})
        cancel_frame = await a.next_push(P.CANCEL_APPLY_JOIN_TEAM)
        assert cancel_frame.body[0] == c_id
        c_state = await c.next_push(P.APPLY_JOIN_STATE)
        assert c_state.body[0] == team_id and c_state.body[1] == 0
        assert srv.db.get_team_member(team_id, c_id) is None
        await _close(c)
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_team_invite_flow(server):
    srv, _gate, game_port = server
    a = c = None
    try:
        a, a_id = await login_and_pick(game_port, "TInvLead")
        c_acc = fresh_account(srv)
        c, c_id = await login_and_pick(game_port, "TInvitee", c_acc)

        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        team_frame = await a.next_push(P.UPDATE_TEAM)
        team_id = team_members(team_frame)[0][0]

        # A invites C
        await a.rpc(P.REQ_INVITE_TEAM, {0: c_id, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        invite = await c.next_push(P.INVITE_JOIN_TEAM)
        assert invite.body[0] == team_id
        invited = sproto.decode_typed(sproto.as_bytes(invite.body[1]),
                                      MEMBER_SPEC)
        assert invited[0] == c_id
        assert invite.body[2] == GOAL

        # C accepts: reply to server; the inviter is notified; then join
        await c.rpc(P.RET_INVITE_JOIN_TEAM, {0: 1, 1: c_id})
        result = await a.next_push(P.REQ_INVITE_TEAM_RESULT)
        assert result.body[0] == 1 and result.body[1] == c_id
        await c.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: True})
        cframe = await c.next_push(P.UPDATE_TEAM)
        assert member_names(cframe) == {"TInvLead", "TInvitee"}
    finally:
        await _close(a)
        await _close(c)


@pytest.mark.asyncio
async def test_team_kick_leave_and_disband(server):
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "TKickLead")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "TKickB", b_acc)
        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        team_id = team_members(await a.next_push(P.UPDATE_TEAM))[0][0]
        await b.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        await b.next_push(P.UPDATE_TEAM)
        await a.drain(0.3)              # both sides got a full refresh

        # leader kicks B — B's client clears its team (empty update_team)
        await a.rpc(P.TEAM_KICK, {0: b_id})
        cleared = await b.next_push(P.UPDATE_TEAM)
        assert 0 not in cleared.body       # no team object
        assert member_names(await a.next_push(P.UPDATE_TEAM)) == {"TKickLead"}
        assert srv.db.get_team_member(team_id, b_id) is None

        # B rejoins, then leaves on their own accord
        await b.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        await b.next_push(P.UPDATE_TEAM)
        await a.drain(0.3)              # A gets a refresh from the rejoin
        await b.rpc(P.LEAVE_TEAM, {0: team_id, 1: b_id})
        b_left = await b.next_push(P.UPDATE_TEAM)
        assert 0 not in b_left.body     # B cleared its team
        assert member_names(await a.next_push(P.UPDATE_TEAM)) == {"TKickLead"}

        # leader leaves -> team dissolves for everyone
        await a.rpc(P.LEAVE_TEAM, {0: team_id, 1: a_id})
        cleared_a = await a.next_push(P.UPDATE_TEAM)
        assert 0 not in cleared_a.body
        assert srv.db.get_team(team_id) is None
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_team_search_and_view_other(server):
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "TSearchLead")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "TSearchB", b_acc)
        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        team_id = team_members(await a.next_push(P.UPDATE_TEAM))[0][0]

        # search for teams of this goal
        await b.rpc(P.GET_TEAM_LIST, {0: GOAL})
        listing = await b.next_push(P.RET_GET_TEAM_LIST)
        elements = listing.body[0] if isinstance(listing.body[0], list) \
            else as_elements(listing.body[0])
        hits = [sproto.decode_typed(sproto.as_bytes(x), TEAM_SPEC)
                for x in elements]
        assert any(t[0] == team_id for t in hits)

        # B inspects A's team via req_other_team -> update_team push
        await b.rpc(P.REQ_OTHER_TEAM, {0: a_id})
        viewed = await b.next_push(P.UPDATE_TEAM)
        assert member_names(viewed) == {"TSearchLead"}
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_team_multi_copy_confirm_enters_ready_members(server):
    """enter_multi_copy_scene_confirm -> ask_confirm push to everyone ->
    member ret_ask_confirm acks -> once the whole team is ready the server
    starts the copy (NPC_CREATE + COUNT_DOWN) for each online member."""
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "TMCLead")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "TMCB", b_acc)
        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        team_id = team_members(await a.next_push(P.UPDATE_TEAM))[0][0]
        await b.rpc(P.REQ_JOIN_TEAM, {0: team_id, 1: False})
        await b.next_push(P.UPDATE_TEAM)

        resp = await a.rpc(P.ENTER_MULTI_COPY_SCENE_CONFIRM,
                           {0: GOAL, 1: 1, 2: False})
        assert resp.body[0] == "0"   # ack via request class (field 0 str)

        # both members are asked to confirm with the same session id
        ask_a = await a.next_push(P.ASK_CONFIRM_MULTI_COPY_SCENE)
        ask_b = await b.next_push(P.ASK_CONFIRM_MULTI_COPY_SCENE)
        session = ask_a.body[2]
        assert ask_b.body[2] == session
        assert ask_a.body[0] == GOAL and ask_a.body[1] == 1

        # both ready
        await a.rpc(P.RET_ASK_CONFIRM_MULTI_COPY_SCENE,
                    {0: session, 1: 0})
        # each ack is relayed as notify_confirm_state {characterId, state} to
        # BOTH members (the leader's prep page flips the ready pic per id)
        relay_a = await a.next_push(P.NOTIFY_CONFIRM_STATE)
        relay_b = await b.next_push(P.NOTIFY_CONFIRM_STATE)
        assert relay_a.body[0] == a_id and relay_a.body[1] == 0
        assert relay_b.body == relay_a.body
        await a.next_push(P.NOTIFY_CONFIRM_STATE)
        await b.next_push(P.NOTIFY_CONFIRM_STATE)
        await b.rpc(P.RET_ASK_CONFIRM_MULTI_COPY_SCENE,
                    {0: session, 1: 0})
        for _ in range(2):
            await a.next_push(P.NOTIFY_CONFIRM_STATE)
            await b.next_push(P.NOTIFY_CONFIRM_STATE)

        # copy starts: every member gets the scene handoff (enter_map + the
        # copy's main_player_create) so the client leaves the city, then the
        # countdown (553) push
        enter_a = await a.next_push(P.ENTER_MAP)
        enter_b = await b.next_push(P.ENTER_MAP)
        assert enter_a.body is not None and enter_b.body is not None
        got_a = await a.next_push(P.COUNT_DOWN)
        got_b = await b.next_push(P.COUNT_DOWN)
        assert got_a.body is not None and got_b.body is not None
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_team_match_state_pushes(server):
    srv, _gate, game_port = server
    a = None
    try:
        a, a_id = await login_and_pick(game_port, "TMMLead")
        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        team_id = team_members(await a.next_push(P.UPDATE_TEAM))[0][0]
        # leader starts matching for the goal -> sync_random_team_state push
        await a.rpc(P.RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        state = await a.next_push(P.SYNC_RANDOM_TEAM_STATE)
        assert state.body[0] == 1            # matching
        assert state.body[1] == GOAL and state.body[2] == 1
        # stop matching -> idle state
        await a.rpc(P.STOP_RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        idle = await a.next_push(P.SYNC_RANDOM_TEAM_STATE)
        assert idle.body[0] == 0
    finally:
        await _close(a)


@pytest.mark.asyncio
async def test_solo_match_pairs_two_queued_players(server):
    """Two teamless players queueing random_select_team for the same goal
    are paired into a fresh verified team (leader = the earlier queuer)."""
    srv, _gate, game_port = server
    a = b = None
    try:
        a, a_id = await login_and_pick(game_port, "SoloMatchA")
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "SoloMatchB", b_acc)

        # A queues solo for the goal: no partner yet, stays in the solo pool
        await a.rpc(P.RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        st = await a.next_push(P.SYNC_RANDOM_TEAM_STATE)
        assert st.body[0] == 1            # matching
        assert srv.solo_pool.get((GOAL, 1), {}).get(a_id) is not None
        # the wait box is swapped for "you are rank N in the queue" via the
        # update_queue_rank(577) push {rank, remain_time}
        qr = await a.next_push(P.UPDATE_QUEUE_RANK)
        assert qr is not None and qr.body[0] == 1 and qr.body[1] == 0

        # B queues for the same goal -> server pairs them into a fresh team
        await b.rpc(P.RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        team_a = await a.next_push(P.UPDATE_TEAM)
        team_b = await b.next_push(P.UPDATE_TEAM)
        assert member_names(team_a) == {"SoloMatchA", "SoloMatchB"}
        assert member_names(team_b) == {"SoloMatchA", "SoloMatchB"}
        t_a, members_a = team_members(team_a)
        assert t_a[3] == 0, "paired team is pushed verified (isVerfiy 0)"
        leader = sproto.decode_typed(sproto.as_bytes(t_a[1]), MEMBER_SPEC)
        assert leader[0] == a_id, "earlier queuer becomes the team leader"
        assert a_id in members_a and b_id in members_a
        # both solo seekers pop the team UI: random_select_ok(610) carries
        # the goal {id(string), type1(int)} (random_select_ok_handler opens
        # TeamRootNew — closes the "searching" state on the real client)
        for cli in (a, b):
            ok = await cli.next_push(P.RANDOM_SELECT_OK)
            assert ok is not None, "random_select_ok push after pairing"
            assert ok.body[0] == GOAL and ok.body[1] == 1

        # both left the solo queue; the verified team syncs state IDLE so the
        # clients stop showing "matching" (the leader's condition is consistent)
        assert not srv.solo_pool.get((GOAL, 1))
        st_b = await b.next_push(P.SYNC_RANDOM_TEAM_STATE)
        assert st_b.body[0] == 0 and st_b.body[1] == GOAL
    finally:
        await _close(a)
        await _close(b)


@pytest.mark.asyncio
async def test_leader_match_drains_queued_solo(server):
    """A leader putting an open team in the matching pool drains solo players
    that are already queued for the same goal."""
    srv, _gate, game_port = server
    a = b = None
    try:
        # solo player queues FIRST
        b_acc = fresh_account(srv)
        b, b_id = await login_and_pick(game_port, "DrainSolo", b_acc)
        await b.rpc(P.RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        await b.next_push(P.SYNC_RANDOM_TEAM_STATE)
        assert srv.solo_pool.get((GOAL, 1), {}).get(b_id) is not None

        # leader then creates an open team and starts matching -> B absorbed
        a, a_id = await login_and_pick(game_port, "DrainLead")
        await a.rpc(P.REQ_INVITE_TEAM, {0: -1, 1: GOAL, 2: 1, 3: 99,
                                        4: 1, 5: 1})
        await a.next_push(P.UPDATE_TEAM)
        await a.rpc(P.RANDOM_SELECT_TEAM, {0: GOAL, 1: 1})
        team_b = await b.next_push(P.UPDATE_TEAM)
        assert member_names(team_b) == {"DrainLead", "DrainSolo"}
        assert not srv.solo_pool.get((GOAL, 1))
        # the drained solo player is taken out of "searching" by 610
        ok_b = await b.next_push(P.RANDOM_SELECT_OK)
        assert ok_b is not None and ok_b.body[0] == GOAL and ok_b.body[1] == 1
    finally:
        await _close(a)
        await _close(b)