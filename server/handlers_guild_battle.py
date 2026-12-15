"""Guild battle — the weekly guild-vs-guild war, from the APK's real data.

The client's flow (tags from Protocol.cs; schedule from GuildBattleData
row 1501 in Data.bundle):

    req_guild_battle_info (285)    -> ret (662): next round time, signups
    set_guild_battle_member (289)  -> ret (666): leader picks the fighters
    req_guild_battle_member (288)  -> ret (665): the signed-up fighters
    guild_battle_guess (290)       -> ret (669): bet gold bars on a guild
    req_guild_battle_rank (287)    -> ret (663): guild score ranking
    req_guild_score_info (291)     -> ret (667): my guild's score/rank
    req_guild_battle_state (295)   -> ret (673): current round state
    enter_guild_battle (286)       -> ret (677): joins the battle scene
    server push: guild_battle_start (670) when the round opens,
    guild_battle_finish_info (668) with results when the round ends.

The schedule is the real one from the client data: three weekly rounds on
weekdays 5/6/7 (encoded weekday*10000 + seconds-of-day), 1800 s per battle,
10 fighters per guild, gold-bar betting that pays 2.5x on a correct guess.
Scores accumulate across the week; the winner is the guild with the most
kills in the round. Battles between the single live guild resolve as
win-by-default with score for participating.
"""

import logging
import time

from . import economy
from . import game_data
from . import protocol as P
from . import sproto
from . import world as W
from .session import Session

log = logging.getLogger("atg.handlers.guildbattle")

GD = game_data
GB = game_data.GUILD_BATTLE


def _week_index(now: int) -> int:
    """Monday-based week number for the schedule keys."""
    return int(now) // 604800


def _client_wday(now: int) -> int:
    """Client weekday 1..7 = Mon..Sun for a unix timestamp."""
    return ((int(now // 86400) + 3) % 7) + 1


def _current_round(now: int) -> int:
    """The round index (0..2) whose window contains `now`, else -1."""
    wday = _client_wday(now)
    secs = now % 86400
    for i, rnd in enumerate(GB["rounds"]):
        if (rnd["weekday"] == wday
                and rnd["start"] <= secs < rnd["start"] + GB["duration"]):
            return i
    return -1


def _next_round_time(now: int) -> int:
    """Unix timestamp of the next round window opening."""
    day0 = int(now // 86400)
    for delta in range(8):
        for rnd in GB["rounds"]:
            ts = (day0 + delta) * 86400 + rnd["start"]
            if ts > now and _client_wday(ts) == rnd["weekday"]:
                return ts
    return 0


class GuildBattleHandlersMixin:
    """Mixin added onto Handlers; uses self.server, self._require_guild."""

    # ------------------------------------------------------------------
    # info / state
    # ------------------------------------------------------------------
    def _battle_info_blob(self, s: Session, guild=None) -> bytes:
        """guild_battle_info object for req_guild_battle_info/state."""
        now = int(time.time())
        rnd = _current_round(now)
        state = 2 * max(0, rnd) + (1 if rnd >= 0 else 0)
        # real GuildBattleData row id (the client dereferences it via
        # GetGuildBattleDataById and null-guards everything else)
        rows = GD.guild_battle_rows()
        battle_id = str(rows[0].get("ID") or "1501") if rows else "1501"
        return P.encode_guild_battle_info(
            state, now + _next_round_time(now) if rnd >= 0 else now,
            battle_id=battle_id, guild_id=guild["id"] if guild else 0)

    def _err_battle_info(self, state: int) -> bytes:
        """ret_*_guild_battle_info's field 0 is a guild_battle_info OBJECT —
        an int error there made the client read a length-prefixed blob from
        an integer and desync. Send a real object with the error in state."""
        return P.encode_guild_battle_info(state, int(time.time()))

    async def h_req_guild_battle_info(self, s: Session, msg) -> None:
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.push(P.RET_GUILD_BATTLE_INFO, {0: self._err_battle_info(2)})
            return
        s.push(P.RET_GUILD_BATTLE_INFO, {0: self._battle_info_blob(s, g)})

    async def h_req_guild_battle_state(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.push(P.RET_GUILD_BATTLE_STATE, {0: self._err_battle_info(1)})
            return
        g = self.server.db.get_guild_by_member(row["id"])
        s.push(P.RET_GUILD_BATTLE_STATE, {0: self._battle_info_blob(s, g)})

    # ------------------------------------------------------------------
    # signup (leader/officer sets the fighter list)
    # ------------------------------------------------------------------
    async def h_set_guild_battle_member(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] not in (0, 1):
            s.respond(msg, {0: 2})   # only leader/officer
            return
        names = msg.body.get(0, [])
        if isinstance(names, str):
            names = [names]
        if isinstance(names, (bytes, bytearray)):
            names = [sproto.as_str(names)]
        if not isinstance(names, list):
            s.respond(msg, {0: 3})
            return
        if len(names) > GB["max_members"]:
            s.respond(msg, {0: 4})   # too many fighters
            return
        week = _week_index(int(time.time()))
        db.set_guild_battle_members(g["id"], week, [str(n) for n in names])
        # ret_set_guild_battle_member(666) {state}
        s.push(P.RET_SET_GUILD_BATTLE_MEMBER, {0: 0})

    async def h_req_guild_battle_member(self, s: Session, msg) -> None:
        row, g = self._require_guild(s)
        if row is None or g is None:
            # ret_guild_battle_member's field 0 is obj_list<guild_member_info>
            # — an int error makes read_obj_list() desync. Send an empty list.
            s.push(P.RET_GUILD_BATTLE_MEMBER,
                   {0: sproto.encode_object_array([])})
            return
        week = _week_index(int(time.time()))
        members = self.server.db.list_guild_battle_members(g["id"], week)
        # ret_guild_battle_member(665): obj_list<guild_member_info> — field 2
        # is the NAME (field 0 guildId, 9 job)
        s.push(P.RET_GUILD_BATTLE_MEMBER, {
            0: sproto.encode_object_array(
                P.encode_guild_member_info(g["id"], 0, m["name"], job=m["job"])
                for m in members)})

    # ------------------------------------------------------------------
    # betting (gold bars on which guild wins the round)
    # ------------------------------------------------------------------
    async def h_guild_battle_guess(self, s: Session, msg) -> None:
        """guild_battle_guess {guildId(int)} — the client sends ONLY the
        guild it votes for (GuildBattleGambleRoot.OnClickConfirmBtn); the bet
        amount is the fixed GuildBattleData GuessCost and no amount rides the
        wire. Replies with ret_guild_battle_guess {guildId}."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        guild_id = self._int(msg.body.get(0))
        guild = db.get_guild(guild_id) if guild_id else None
        if guild is None:
            s.respond(msg, {0: 2})   # unknown guild
            return
        amount = game_data.GUILD_BATTLE["guess_amount"]
        # GuessID/PGuessCost money item -> currency (1001 cash, 1002 gold
        # bar, 1003 diamond, 1004 contribute); 1002 is the configured stake
        cost_item = game_data.GUILD_BATTLE.get("guess_item", 1002)
        currency = {1001: economy.CURRENCY_CASH,
                    1002: economy.CURRENCY_INGOT,
                    1003: economy.CURRENCY_DIAMOND,
                    1004: economy.CURRENCY_CONTRIBUTE}.get(cost_item,
                                                           economy.CURRENCY_CASH)
        if amount <= 0 or amount > db.get_currency(row["id"], currency):
            s.respond(msg, {0: 3})   # insufficient stake
            return
        week = _week_index(int(time.time()))
        db.set_guild_battle_guess(row["id"], week, guild["name"], amount)
        db.add_currency(row["id"], currency, -amount)
        # ret_guild_battle_guess(669) {guildId}
        s.push(P.RET_GUILD_BATTLE_GUESS, {0: guild_id})

    async def h_req_guild_battle_guess(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        week = _week_index(int(time.time()))
        guess = self.server.db.get_guild_battle_guess(row["id"], week)
        s.respond(msg, {0: guess["guild"] if guess else "",
                        1: guess["amount"] if guess else 0})

    # ------------------------------------------------------------------
    # ranking / scores
    # ------------------------------------------------------------------
    async def h_req_guild_battle_rank(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            # ret_guild_battle_rank's field 0 is obj_list<guild_info> — an
            # int error makes read_obj_list() desync. Send an empty list.
            s.push(P.RET_GUILD_BATTLE_RANK,
                   {0: sproto.encode_object_array([])})
            return
        week = _week_index(int(time.time()))
        ranked = db.top_guild_battle_scores(week)
        blobs = []
        for r in ranked:
            g = db.get_guild(r["guild_id"])
            if g is None:
                continue
            # ret_guild_battle_rank(663): obj_list<guild_info>; the item row
            # reads guildName(1)/guildChiefName(2)/guildLevel(6)/guildCombo(8)
            blobs.append(P.encode_guild_info(
                r["guild_id"], g["name"], g["leader"],
                level=g["level"], combo=r["score"], icon=g["icon"] or 0))
        s.push(P.RET_GUILD_BATTLE_RANK,
               {0: sproto.encode_object_array(blobs)})

    async def h_req_guild_score_info(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            # ret_guild_score_info's field 0 is a guild_battle_score_info
            # OBJECT — an int would desync the client reader. Send empty.
            s.push(P.RET_GUILD_SCORE_INFO,
                   {0: P.encode_guild_battle_score_info([])})
            return
        week = _week_index(int(time.time()))
        score = db.get_guild_battle_score(g["id"], week)
        others = [r for r in db.top_guild_battle_scores(week)
                  if r["guild_id"] != g["id"]]
        other = (db.get_guild(others[0]["guild_id"]) if others else None)
        rank = next((i + 1 for i, r in
                     enumerate(db.top_guild_battle_scores(week))
                     if r["guild_id"] == g["id"]), 0)
        items = [P.encode_guild_battle_item_info(
            g["id"], g["name"], g["id"], g["name"], score=score)]
        # ret_guild_score_info(667): guild_battle_score_info object
        s.push(P.RET_GUILD_SCORE_INFO, {
            0: P.encode_guild_battle_score_info(
                items, score1=score,
                score2=others[0]["score"] if others else 0,
                guild_name1=g["name"],
                guild_name2=other["name"] if other else "",
                win=0, icon1=g["icon"] or 0,
                icon2=other["icon"] if other else 0)})

    # ------------------------------------------------------------------
    # entering the battle
    # ------------------------------------------------------------------
    async def h_enter_guild_battle(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        now = int(time.time())
        rnd = _current_round(now)
        if rnd < 0:
            s.respond(msg, {0: 2})   # no battle running
            return
        week = _week_index(now)
        # score for joining the war: 100 per entry, only once per round
        key = "gb_%d_%d" % (week, rnd)
        if not db.get_flag(row["id"], key):
            db.set_flag(row["id"], key, 1)
            db.add_guild_battle_score(g["id"], week, 100)
        # ret_enter_guild_battle(677) {state}; closes the client wait box
        s.push(P.RET_ENTER_GUILD_BATTLE, {0: 0})
        # broadcast the battle-open push to the guild. The client's
        # guild_battle_start.request carries NO fields; the handler just calls
        # GuildBattleSceneManager.OpenControl(), so the push stays empty.
        for m in db.list_guild_members(g["id"]):
            other = self.server.world.get_player_anywhere(m["char_id"])
            if other is not None:
                other.conn.push(P.GUILD_BATTLE_START, {})
        log.info("char %s entered guild battle round %d (guild %s)",
                 row["name"], rnd, g["name"])

    # ------------------------------------------------------------------
    # guild city map (request_guild_map_info 319 -> ret 689)
    # ------------------------------------------------------------------
    # NewMapUIRootLogic opens the WorldMapRoot, opens wait box 319 and sends
    # request_guild_map_info; the wait box closes on the 689 push. The push
    # carries one guild_map_info {id, guildId, guildName, guildIcon,
    # requireState, state} per GuildCaptureData node (read_map keyed by id).
    # GuildCityItemLogic renders: state==1 captured (enter button),
    # guildId==my guild && requireState 1/2 = reward claimable/claimed.
    def _guild_map_blobs(self, s: Session) -> list:
        db = self.server.db
        now_owned = {}
        for cap in db.list_guild_capture():
            now_owned[cap["map_id"]] = cap
        blobs = []
        for row in GD.guild_capture_rows():
            mid = str(row.get("ID") or "")
            cap = now_owned.get(mid)
            blobs.append(P._enc.encode_object({
                0: mid,
                1: cap["guild_id"] if cap else 0,
                2: cap["guild_name"] if cap else "",
                3: cap["guild_icon"] if cap else 0,
                4: cap["require_state"] if cap else 0,
                # 1 = capturable (unowned node), 2 = owned — the client's
                # GuildCityItemLogic shows the OKCancelBox (-> 322) only for
                # state 1 and the claim button only for the owning guild's
                # state-2 node. An owned node also stays 2 (no re-capture).
                5: 2 if (cap and cap["guild_id"]) else 1,
            }))
        return blobs

    async def h_request_guild_map_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        s.push(P.RET_REQUEST_GUILD_MAP_INFO, {
            0: sproto.encode_object_array(self._guild_map_blobs(s))})
        s.respond(msg, {})

    # guild city reward claim (request_guild_map_reward 320 -> ret 690)
    # GuildCityItemLogic.OnClickBtn sends the request when its own guild
    # captured the node and requireState==1; the server grants the node's
    # ShowRewardID (ShowRewardData) to the claiming character and flips the
    # node to requireState 2. GuildCityRootLogic.UpdateCityItemInfo applies
    # {id, state} back to the matching list row.
    async def h_request_guild_map_reward(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        mid = str(msg.body.get(0) or "")
        if row is None or g is None or not mid:
            s.respond(msg, {})
            return
        cap = db.guild_capture(mid)
        if cap is None or cap["guild_id"] != g["id"]:
            s.respond(msg, {})            # not your guild's node -> no-op
            return
        if cap["require_state"] != 1:
            s.respond(msg, {})
            return
        cdata = GD.guild_capture_by_id(mid)
        reward_id = cdata.get("ShowRewardID") or ""
        items = GD.show_reward_items(reward_id)
        self._grant_reward_items(row["id"], items)
        self._sync_backpack(s, row["id"])
        if items:
            s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(items))
        db.set_guild_capture(mid, g["id"], cap["guild_name"],
                             cap["guild_icon"], require_state=2)
        s.push(P.RET_GUILD_MAP_REWARD, {0: mid, 1: 2})
        log.info("guild %s claimed reward for node %s", g["name"], mid)
        s.respond(msg, {})

    # guild city damage ranking (request_guild_map_domine_top 318 -> ret 688)
    # FunctionBtnRootLogic opens CityDamageRoot with the current map's node id
    # and the 688 push closes its wait box. Both lists come back empty until
    # a city-capture fight runs; my_rank/-damage -1/0 (the client only shows
    # the tabs when Has* is set).
    async def h_request_guild_map_domine_top(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        s.push(P.RET_GUILD_MAP_DOMINE_TOP, {
            0: b"", 1: b"", 2: -1, 3: 0, 4: -1, 5: 0})
        s.respond(msg, {})

    # ------------------------------------------------------------------
    # city domination (request_domin_info 310 -> ret 684)
    # ------------------------------------------------------------------
    # NewActivityUIRootLogic opens DominPageRoot + wait box 310 and sends
    # request_domin_info; ret_domin_info(684) carries domin_infos (map keyed
    # by building id) plus the dominating characters (map keyed by id).
    # DominInfoRootLogic renders each row with state 0 = unowned (attack
    # button), state 1 = owned (collect/grab routes).
    @staticmethod
    def _building_income(dom_row: dict, which: int, state: dict) -> tuple:
        """(accrued resource units, item id, speed s/unit, price, price type)
        for a DominData building's resource 0/1, counting only what has
        accumulated since res_time. Mirrors the client's DominInfoRootLogic
        UpdatePercentLabel math (res_count + (now-res_time)/Speed)."""
        now = int(time.time())
        total = int(dom_row.get("Total1" if which == 0 else "Total2") or 0)
        speed = int(dom_row.get("Speed1" if which == 0 else "Speed2") or 1)
        res_time = state["res_time%d" % (which + 1)] if state else now
        res_count = state["res_count%d" % (which + 1)] if state else 0
        accrued = res_count
        if state and state["state"]:
            accrued += max(0, (now - res_time) // speed)
        accrued = min(accrued, total)
        item_id = int(dom_row.get(
            "Resources1" if which == 0 else "Resources2") or 0)
        price = int(dom_row.get("Price1" if which == 0 else "Price2") or 0)
        price_type = int(dom_row.get(
            "PriceType1" if which == 0 else "PriceType2") or 0)
        return accrued, item_id, speed, price, price_type

    def _domin_blobs(self) -> list:
        db = self.server.db
        states = {d["id"]: d for d in db.list_dominium()}
        now = int(time.time())
        blobs = []
        for row in GD.domin_rows():
            did = int(row.get("ID") or 0)
            d = states.get(did)
            owned = bool(d and d["state"])
            total1 = int(row.get("Total1") or 0)
            total2 = int(row.get("Total2") or 0)
            speed1 = int(row.get("Speed1") or 1)
            speed2 = int(row.get("Speed2") or 1)
            if owned:
                t1 = d["res_time1"] or now
                t2 = d["res_time2"] or now
                r1 = min(d["res_count1"] +
                         max(0, (now - t1) // speed1), total1)
                r2 = min(d["res_count2"] +
                         max(0, (now - t2) // speed2), total2)
            else:
                r1 = r2 = 0
                t1 = t2 = 0
            blobs.append(P._enc.encode_object({
                0: str(did),
                1: int(row.get("DominantMax") or 0),   # building control value
                2: d["donmin_time"] if owned else 0,
                3: d["end_time"] if owned else 0,
                4: t1,
                5: d["res_count1"] if owned else 0,
                6: t2,
                7: d["res_count2"] if owned else 0,
                8: 1 if owned else 0,
                9: d["server_id"] if owned else 0,
                10: 0,
                11: t1 + max(0, total1 - r1) * speed1 if owned else 0,
                12: t2 + max(0, total2 - r2) * speed2 if owned else 0,
            }))
        return blobs

    async def h_request_domin_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        s.push(P.RET_DOMIN_INFO, {
            0: sproto.encode_object_array(self._domin_blobs()),
            1: b""})
        s.respond(msg, {})

    # ------------------------------------------------------------------
    # guild activity panel (request_guild_boss 195 -> ret 599)
    # ------------------------------------------------------------------
    # GuildActivityRootLogic.RefershBossInfo renders: the guild-boss row(s)
    # (guild_boss map; state 1 marks the currently-open boss, all 0 when no
    # boss is running), the optional guild battle / guild dance / guild city
    # lines (each only when its field is present), and `level` (the player's
    # guild level; the client forces it to 0 without a guild).
    def _guild_boss_blobs(self) -> list:
        blobs = []
        for row in GD.guild_boss_rows():
            bid = str(row.get("ID") or "")
            start = int(row.get("StartTime") or 0)
            dur = int(row.get("DurationTime") or 0)
            now = int(time.time())
            secs = now % 86400
            open_state = 1 if start <= secs < start + dur else 0
            blobs.append(P._enc.encode_object({
                0: bid, 1: open_state, 2: 0, 3: 0, 4: b""}))
        return blobs

    async def h_request_guild_boss(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None:
            s.respond(msg, {})
            return
        # guild_battle_info (field 1) is omitted until a guild enters a
        # weekly battle round; the client only adds that line when present.
        # field 3 = the guild's dance_state_info (selected slot + window state),
        # consumed by GuildActivityRootLogic's guild-dance line.
        s.push(P.RET_REQUEST_GUILD_BOSS, {
            0: sproto.encode_object_array(self._guild_boss_blobs()),
            2: int(g["level"]) if g else 0,
            3: self._guild_dance_blob(g) if g else self._dance_state_blob(
                "103", 0, 0, 0, 0,
                int((GD.city_dance_by_id("103") or {})
                    .get("DurationTime") or 1800)),
            4: sproto.encode_object_array(self._guild_map_blobs(s)),
        })
        s.respond(msg, {})

    # guild boss sub-panel (open_guild_boss 233 -> ret 628)
    # GuildActivityRootLogic.OnClickOpenBtn sends {id: guild_boss id} and
    # opens a wait box; the 628 push {ok, guild_boss} closes it and feeds
    # refershOpenBtn. The guild_boss element carries id/state/time/curNum and
    # sort_item (the boss damage ranking, empty until a fight runs).
    async def h_open_guild_boss(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        bid = str(msg.body.get(0) or "")
        bdef = GD.guild_boss_by_id(bid)
        start = int(bdef.get("StartTime") or 0) if bdef else 0
        dur = int(bdef.get("DurationTime") or 0) if bdef else 0
        secs = int(time.time()) % 86400
        open_state = 1 if bdef and start <= secs < start + dur else 0
        s.push(P.RET_OPEN_GUILD_BOSS, {
            0: bool(bdef),
            1: P._enc.encode_object({
                0: bid, 1: open_state, 2: 0, 3: 0, 4: b""}) if bdef else b"",
        })
        s.respond(msg, {})

    # domin resource collection (require_domin_rewards 312)
    # DominInfoRootLogic.OnClickReward1Btn/2Btn sends {id, index 0/1, cost} —
    # index picks the resource half, cost means "pay the remaining top-up fee".
    # The server is authoritative: it re-counts the accrued resource from the
    # dominium row, charges the buy-out fee when cost is set (PriceN >> 10000
    # on the remaining amount), grants the resource and resets the counter.
    async def h_require_domin_rewards(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        did = str(msg.body.get(0) or "")
        which = 0 if self._int(msg.body.get(1), 0) == 0 else 1
        cost = bool(msg.body.get(2))
        if row is None or g is None or not did:
            s.respond(msg, {})
            return
        try:
            dom_id = int(did)
        except (TypeError, ValueError):
            s.respond(msg, {})
            return
        drow = GD.domin_by_id(did)
        state = db.dominium(dom_id)
        if not drow or state is None or not state["state"]:
            s.respond(msg, {})            # not owned -> nothing to collect
            return
        if state["guild_id"] != g["id"]:
            s.respond(msg, {})            # only the owning guild collects
            return
        accrued, item_id, _speed, price, price_type = \
            self._building_income(drow, which, state)
        if cost:
            # Buy-out (DominInfoRootLogic.OnClickReward1Btn/2Btn): the client
            # shows the FULL Total as the reward and charges the fee for the
            # missing remainder, so a paid top-up grants the whole lot, not
            # just what had accrued so far.
            total = int(drow.get("Total1" if which == 0 else "Total2") or 0)
            missing = max(0, total - accrued)
            fee = (missing * price + 9999) // 10000
            currency = GD.currency_item_currency(price_type)
            if currency is not None and fee > 0:
                if db.get_currency(row["id"], currency) < fee:
                    s.respond(msg, {})
                    return
                db.add_currency(row["id"], currency, -fee)
                accrued = total
        if accrued > 0:
            self._grant_reward_items(row["id"], [(item_id, accrued)])
        self._sync_backpack(s, row["id"])
        if accrued > 0:
            s.push(P.SHOW_REWARD_ITEMS_TIPS,
                   P.encode_reward_tips([(item_id, accrued)]))
        now = int(time.time())
        if which == 0:
            db.set_dominium(dom_id, state["state"], state["guild_id"],
                            state["guild_name"], state["server_id"],
                            state["donmin_time"], state["end_time"],
                            res_count1=0)
        else:
            db.set_dominium(dom_id, state["state"], state["guild_id"],
                            state["guild_name"], state["server_id"],
                            state["donmin_time"], state["end_time"],
                            res_count1=state["res_count1"],
                            res_count2=0)
        self._broadcast_domin(now)
        log.info("char %s collected %s x%d from dominium %s%s",
                 row["name"], item_id, accrued, did,
                 " (buyout)" if cost else "")
        s.respond(msg, {})

    def _broadcast_domin(self, now: int) -> None:
        """Re-push ret_domin_info to players on the accept map (map 11) so an
        open DominPageRoot refreshes after a collection."""
        blobs = sproto.encode_object_array(self._domin_blobs())
        for wp in list(self.server.world.maps.get(
                economy.MAIN_CITY_MAP, {}).values()):
            wp.conn.push(P.RET_DOMIN_INFO, {0: blobs, 1: b""})

    # guild scene entries (fire-and-forget; the dev server replies with the
    # in-map npc spawn + countdown the moment the fight begins).
    async def h_enter_guild_boss_scene(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        bid = str(msg.body.get(0) or "")
        bdef = GD.guild_boss_by_id(bid)
        if not bdef:
            s.respond(msg, {})
            return
        npcdata = bdef.get("BossID") or "900101"
        kind = int(npcdata)
        level = int(GD.npc_row(npcdata).get("Lv") or 30)
        guard = self._spawn_guard_npc(s, kind, level)
        # seed the boss's damage board (polled via
        # request_battle_info/ret_battle_info every 2 s while in the scene)
        s.battle_key = ("guildboss", bid)
        s.battle_targets = {guard.npc_id}   # guard kills credit the board
        self.server.battle.enter(
            "guildboss", bid, row["id"], row["name"],
            end_time=int(time.time()) + int(bdef.get("WaitTime") or 10))
        s.push(P.COUNT_DOWN, {0: int(bdef.get("WaitTime") or 10)})
        log.info("char %s opened guild boss %s", row["name"], bid)
        s.respond(msg, {})

    async def h_enter_domin_pk_scene(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        did = str(msg.body.get(0) or "")
        drow = GD.domin_by_id(did)
        if not drow:
            s.respond(msg, {})
            return
        # guard: the building is held by NPC fighters until a guild takes it.
        # The killer's own guild captures the building when the guard dies
        # (DominInfoRootLogic.OnClickChallengeBtn only fires on unowned rows);
        # register it with the battle board + battle_key so the guard-kill
        # resolves the capture exactly like the guild-city guard does.
        guard = self._spawn_guard_npc(
            s, 3, int(drow.get("LevelMin") or 1) + 20)
        s.battle_key = ("domin", did)
        s.battle_targets = {guard.npc_id}
        self.server.battle.enter(
            "domin", did, row["id"], row["name"],
            end_time=int(time.time()) + 600)
        s.push(P.COUNT_DOWN, {0: 600})
        log.info("char %s opened domin PK of building %s (guard %s)",
                 row["name"], did, guard.npc_id)
        s.respond(msg, {})

    async def h_enter_guild_city_scene(self, s: Session, msg) -> None:
        """Start the capture fight for an unowned city node.

        GuildCityItemLogic.OnClickBtn sends this (id = GuildCaptureData.ID)
        when the node is in capture state; the request has NO response class,
        so the server answers the moment the fight begins — spawn the node's
        real defending NpcData guard on the player's map, seed the damage
        board and start the countdown, exactly like the guild-boss scene.

        A capture resolves when the guard dies: the killing player's guild
        takes the node with require_state 1, so its members claim the node's
        ShowRewardID via request_guild_map_reward. The original event window
        (GuildCaptureData Week/StartTime/DurationTime) and its end-of-window
        top-5 ranking drops (Rank1..5 DropID) are NOT replicated — kill-based
        capture is the documented reconstruction; the streamed city-map switch
        is likewise not attempted (staying on the current map like the
        guild-boss guard spawn).
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        mid = str(msg.body.get(0) or "")
        cdef = GD.guild_capture_by_id(mid)
        if not cdef:
            log.info("char %s entered unknown guild city %s",
                     row["name"], mid)
            s.respond(msg, {})
            return
        cap = self.server.db.guild_capture(mid)
        if cap is not None and cap["guild_id"]:
            # owned nodes are not re-capturable in this model
            log.info("char %s entered owned guild city %s (%s)",
                     row["name"], mid, cap["guild_name"])
            s.respond(msg, {})
            return
        npcdata = cdef.get("NpcID") or "1001001"
        kind_def = economy.npc_kind_for_row(npcdata)  # registers WorldNpc kind
        kind = int(npcdata)
        level = int(kind_def["level"])
        guard = self._spawn_guard_npc(s, kind, level)
        s.battle_key = ("guildcap", mid)
        s.battle_targets = {guard.npc_id}   # guard kills credit the board
        duration = int(cdef.get("DurationTime") or 1800)
        self.server.battle.enter(
            "guildcap", mid, row["id"], row["name"],
            end_time=int(time.time()) + duration)
        s.push(P.COUNT_DOWN, {0: duration})
        log.info("char %s opened guild city capture %s (guard %s)",
                 row["name"], mid, npcdata)
        s.respond(msg, {})

    def _resolve_guild_capture(self, s: Session, wp, npc) -> None:
        """Grant the capture node to the killing player's guild."""
        db = self.server.db
        mid = s.battle_key[1]
        g = db.get_guild_by_member(wp.char_id)
        if g is None:
            # a guildless player cannot hold a city — respawn the guard
            db.set_guild_capture(mid, 0, "", 0)
            self.server.world.respawn_npc(npc)
            return
        db.set_guild_capture(mid, g["id"], g["name"],
                             g["icon"] or 0, require_state=1)
        log.info("guild %s captured guild city %s (by char %d)",
                 g["name"], mid, wp.char_id)
        self._broadcast_capture(s)

    def _resolve_domin_capture(self, s: Session, wp, npc) -> None:
        """A domin guard died -> the killer's guild takes the building.

        Shown as the capture fight in DominSceneManager (a zombie-player
        protects the building until it dies); only unowned rows can be
        challenged (DominInfoRootLogic.OnClickChallengeBtn). The win is
        broadcast through the ret_domin_info push so an open DominPageRoot
        flips the row to owned; the sample_activity_result(685) win frame is
        also pushed for the killer's session (the client shows YouWinRoot /
        marks the row state when its current map is a DOMIN_MAP).
        """
        db = self.server.db
        did = s.battle_key[1]
        try:
            dom_id = int(did)
        except (TypeError, ValueError):
            return
        drow = GD.domin_by_id(did)
        if not drow:
            return
        g = db.get_guild_by_member(wp.char_id)
        if g is None:
            # a guildless player cannot hold a building — respawn the guard
            db.set_dominium(dom_id, 0, 0, "", 0)
            self.server.world.respawn_npc(npc)
            return
        now = int(time.time())
        db.set_dominium(dom_id, 1, g["id"], g["name"], wp.char_id,
                        donmin_time=now, end_time=now)
        s.push(P.SAMPLE_ACTIVITY_RESULT, {0: True, 1: 4, 2: did})
        self._broadcast_domin(now)
        log.info("guild %s captured domin building %s (by char %d)",
                 g["name"], did, wp.char_id)

    def _broadcast_capture(self, s: Session) -> None:
        """Re-push ret_request_guild_map_info so open city panels refresh."""
        blobs = sproto.encode_object_array(self._guild_map_blobs(s))
        for wp in list(self.server.world.maps.get(
                economy.MAIN_CITY_MAP, {}).values()):
            wp.conn.push(P.RET_REQUEST_GUILD_MAP_INFO, {0: blobs})

    async def h_update_guild_dance_time(self, s: Session, msg) -> None:
        """Guild chief picks a dance slot (GuildActivityRootLogic
        OnClickConfirmBtn sends {index: 1-based}). Persist it and push a
        refreshed ret_request_guild_boss so the open panel updates its line.
        Guarded against a mid-window slot switch (OnClickChangeTimeBtn does
        the same checks client-side; the server enforces them too)."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or int(me["job"]) != 0:
            log.info("char %s non-chief guild dance time change denied",
                     row["name"])
            s.respond(msg, {})
            return
        idx = int(msg.body.get(0) or 0)
        danc = GD.city_dance_by_id("103") or {}
        times = game_data.city_dance_start_times(danc)
        if not times or not (0 < idx <= len(times)):
            s.respond(msg, {})
            return
        now = int(time.time())
        if (now % 86400) in range(times[idx - 1],
                                  times[idx - 1]
                                  + int(danc.get("DurationTime") or 1800)):
            # a dance is running in the selected slot (RefreshTimeStart >0 on
            # the slot being changed) — block the swap
            s.respond(msg, {})
            return
        db.set_guild_dance_index(g["id"], idx)
        log.info("char %s set guild %s dance time slot %d",
                 row["name"], g["name"], idx)
        s.push(P.RET_REQUEST_GUILD_BOSS, {
            0: sproto.encode_object_array(self._guild_boss_blobs()),
            2: int(g["level"]) or 0,
            3: self._guild_dance_blob(g),
            4: sproto.encode_object_array(self._guild_map_blobs(s)),
        })
        s.respond(msg, {})

    def _spawn_guard_npc(self, s: Session, kind: int, level: int) -> W.WorldNpc:
        """Push an npc_create for a fight guardian on the player's map."""
        wp = s.world_player
        pos = {"x": (wp.pos["x"] + 200 if wp else 400), "y": 0,
               "z": (wp.pos["z"] + 200 if wp else 400), "o": 0}
        npc = W.WorldNpc(kind, wp.map_id if wp else economy.MAIN_CITY_MAP,
                         pos)
        npc.level = level
        npc.max_hp = int(npc.max_hp * (1 + level / 10.0))
        npc.hp = npc.max_hp
        self.server.world.npcs.setdefault(npc.map_id, {})[npc.npc_id] = npc
        s.push(P.NPC_CREATE, {0: npc.blob()})
        return npc

    # ------------------------------------------------------------------
    # round resolution (the missing guild_battle_finish_info(668) push)
    # ------------------------------------------------------------------
    def settle_guild_battle_if_due(self, now: int = None) -> None:
        """Sweep the guild-battle schedule and resolve every round whose
        window has ended but has not been settled yet (per week + round):
        pays the guess_win prize to correct bets, awards the top-3 rank
        medals to those guilds' members, and pushes guild_battle_finish_info
        (668) to online members of every guild that took part. Called on a
        timer from the server main loop."""
        if now is None:
            now = int(time.time())
        day0 = now // 86400
        for r in range(len(GB["rounds"])):
            # the round's most recent window (start/end) in the past 8 days
            for delta in range(8):
                day = day0 - delta
                wday = _client_wday(day * 86400)
                if wday == GB["rounds"][r]["weekday"]:
                    start = day * 86400 + GB["rounds"][r]["start"]
                    end = start + GB["duration"]
                    break
            else:
                continue
            if now < end:
                continue
            week = _week_index(start)
            key = "gb_settled_%d_%d" % (week, r)
            if self.server.db.get_sys_flag(key):
                continue
            self._settle_guild_battle_round(week, r, start, end)
            self.server.db.set_sys_flag(key)

    def _settle_guild_battle_round(self, week: int, r: int,
                                   start: int, end: int) -> None:
        db = self.server.db
        ranked = db.top_guild_battle_scores(week)
        winner = ranked[0] if ranked else None
        # 1) pay the correct bets (gold bars, GuildBattleData.GuessSucess)
        payout = int(GB.get("guess_win") or 0)
        pay_item = int(GB.get("guess_item") or 1002)
        currency = {1001: economy.CURRENCY_CASH, 1002: economy.CURRENCY_INGOT,
                    1003: economy.CURRENCY_DIAMOND,
                    1004: economy.CURRENCY_CONTRIBUTE}.get(
                        pay_item, economy.CURRENCY_CASH)
        paid = 0
        for bet in db.list_unsettled_guild_battle_guesses(week):
            won = bool(winner and bet["guild"] == winner["name"])
            if won and payout > 0:
                db.add_currency(bet["char_id"], currency, payout)
                paid += 1
            db.settle_guild_battle_guess(bet["char_id"], week)
        # 2) top-3 rank medals (GuildBattleData FirstDropID/Second/Third).
        # The medal ids (37001..) are NOT ItemData rows — the client cannot
        # render them as backpack items (RewardItem.UpdateItem dereferences a
        # real row), so they are recorded in a persistent per-character medal
        # ledger instead of the bag.
        rewards = GB.get("rewards") or {}
        for idx, g in enumerate(ranked[:3]):
            medal = rewards.get(idx + 1)
            if not medal:
                continue
            for m in db.list_guild_members(g["guild_id"]):
                key = "gb_medal_%s" % medal
                db.set_progress(m["char_id"], key,
                                int(db.get_progress(m["char_id"], key)) + 1)
        # 3) finish-info push to online members of every guild on the board
        items = [P.encode_guild_battle_item_info(
            g["guild_id"], g["name"], g["guild_id"], g["name"],
            score=g["score"]) for g in ranked]
        icons = {}
        for g in ranked[:2]:
            rec = db.get_guild(g["guild_id"])
            icons[g["guild_id"]] = rec["icon"] if rec else 0
        body = P.encode_guild_battle_score_info(
            items, score1=ranked[0]["score"] if ranked else 0,
            score2=ranked[1]["score"] if len(ranked) > 1 else 0,
            guild_name1=ranked[0]["name"] if ranked else "",
            guild_name2=ranked[1]["name"] if len(ranked) > 1 else "",
            win=1, icon1=icons.get(ranked[0]["guild_id"], 0) if ranked else 0,
            icon2=icons.get(ranked[1]["guild_id"], 0)
            if len(ranked) > 1 else 0)
        for g in ranked:
            for m in db.list_guild_members(g["guild_id"]):
                other = self.server.world.get_player_anywhere(m["char_id"])
                if other is not None:
                    other.conn.push(P.GUILD_BATTLE_FINISH_INFO, {0: body})
        # champion-guild broadcast: the client's notice_guild_battle_rank(676)
        # handler sets PlayerCommonData.ChampionGuildId and refreshes the guild
        # crest on every player's frame (RefreshPlayerGuildPic), so ALL online
        # players (not just guild members) must learn the new champion.
        if winner is not None:
            self.server.world.broadcast_all(P.NOTICE_GUILD_BATTLE_RANK,
                                            {0: winner["guild_id"]})
        log.info("guild battle round %s of week %s resolved: winner=%s "
                 "bets paid=%d guilds on board=%d",
                 r, week, winner["name"] if winner else "-", paid,
                 len(ranked))
