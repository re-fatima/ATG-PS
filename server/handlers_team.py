"""Team & multi-copy group handlers (M14).

The v235 client exposes a full team system (analysis/Team.cs,
TeamUIRootNewLogic, TeamPreparationRootLogic, SearchTeamRootLogic,
CreateTeamRootLogic, ChatMessageLineLogic/NewMessageItemLogic):
- create/invite/join/apply/kick/leave + goal/settings edits
- team search and "view other player's team" reads
- auto-matchmaking for a copy goal (random_select_team / stop_)
- the copy-entry confirm handshake (ask_confirm_multi_copy_scene 602 ->
  member ret_ask_confirm 217 -> server enters the whole team into the copy)

Team shape (SprotoType.team): {id(0), teamleader(1) teammember,
count(2), isVerfiy(3) 0=approval-required, teammembers(4)
map<id,teammember>, goalId(5) s, minLevel(6), maxLevel(7), recruit(8)}.
A team has at most 4 members (Team.IsFull: mTeamMembers[2].IsValid()).

Wire semantics that matter:
- req_join_team.isapply : client chat-link join sends false (spontaneous
  request, may become an application), invite-accept sends true (already
  approved by the leader => direct join even when the team is verify-locked).
- `.isVerfiy` value: 0 = verification (approval) required, 1 = open.
- Hostile-ish mutations are pushed as full update_team(518) refreshes so
  every online member's TeamInfo stays consistent; a leaving/kicked player
  gets an EMPTY update_team (client Team.cs treats a missing team object as
  "no team").
- update_team_member(575) is for single-member changes only (kept for
  future hp/position sync; membership changes use the full refresh).
"""

import logging
import time

from . import config
from . import economy
from . import game_data as GD
from . import protocol as P
from . import world as W

log = logging.getLogger("atg.handlers_team")

TEAM_MAX_MEMBERS = 4
MATCH_STATE_MATCHING = 1
MATCH_STATE_IDLE = 0


class TeamHandlersMixin:
    # -- helpers --------------------------------------------------------

    def _team_member_dict(self, row, team, member_type, cur_num) -> dict:
        """Build the wire teammember dict for a member row (the join query
        exposes character columns alongside team_members.*)."""
        comb, hp = W.compute_power(row["level"], None, row["profession"])
        try:
            hp = row["hp"] or hp
        except (KeyError, TypeError):
            pass
        return {
            "id": row["char_id"],
            "teamid": team["id"] if team else 0,
            "name": row["name"],
            "level": row["level"],
            "profession": row["profession"],
            "comb_value": comb,
            "map_info_id": self._int(row["map_id"], 0),
            "line_index": 0,
            "member_type": member_type,
            "hp": hp,
            "max_hp": row["max_hp"] or hp,
            "vip": 0,
            "time": row["joined_at"] if "joined_at" in row.keys() else 0,
            "cur_num": cur_num,
            "guild_id": 0,
            "guild_name": "",
        }

    def _team_members(self, team) -> list:
        """Full team member dict list (leader first) for encode_team."""
        rows = self.server.db.list_team_members(team["id"])
        cur = len(rows)
        out = []
        for r in rows:
            out.append(self._team_member_dict(r, team, r["member_type"], cur))
        return out

    def _team_blob(self, team, members=None) -> bytes:
        members = members or self._team_members(team)
        return P.encode_team(
            members, team["id"], team["goal_id"], team["min_level"],
            team["max_level"], team["is_verify"], team["recruit"])

    def _push_to_char(self, char_id: int, tag: int, body: dict) -> None:
        wp = self.server.world.get_player_anywhere(char_id)
        if wp is not None:
            conn = wp.conn
        else:
            # The member may be picked but still loading the world (no
            # WorldPlayer yet); reach them through the live-session registry.
            conn = self.server.sessions.get(char_id)
        if conn is not None:
            try:
                conn.push(tag, body)
            except Exception:
                log.exception("team push to char %s failed", char_id)

    def _push_team(self, team) -> None:
        """Refresh UPDATE_TEAM for every online member of `team`."""
        blob = self._team_blob(team)
        for r in self.server.db.list_team_members(team["id"]):
            self._push_to_char(r["char_id"], P.UPDATE_TEAM, {0: blob})

    def _team_visual(self, row) -> bytes:
        return W._visual_blob(row["profession"], row["name"])

    def _member_wire(self, row, apply_time: int = 0):
        """teammember bytes for an apply/invite push (the applicant/invitee
        does not belong to the team yet, so teamid = 0 and member_type = 1).
        The teammember.time field carries the application timestamp so the
        leader's apply list can order/age them."""
        try:
            comb, hp = W.compute_power(row["level"], None, row["profession"])
        except Exception:
            comb, hp = 0, 100
        return P.encode_teammember({
            "id": row["id"], "teamid": 0, "name": row["name"],
            "level": row["level"], "profession": row["profession"],
            "comb_value": comb, "map_info_id": self._int(row["map_id"], 0),
            "line_index": 0, "member_type": 1, "hp": hp,
            "max_hp": row["max_hp"] or hp, "vip": 0, "time": apply_time,
            "cur_num": 1,
        }, self._team_visual(row))

    # -- setup / invites -------------------------------------------------

    async def h_req_invite_team(self, s, msg) -> None:
        """req_invite_team {characterid(0), goalId(1) s, minLevel(2),
        maxLevel(3), isVerfiy(4), recruit(5)}.

        characterid >= 0 -> invite that player into the caller's team;
        characterid == -1 (or absent) -> CREATE a team with the given goal.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        target = self._int(msg.body.get(0), -1)
        goal_id = str(msg.body.get(1, ""))
        min_level = self._int(msg.body.get(2, 1), 1)
        max_level = self._int(msg.body.get(3, 99), 99)
        is_verify = self._int(msg.body.get(4, 0), 0)
        recruit = self._int(msg.body.get(5, 1), 1)
        team = db.get_team_by_member(char_id)
        if target >= 0:
            if team is None or team["leader"] != char_id:
                s.respond(msg, {0: 1})
                return
            if db.team_member_count(team["id"]) >= TEAM_MAX_MEMBERS:
                return
            ref = db.get_character(target)
            if ref is None:
                return
            if db.get_team_by_member(target) is not None:
                return
            # remember the pending invite for ret_invite_join_team(110)
            self.server.team_invites[target] = (team["id"], char_id)
            self._push_to_char(target, P.INVITE_JOIN_TEAM, {
                0: team["id"],
                1: self._member_wire(ref),
                2: team["goal_id"],
            })
            s.respond(msg, {})
            return
        if team is not None:
            return
        team = db.create_team(char_id, goal_id, min_level, max_level,
                              is_verify, recruit)
        if team is not None:
            self._push_team(team)
        s.respond(msg, {})

    async def h_ret_invite_join_team(self, s, msg) -> None:
        """ret_invite_join_team {ok(0), id(1)} — the invitee's reply. Echo
        it back to the inviter so their pending-invite UI clears, and keep
        the invitee on path (they also send req_join_team when accepted)."""
        row = self._require_char(s)
        if row is None:
            return
        ok = self._int(msg.body.get(0), 0)
        target_id = self._int(msg.body.get(1), -1)
        invite = self.server.team_invites.pop(target_id, None)
        if invite is not None:
            inviter = invite[1]
            self._push_to_char(inviter, P.REQ_INVITE_TEAM_RESULT,
                               {0: ok, 1: target_id})
        s.respond(msg, {})

    # -- join / apply -----------------------------------------------------

    async def h_req_join_team(self, s, msg) -> None:
        """req_join_team {teamid(0), isapply(1)}:
        * isapply=false (chat-link request): join directly if open, else
          queue as an application for the leader (apply_join_team push).
        * isapply=true (invite accept): the leader already approved -> join
          directly even for verify-locked teams."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        team_id = self._int(msg.body.get(0), -1)
        is_apply = bool(msg.body.get(1, False))
        if db.get_team_by_member(char_id) is not None:
            return
        team = db.get_team(team_id)
        if team is None:
            s.respond(msg, {0: 2})
            return
        if db.team_member_count(team_id) >= TEAM_MAX_MEMBERS:
            return
        verify_locked = team["is_verify"] == 0
        if verify_locked and not is_apply:
            now = int(time.time())
            db.add_team_apply(team_id, char_id)
            self._push_to_char(team["leader"], P.APPLY_JOIN_TEAM,
                               {0: self._member_wire(row, apply_time=now)})
            s.respond(msg, {0: 0})
            return
        db.add_team_member(team_id, char_id, member_type=1)
        db.remove_team_apply(team_id, char_id)
        self._push_team(team)
        s.respond(msg, {0: 0})

    async def h_apply_join_result(self, s, msg) -> None:
        """apply_join_result {characterId(0), isAgree(1)} — the leader's
        verdict on an application."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        applicant = self._int(msg.body.get(0), -1)
        agree = self._int(msg.body.get(1), 0) != 0
        team = db.get_team_by_member(row["id"])
        if team is None or team["leader"] != row["id"]:
            return
        if agree:
            if db.team_member_count(team["id"]) < TEAM_MAX_MEMBERS:
                db.add_team_member(team["id"], applicant, member_type=1)
            db.remove_team_apply(team["id"], applicant)
            self._push_team(team)
        else:
            db.remove_team_apply(team["id"], applicant)
            self._push_to_char(row["id"], P.CANCEL_APPLY_JOIN_TEAM,
                               {0: applicant})
        # apply_join_state(576) {teamid, isAgree} clears the applicant's
        # pending-application UI (apply_join_state_handler RemoveApplyTeam on
        # isAgree=0; the approve side no-ops but keeps the wire symmetric).
        self._push_to_char(applicant, P.APPLY_JOIN_STATE,
                           {0: team["id"], 1: 1 if agree else 0})
        s.respond(msg, {})

    # -- team management ---------------------------------------------------

    async def h_update_team_setting(self, s, msg) -> None:
        """update_team_setting {isVerfiy(0)} — leader switches verify on/off."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is None or team["leader"] != row["id"]:
            return
        db.set_team_goal(team["id"], team["goal_id"], team["min_level"],
                         team["max_level"], self._int(msg.body.get(0), 0),
                         team["recruit"])
        self._push_team(db.get_team(team["id"]))
        s.respond(msg, {})

    async def h_req_change_team_goal(self, s, msg) -> None:
        """req_change_team_goal {goalId(0) s, minLevel(1), maxLevel(2),
        isVerfiy(3), recruit(4)} — leader reconfigures the team."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is None or team["leader"] != row["id"]:
            return
        db.set_team_goal(team["id"],
                         str(msg.body.get(0, team["goal_id"])),
                         self._int(msg.body.get(1, team["min_level"]),
                                   team["min_level"]),
                         self._int(msg.body.get(2, team["max_level"]),
                                   team["max_level"]),
                         self._int(msg.body.get(3, team["is_verify"]),
                                   team["is_verify"]),
                         self._int(msg.body.get(4, team["recruit"]),
                                   team["recruit"]))
        self._push_team(db.get_team(team["id"]))
        s.respond(msg, {})

    async def h_team_kick(self, s, msg) -> None:
        """team_kick {characterId(0)} — leader removes a member."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is None or team["leader"] != row["id"]:
            return
        target = self._int(msg.body.get(0), -1)
        if target == row["id"] or db.get_team_member(team["id"], target) is None:
            return
        db.remove_team_member(team["id"], target)
        self._push_to_char(target, P.UPDATE_TEAM, {})
        self._push_team(team)
        s.respond(msg, {})

    async def h_leave_team(self, s, msg) -> None:
        """leave_team {teamid(0), characterId(1)} — leave; leader leaves
        disband the team entirely."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is None:
            return
        if team["leader"] == row["id"]:
            for r in db.list_team_members(team["id"]):
                self._push_to_char(r["char_id"], P.UPDATE_TEAM, {})
            db.delete_team(team["id"])
        else:
            db.remove_team_member(team["id"], row["id"])
            self._push_to_char(row["id"], P.UPDATE_TEAM, {})
            self._push_team(team)
        s.respond(msg, {})

    # -- search / view ------------------------------------------------------

    async def h_get_team_list(self, s, msg) -> None:
        """get_team_list {goalId(0)} — search teams recruiting for a copy
        goal; reply is pushed as ret_get_team_list(574) {teams map}."""
        row = self._require_char(s)
        if row is None:
            return
        goal_id = str(msg.body.get(0, ""))
        blobs = []
        for t in self.server.db.search_teams(goal_id, row["id"]):
            blobs.append(self._team_blob(t))
        self._push_to_char(row["id"], P.RET_GET_TEAM_LIST, {
            0: P._enc.encode_object_array(blobs),
        })
        s.respond(msg, {})

    async def h_req_other_team(self, s, msg) -> None:
        """req_other_team {id(0)} — show another player's team to a player
        who has none (HitOtherPLayerLogic)."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        if db.get_team_by_member(row["id"]) is not None:
            return
        target = self._int(msg.body.get(0), -1)
        team = db.get_team_by_member(target)
        if team is not None:
            self._push_to_char(row["id"], P.UPDATE_TEAM,
                               {0: self._team_blob(team)})
        s.respond(msg, {})

    async def h_urge_team_leader(self, s, msg) -> None:
        """urge_team_leader {} — a member pings the leader (push
        notice_urge_team_leader(682) {name, id})."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is not None and team["leader"] != row["id"]:
            self._push_to_char(team["leader"], P.NOTICE_URGE_TEAM_LEADER,
                               {0: row["name"], 1: row["id"]})
        s.respond(msg, {})

    # -- matchmaking ---------------------------------------------------------

    def _team_pool(self, goal_id, goal_type) -> dict:
        key = (goal_id, goal_type)
        pool = self.server.team_pool.setdefault(key, {})
        return pool                     # {team_id: True} matching teams

    def _solo_pool(self, goal_id, goal_type) -> dict:
        key = (goal_id, goal_type)
        return self.server.solo_pool.setdefault(key, {})  # char_id -> 0

    def _drain_solo_into_team(self, team_id: int, goal_id: str,
                              goal_type: int) -> list:
        """Move queued solo players (same goal) into an open team up to the
        member cap. Returns the char_ids newly joined (for state mirroring).
        A solo player who left queue or joined another team meanwhile is
        skipped and dropped from the pool (add_team_member REPLACEs, so never
        pair with someone who already has a team)."""
        db = self.server.db
        cap = TEAM_MAX_MEMBERS - db.team_member_count(team_id)
        if cap <= 0:
            return []
        pool = self._solo_pool(goal_id, goal_type)
        joined = []
        for cid in list(pool):
            if len(joined) >= cap:
                break
            if not self.server.sessions.get(cid) \
                    or db.get_team_by_member(cid) is not None:
                pool.pop(cid, None)
                continue
            db.add_team_member(team_id, cid, member_type=1)
            joined.append(cid)
            pool.pop(cid, None)
            # the auto-matched solo player pops the team UI (610 opens
            # TeamRootNew); the leader's team screen already shows them.
            self._push_random_select_ok(cid, goal_id, goal_type)
        return joined

    def _push_random_select_ok(self, char_id: int, goal_id: str,
                               goal_type: int) -> None:
        """random_select_ok(610) {id(str), type1(int)} — auto-match landed.

        The client's random_select_ok_handler closes the matching wait and
        opens TeamRootNew (the team/group screen); without it a player who
        auto-matched into a team is never taken out of the "searching" state.
        """
        self._push_to_char(char_id, P.RANDOM_SELECT_OK, {
            0: goal_id, 1: goal_type,
        })

    def _refresh_queue_ranks(self, goal_id: str, goal_type: int) -> None:
        """Push update_queue_rank(577) {rank, remain_time} to every player
        still queued solo for a copy goal.

        update_queue_rank_handler (client) swaps the generic matching wait
        for "you are rank N in the queue" (OpenWaitBox with #{100158} = rank
        arg); field 1 (remain_time) is not rendered, so the server sends 0.
        Rank = the player's 1-based position in the pool (insertion order).
        """
        pool = self._solo_pool(goal_id, goal_type)
        for i, cid in enumerate(list(pool), 1):
            self._push_to_char(cid, P.UPDATE_QUEUE_RANK, {0: i, 1: 0})

    def _pair_solo(self, goal_id: str, goal_type: int, char_id: int):
        """Form a team from two queued solo players for the same goal.
        Returns the new team id, or None when no partner is queued. The
        matched team stays open in the matching pool to absorb more players
        and is pushed as verified (is_verify=0) so the leader's Match button
        flips to "stop matching" (Team.cs isVertify = isVerfiy == 0)."""
        db = self.server.db
        pool = self._solo_pool(goal_id, goal_type)
        partner = next((cid for cid in list(pool)
                        if cid != char_id and self.server.sessions.get(cid)
                        and db.get_team_by_member(cid) is None), None)
        if partner is None:
            return None
        pool.pop(partner, None)
        self._refresh_queue_ranks(goal_id, goal_type)
        team = db.create_team(partner, goal_id, 0, 0, 0, 1)
        if team is None:
            return None
        db.add_team_member(team["id"], char_id, member_type=1)
        # keep matching so later solo players can fill the team up to the cap
        self._team_pool(goal_id, goal_type)[team["id"]] = True
        self._push_team(db.get_team(team["id"]))
        # both were solo seekers: each one's client pops the team UI now
        self._push_random_select_ok(partner, goal_id, goal_type)
        self._push_random_select_ok(char_id, goal_id, goal_type)
        return team["id"]

    async def h_random_select_team(self, s, msg) -> None:
        """random_select_team {id(0) goal, type1(1)} — start auto-matching
        for a copy goal. A team leader puts the (open) team in the matching
        pool and drains any queued solo players into it; a teamless player
        joins an existing matching team, pairs with another queued solo
        player, or queues solo. State is mirrored with sync_random_team_state."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        goal_id = str(msg.body.get(0, ""))
        goal_type = self._int(msg.body.get(1, 1), 1)
        team = db.get_team_by_member(char_id)
        just_paired = False
        if team is not None and team["leader"] == char_id:
            self._team_pool(goal_id, goal_type)[team["id"]] = True
            self._drain_solo_into_team(team["id"], goal_id, goal_type)
            self._refresh_queue_ranks(goal_id, goal_type)
            self._push_team(db.get_team(team["id"]))
        elif team is None:
            # teamless player: drop into an open matching team first
            placed = False
            for t in self._team_pool(goal_id, goal_type):
                team = db.get_team(t)
                if team is None or db.team_member_count(t) >= TEAM_MAX_MEMBERS:
                    continue
                db.add_team_member(t, char_id, member_type=1)
                self._push_team(db.get_team(t))
                self._push_random_select_ok(char_id, goal_id, goal_type)
                placed = True
                break
            if not placed:
                # pair with another queued solo player, else queue solo
                matched_id = self._pair_solo(goal_id, goal_type, char_id)
                if matched_id is not None:
                    team = db.get_team(matched_id)
                    just_paired = True
                else:
                    self._solo_pool(goal_id, goal_type)[char_id] = 0
                    self._refresh_queue_ranks(goal_id, goal_type)
        # A freshly-paired team is pushed verified, so sync the IDLE state too
        # (both leave "matching"); everyone else keeps the MATCHING mirror.
        state = MATCH_STATE_IDLE if just_paired else MATCH_STATE_MATCHING
        body = {0: state, 1: goal_id, 2: goal_type}
        if team is not None:
            for r in db.list_team_members(team["id"]):
                self._push_to_char(r["char_id"], P.SYNC_RANDOM_TEAM_STATE,
                                   body)
        else:
            self._push_to_char(char_id, P.SYNC_RANDOM_TEAM_STATE, body)
        s.respond(msg, {})

    async def h_stop_random_select_team(self, s, msg) -> None:
        """stop_random_select_team {id(0), type1(1)} — cancel matching."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        goal_id = str(msg.body.get(0, ""))
        goal_type = self._int(msg.body.get(1, 1), 1)
        team = db.get_team_by_member(char_id)
        if team is not None and team["leader"] == char_id:
            self._team_pool(goal_id, goal_type).pop(team["id"], None)
            for r in db.list_team_members(team["id"]):
                self._push_to_char(r["char_id"], P.SYNC_RANDOM_TEAM_STATE,
                                   {0: MATCH_STATE_IDLE, 1: goal_id,
                                    2: goal_type})
        else:
            self._solo_pool(goal_id, goal_type).pop(char_id, None)
            self._push_to_char(char_id, P.SYNC_RANDOM_TEAM_STATE,
                               {0: MATCH_STATE_IDLE, 1: goal_id,
                                2: goal_type})
        s.respond(msg, {})

    # -- copy-entry confirm handshake ----------------------------------------

    async def h_enter_multi_copy_scene_confirm(self, s, msg) -> None:
        """enter_multi_copy_scene_confirm {id(0) goal, type1(1), reaminItem(2)}
        — the leader asks the whole team to ready. Every member receives
        ask_confirm_multi_copy_scene(602) with a fresh session id."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        team = db.get_team_by_member(row["id"])
        if team is None or team["leader"] != row["id"]:
            self._ack(s, msg, 1)
            return
        goal_id = str(msg.body.get(0, team["goal_id"]))
        goal_type = self._int(msg.body.get(1, 1), 1)
        session = db.create_team_copy_session(team["id"], goal_id, goal_type)
        self.server.team_copy_sessions[session] = {
            "team_id": team["id"], "goal_id": goal_id, "goal_type": goal_type,
        }
        members = db.list_team_members(team["id"])
        for r in members:
            cid = r["char_id"]
            self._push_to_char(cid, P.ASK_CONFIRM_MULTI_COPY_SCENE, {
                0: goal_id, 1: goal_type, 2: session,
            })
        self._ack(s, msg, 0)

    async def h_ret_ask_confirm_multi_copy_scene(self, s, msg) -> None:
        """ret_ask_confirm_multi_copy_scene {session(0), state(1)} — a
        member's ready (0) / cancel (1). When the whole team is ready the
        server starts the copy for every online member (same wave spawn the
        solo copy flow uses)."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        session = self._int(msg.body.get(0), -1)
        state = self._int(msg.body.get(1), 0)
        sess = self.server.team_copy_sessions.get(session)
        my_team = db.get_team_by_member(char_id)
        my_team_id = my_team["id"] if my_team is not None else None
        if sess is None or my_team_id is None or sess["team_id"] != my_team_id:
            s.respond(msg, {0: 1})
            return
        db.record_team_copy_ack(session, char_id, state)
        # notify_confirm_state (603) relays this member's verdict to the rest
        # of the team so every prep page flips that row's ready/refuse pic
        # (notify_confirm_state_handler sets IsReadyEnterCopy/IsRefuseEnterCopy
        # per characterId). Without it the leader's TeamPreparationRoot stays
        # blank until the copy itself starts.
        members = db.list_team_members(sess["team_id"])
        for r in members:
            self._push_to_char(r["char_id"], P.NOTIFY_CONFIRM_STATE,
                               {0: char_id, 1: state})
        acks = {a["char_id"]: a["state"]
                for a in db.list_team_copy_acks(session)}
        if len(acks) == len(members) and all(
                acks.get(r["char_id"], 1) == 0 for r in members):
            await self._start_team_copy(sess)
            db.delete_team_copy_session(session)
            self.server.team_copy_sessions.pop(session, None)
        s.respond(msg, {0: 0})

    async def _start_team_copy(self, sess: dict) -> None:
        """Enter every online member of the ready team into the copy scene,
        reusing the solo wave-spawn machinery (handlers_pvp.h_enter_copy_scene
        pushes NPC_CREATE + COUNT_DOWN). When the goal is an unknown copy id
        the server still sends a countdown so the prep panel closes."""
        goal_id = sess["goal_id"]
        try:
            copy_key = int(goal_id)
        except (TypeError, ValueError):
            copy_key = goal_id
        now = int(time.time())
        for r in self.server.db.list_team_members(sess["team_id"]):
            wp = self.server.world.get_player_anywhere(r["char_id"])
            if wp is None or wp.conn is None:
                continue
            conn = wp.conn
            cdef = economy.COPY_SCENES.get(copy_key)
            if cdef is not None:
                conn.copy_scene = {
                    "copy_id": copy_key, "wave": 0, "waves": cdef["waves"],
                    "reward": cdef["reward"], "npc_ids": [],
                }
                # Same scene handoff the solo copy uses: enter_copy_scene /
                # the multi-copy ready burst are one-way Sends, so the ONLY
                # way the client leaves the city for the copy scene is
                # enter_map(503) + main_player_create(504); npc_create /
                # count_down are buffered and land in the copy scene after it
                # loads. Remember the origin so leave_copy_scene can return.
                map_id = cdef.get("map_id") or str(copy_key)
                if map_id in GD.map_ids():
                    if not getattr(conn, "in_copy_scene", False):
                        conn.copy_return_map = wp.map_id
                        conn.copy_return_pos = dict(wp.pos) \
                            if isinstance(wp.pos, dict) else wp.pos
                    conn.in_copy_scene = True
                    wp.map_id = map_id
                    wp.line_index = 0
                    conn.pending_world_player = wp
                    conn.push(P.ENTER_MAP, {0: map_id, 1: 0,
                                            2: config.LINE_COUNT})
                    self._push_main_player_create(conn, wp)
                await self._push_copy_wave(conn)
                conn.push(P.COUNT_DOWN, {0: cdef["countdown"]})
                self._push_money_copy_reward(conn, cdef)
            else:
                conn.push(P.NOTIFY_COPY_START_INFO, {0: 0, 1: now + 30})
            log.info("team copy start for char %s goal %s",
                     r["char_id"], goal_id)