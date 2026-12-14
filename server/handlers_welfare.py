"""Welfare panels: daily active tasks, daily preferred buy, invest.

Implemented from the decompiled client flow (tags from analysis/Protocol.cs):

- Daily active (日环/active): request_daily_active(261) -> the server pushes
  ret_request_daily_active(649) {0: map<ID, daily_active{ID,count,Type}>, 1:
  map<ID, daily_reward{ID,state}>, 2: score}. Claiming a score tier sends
  require_daily_active_reward(265) {ID}; the server grants the
  DailyActiveRewardData row and re-pushes 649 (the client wait box is closed
  by the push, not by an RPC reply). Task progress is day-scoped and bumps on
  the gameplay events a DAILY_ACTIVE_TYPE maps to (GameDefine.cs):
  EQUIP_UPGRADE(8) / REFINE_UPGRADE(9) / SKILL_UPGRADE(10) / TOWER_COPY(5) /
  SURVIVE(18) / RANK_PVP(7).

- Daily buy (每日特惠): request_daily_buy(258) -> ret_request_daily_buy(646)
  {0: map<ID, daily_buy{ID,state}>}. Rows are IAP bundles (ProductId); the
  server reports every DailyBuyData row as available (state 0). Purchasing
  happens through the platform IAP channel, which this revival server cannot
  verify, so the buy side is intentionally not wired.

- Invest (投资): request_invest_pack(257) -> ret_request_invest_pack(645)
  {0: map<ID, invest_pack{ID,state}>}; buying one pack sends
  buy_invest_pack(271) {ID} (diamond cost from InvestData PriceCost/PriceType)
  and the server pushes ret_buy_invest_pack(655); each new day the pack's
  return becomes claimable (state 1) and require_invest_reward(263) {ID}
  grants ItemID1 x ItemCount1 until INVEST_RETURN_DAYS claims complete the
  pack (state 2). The per-day return count is a documented reconstruction:
  the client table carries no duration, so the server assumes 7 returns per
  pack.
"""

import logging
import time

from . import economy
from . import game_data as GD
from . import protocol as P
from . import sproto
from .session import Session

log = logging.getLogger("atg.handlers.welfare")


def _split_start_times(row: dict) -> list:
    return GD.city_dance_start_times(row)


# Number of daily returns each invest pack pays out before it completes.
INVEST_RETURN_DAYS = 7


class WelfareHandlersMixin:
    """Mixin added onto Handlers; uses self.server, self._require_char,
    self._day_index, self._grant_reward_items."""

    _DA_DAY_FMT = "%Y-%m-%d"

    # -- daily active (261/649, 265) ------------------------------------
    def _da_ledger(self, char_id: int) -> tuple:
        """(day, ledger) for the daily-active panel.

        ledger = {"counts": {task_ID: progress}, "rewards": {reward_ID: 0/1/2},
                  "score": earned score}. Day-scoped: a stale stored day
        resets counts/score so each day starts a fresh task list.
        """
        from datetime import datetime, timezone
        db = self.server.db
        day = datetime.now(timezone.utc).strftime(self._DA_DAY_FMT)
        wf = db.get_char_data(char_id).get("welfare") or {}
        ld = wf.get("daily_active")
        if not ld or ld.get("day") != day:
            ld = {"day": day, "counts": {}, "rewards": {}, "score": 0}
        return day, dict(ld)

    def _save_da_ledger(self, char_id: int, day: str, ledger: dict) -> None:
        db = self.server.db
        data = db.get_char_data(char_id)
        wf = data.setdefault("welfare", {})
        wf["daily_active"] = ledger
        db.set_char_data(char_id, data)

    def _bump_daily_active(self, char_id: int, active_type: int,
                           amount: int = 1) -> None:
        """Increment the daily-active task matching `active_type`."""
        db = self.server.db
        day, ledger = self._da_ledger(char_id)
        counts = ledger["counts"]
        changed = False
        for r in GD.daily_active_rows():
            if int(r.get("Type") or 0) == active_type:
                tid = str(r.get("ID"))
                counts[tid] = int(counts.get(tid, 0)) + amount
                changed = True
        if changed:
            ledger["counts"] = counts
            ledger["score"] = self._da_score(counts)
            self._save_da_ledger(char_id, day, ledger)

    def _da_score(self, counts: dict) -> int:
        score = 0
        for r in GD.daily_active_rows():
            tid = str(r.get("ID"))
            if int(counts.get(tid, 0)) >= int(r.get("Count") or 0):
                score += int(r.get("Score") or 0)
        return score

    def _da_blobs(self, char_id: int) -> tuple:
        """([daily_active blobs], [daily_reward blobs], score)."""
        db = self.server.db
        row = db.get_character(char_id)
        level = int(row["level"]) if row else 1
        _, ledger = self._da_ledger(char_id)
        counts, rewards, score = ledger["counts"], ledger["rewards"], ledger["score"]
        active = [
            P._enc.encode_object({
                0: str(r.get("ID")),
                1: int(counts.get(str(r.get("ID")), 0)),
                2: int(r.get("Type") or 0),
            })
            for r in GD.daily_active_rows()
        ]
        rew = []
        for r in GD.daily_active_reward_rows():
            rid = str(r.get("ID"))
            lvmin = int(r.get("LvMin") or 0) or 0
            lvmax = int(r.get("LvMax") or 0) or 0
            threshold = int(r.get("Score") or 0)
            claimed = int(rewards.get(rid, 0))
            if claimed:
                state = 2
            elif lvmin <= level <= lvmax and score >= threshold:
                state = 1
            else:
                state = 0
            rew.append(P._enc.encode_object({0: rid, 1: state}))
        return active, rew, score

    def _push_daily_active(self, s: Session, char_id: int) -> None:
        active, rew, score = self._da_blobs(char_id)
        s.push(P.RET_REQUEST_DAILY_ACTIVE, {
            0: sproto.encode_object_array(active),
            1: sproto.encode_object_array(rew),
            2: score,
        })

    async def h_request_daily_active(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            self._push_daily_active(s, row["id"])
        s.respond(msg, {})

    async def h_require_daily_active_reward(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        rid = str(msg.body.get(0) or "")
        r = GD.daily_active_reward_by_id(rid)
        level = int(row["level"])
        if r is None or rid == "":
            self._ack(s, msg, 1)
            return
        lvmin = int(r.get("LvMin") or 0) or 0
        lvmax = int(r.get("LvMax") or 0) or 0
        if not (lvmin <= level <= lvmax):
            self._ack(s, msg, 1)
            return
        day, ledger = self._da_ledger(row["id"])
        if int(ledger["rewards"].get(rid, 0)):
            self._ack(s, msg, 1)
            return
        threshold = int(r.get("Score") or 0)
        if ledger["score"] < threshold:
            self._ack(s, msg, 1)
            return
        item_id = int(r.get("ItemID") or 0)
        count = int(r.get("ItemCount") or 0)
        if item_id:
            self._grant_reward_items(row["id"], [(item_id, count)])
        ledger["rewards"][rid] = 2
        self._save_da_ledger(row["id"], day, ledger)
        s.respond(msg, {})
        if item_id:
            s.push(P.SHOW_REWARD_ITEMS_TIPS,
                   P.encode_reward_tips([(item_id, count)]))
        self._push_daily_active(s, row["id"])
        log.info("char %s daily_active reward %s granted (item %s x%s)",
                 row["name"], rid, item_id, count)

    # -- daily preferred buy (258/646) -----------------------------------
    def _daily_buy_blobs(self, char_id: int) -> list:
        return [P._enc.encode_object({0: str(r.get("ID")), 1: 0})
                for r in GD.daily_buy_rows()]

    async def h_request_daily_buy(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            s.push(P.RET_REQUEST_DAILY_BUY, {
                0: sproto.encode_object_array(self._daily_buy_blobs(
                    row["id"]))})
        s.respond(msg, {})

    # -- invest (257/645, 271/655, 263) ----------------------------------
    def _invest_ledger(self, char_id: int, pid: str) -> dict:
        """invest pack state: {state, day, n}. State -1 not bought, 0 bought
        (return pending next day), 1 claimable today, 2 completed."""
        db = self.server.db
        wf = db.get_char_data(char_id).get("welfare") or {}
        st = (wf.get("invest") or {}).get(str(pid)) or {}
        return {"state": int(st.get("state", -1)),
                "day": int(st.get("day", 0)),
                "n": int(st.get("n", 0))}

    def _save_invest_ledger(self, char_id: int, pid: str,
                            st: dict) -> None:
        db = self.server.db
        data = db.get_char_data(char_id)
        wf = data.setdefault("welfare", {})
        invest = wf.setdefault("invest", {})
        invest[str(pid)] = {"state": int(st["state"]), "day": int(st["day"]),
                            "n": int(st["n"])}
        db.set_char_data(char_id, data)

    def _invest_state(self, char_id: int, pid: str) -> int:
        """Live state after rolling the day forward: a bought pack whose
        stored day is not today becomes claimable."""
        st = self._invest_ledger(char_id, pid)
        if st["state"] == 0 and st["day"] != self._day_index():
            return 1
        return st["state"]

    def _invest_blobs(self, char_id: int) -> list:
        return [P._enc.encode_object({0: str(r.get("ID")),
                                      1: self._invest_state(
                                          char_id, str(r.get("ID")))})
                for r in GD.invest_rows()]

    def _push_invest(self, s: Session, char_id: int, tag: int) -> None:
        s.push(tag, {0: sproto.encode_object_array(self._invest_blobs(
            char_id))})

    async def h_request_invest_pack(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            self._push_invest(s, row["id"], P.RET_REQUEST_INVEST_PACK)
        s.respond(msg, {})

    async def h_buy_invest_pack(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        pid = str(msg.body.get(0) or "")
        r = GD.invest_by_id(pid)
        if r is None or pid == "":
            self._ack(s, msg, 1)
            return
        if self._invest_state(row["id"], pid) != -1:
            self._ack(s, msg, 1)          # already bought
            return
        price_type = int(r.get("PriceType") or 0) or economy.CURRENCY_DIAMOND
        cost = int(r.get("PriceCost") or 0)
        if cost <= 0:
            self._ack(s, msg, 1)
            return
        if db.get_currency(row["id"], price_type) < cost:
            self._ack(s, msg, 2)          # not enough currency
            return
        db.add_currency(row["id"], price_type, -cost)
        self._save_invest_ledger(row["id"], pid,
                                 {"state": 0, "day": self._day_index(), "n": 0})
        s.respond(msg, {})
        self._push_invest(s, row["id"], P.RET_BUY_INVEST_PACK)
        log.info("char %s bought invest pack %s (%s x%d)",
                 row["name"], pid, price_type, cost)

    async def h_require_invest_reward(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        pid = str(msg.body.get(0) or "")
        r = GD.invest_by_id(pid)
        if r is None or pid == "":
            self._ack(s, msg, 1)
            return
        if self._invest_state(row["id"], pid) != 1:
            self._ack(s, msg, 1)          # not claimable right now
            return
        st = self._invest_ledger(row["id"], pid)
        n = st["n"] + 1
        item_id = int(r.get("ItemID1") or 0)
        count = int(r.get("ItemCount1") or 0)
        if item_id:
            self._grant_reward_items(row["id"], [(item_id, count)])
        state = 2 if n >= INVEST_RETURN_DAYS else 0
        self._save_invest_ledger(row["id"], pid,
                                 {"state": state, "day": self._day_index(),
                                  "n": n})
        s.respond(msg, {})
        if item_id:
            s.push(P.SHOW_REWARD_ITEMS_TIPS,
                   P.encode_reward_tips([(item_id, count)]))
        self._push_invest(s, row["id"], P.RET_BUY_INVEST_PACK)
        log.info("char %s invest pack %s return %d/%d (item %s x%d)",
                 row["name"], pid, n, INVEST_RETURN_DAYS, item_id, count)

    # -- activity info (225/619) ----------------------------------------
    # request_activity_info opens the daily-activity page
    # (DailyActivityUIRootLogic.RefreshActivityPage) whose wait box (225)
    # closes on the ret_request_activity_info(619) push. The dev server
    # pushes exactly four rows (captured in server/data/dev_worldentry.json,
    # type 619): two escort missions (types 1/2), the survive battle (type 7)
    # and the city dance (type 3). Row timing mirrors the capture:
    #   time  = push-time snapshot (identical across rows), Parm = next open
    #           window (0 = always open), State = 1 while the window is open
    #           (0 => the row renders a countdown), next = open window for
    #           escort rows, sentinel 1/0 for survive/dance.
    # Escort rows expose a CurNum ("剩余") which the client shows against the
    # escort MaxPlayNum; a fresh character has no attempts yet (0).
    ACTIVITY_ROWS = (
        ("30001", 1, (20, 30)),   # (ID, ActivityType, open UTC HH:MM)
        ("30002", 2, (20, 30)),
        ("1101",  7, (11, 30)),
        ("101",   3, None),       # city dance: permanently open
        ("1",    4, (20, 30)),    # bar fight: TimerActivityData "Battle Event"
        ("1301", 8, None),        # sexy mini-game: SexMiniData ID 1301, open
    )

    def _bar_fight_state(self, char_id: int, aid: str) -> int:
        """0 = closed (countdown), 1 = sign-up open, 2 = fight open (signed)."""
        row = next((r for r in self.ACTIVITY_ROWS
                    if r[2] is not None and r[0] == aid), None)
        if row is None or row[1] != 4:
            return 0
        if int(time.time()) < self._activity_next_open(row[2]):
            return 0
        if self.server.db.get_progress(char_id, "bf_sign_%s" % aid) != \
                economy.day_key():
            return 1
        return 2

    def _activity_next_open(self, hhmm):
        """Unix timestamp of today's opening at HH:MM UTC (tomorrow if past)."""
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone.utc)
        open_dt = now.replace(hour=hhmm[0], minute=hhmm[1],
                              second=0, microsecond=0)
        if now >= open_dt:
            open_dt += timedelta(days=1)
        return int(open_dt.timestamp())

    def bar_fight_activities(self) -> dict:
        """{bar-fight activity id: today's open timestamp} for type-4 rows.

        The server's notify sweep uses this to decide when to push
        bar_fight_notify(659) to players enrolled for the day.
        """
        return {aid: self._activity_next_open(hhmm)
                for aid, atype, hhmm in self.ACTIVITY_ROWS
                if hhmm is not None and atype == 4}

    def _escort_cur(self, char_id: int, aid: str) -> int:
        """Remaining daily plays for an escort (Type 1) / robbery (Type 2)
        activity row, sourced from its EscortData.MaxPlayNum.

        The client never mints these attempts itself: ActivityData reads
        `activity_info.CurNum` and gates the activity panel button AND
        `MissionManager.CanAcceptMission` (for Class 4/5 escort/robbery
        missions) on `CurNum > 0` (ActivityData.cs:448). A permanently-zero
        pool therefore locks every escort/robbery mission, so each day the
        player gets the row's MaxPlayNum attempts. (Decrementing after an
        actual escort run has no observed client request yet — see the
        grant_activity_reward(620)/send_escort_info(621) notes.)
        """
        row = next((r for r in GD.escort_rows()
                    if str(r.get("ID")) == str(aid)), None)
        if row is None:
            return 0
        return max(0, int(row.get("MaxPlayNum") or 0))

    def _activity_blobs(self, char_id: int) -> list:
        now = int(time.time())
        blobs = []
        for aid, atype, hhmm in self.ACTIVITY_ROWS:
            if hhmm is None:
                state, parm, nxt = 1, 0, 0
            else:
                parm = self._activity_next_open(hhmm)
                state = 1 if now >= parm else 0
                nxt = parm if atype in (1, 2) else (1 if atype == 7 else 0)
            sign = 0
            if atype == 4 and state:
                # bar fight: signed today -> fight open (2), else sign-up (1)
                state = self._bar_fight_state(char_id, aid)
                sign = 1 if state == 2 else 0
            cur = 0
            if atype in (1, 2):
                # escort / robbery: seed the daily attempt pool so the panel
                # shows "cur/MaxPlayNum" and the missions become acceptable
                cur = self._escort_cur(char_id, aid)
            elif atype == 8:
                # sexy mini-game: CurNum = plays today (client also bumps its
                # own ActivityData copy each time update_sex_mini_score runs)
                cur = self._sex_plays(char_id)
            blobs.append(P._enc.encode_object({
                0: aid, 1: cur, 2: atype, 3: state, 4: parm, 5: "",
                6: sign, 7: now, 8: nxt}))
        return blobs

    async def h_sign_bar_fight(self, s: Session, msg) -> None:
        """sign_bar_fight {ID} — enroll in the bar-fight time activity.

        The DailyActivityUIRootLogic button only sends while State==1 and it
        flips its local sign flag immediately; the server persists the
        enrollment so ret_request_activity_info shows State=2 (fight open).
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        aid = str(msg.body.get(0) or "")
        if self._bar_fight_state(row["id"], aid) != 1:
            self._ack(s, msg, 2)          # closed or already signed
            return
        self.server.db.set_progress(row["id"], "bf_sign_%s" % aid,
                                    economy.day_key())
        self._ack(s, msg, 0)
        log.info("char %s signed for bar fight %s", row["name"], aid)

    async def h_enter_bar_fight(self, s: Session, msg) -> None:
        """enter_bar_fight {ID} — start the bar-scene brawl.

        Mirrors enter_survive_batttle: ack {0:0}, spawn the escalating NPC
        wave and the countdown. Kills ride single_copy_scene_npc_die; the run
        ends client-side via leave_copy_scene (no bar_fight_finish tag).
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        aid = str(msg.body.get(0) or "")
        if self._bar_fight_state(row["id"], aid) != 2:
            self._ack(s, msg, 2)          # fight not open (not signed)
            return
        s.copy_scene = {
            "copy_id": -2,                  # -2 marks a bar-fight run
            "bar_aid": aid,
            "survive_wave": 0,
            "wave": 0,
            "waves": [[1, 1, 1]],
            "reward": economy.BAR_FIGHT["reward"],
            "npc_ids": [],
        }
        # seed the fight's damage board + countdown (the bar fight polls it
        # via request_battle_info/ret_battle_info every 2 s)
        self.server.battle.enter("bar", aid, row["id"], row["name"],
                                 end_time=int(time.time())
                                 + economy.BAR_FIGHT["countdown"])
        self._ack(s, msg, 0)
        await self._push_copy_wave(s)
        s.push(P.COUNT_DOWN, {0: economy.BAR_FIGHT["countdown"]})
        log.info("char %s entered bar fight %s", row["name"], aid)

    async def h_request_activity_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            s.push(P.RET_REQUEST_ACTIVITY_INFO, {
                0: sproto.encode_object_array(self._activity_blobs(
                    row["id"]))})
        s.respond(msg, {})

    # -- VIP / monthly card (299/678, 300/679) ----------------------------
    # The VIP shop tab opens with require_vip_info; the ret push carries a
    # single `vip{id, count, state}` whose id is a MonthlyCardData row
    # (MonthlyCardRootLogic.Reset -> GetMonthlyCardDataById(vip.id)). The
    # client renders the card button by state: -1 not bought (shows the IAP
    # price), 0 bought with today's reward claimable ("领取"), 1 claimed
    # today; `count` is the remaining card days shown in InfoLabel. Purchase
    # flows through the platform IAP store (MonthlyCardData.ProductId), which
    # the revival server cannot verify, so a character starts unowned (-1) and
    # the 300/679 claim path is implemented but dormant.
    VIP_CARD_ID = "1"

    def _vip_ledger(self, char_id: int) -> dict:
        db = self.server.db
        wf = db.get_char_data(char_id).get("welfare") or {}
        v = wf.get("vip") or {}
        return {"state": int(v.get("state", -1)),
                "day": int(v.get("day", 0)),
                "count": int(v.get("count", 0))}

    def _save_vip_ledger(self, char_id: int, v: dict) -> None:
        db = self.server.db
        data = db.get_char_data(char_id)
        wf = data.setdefault("welfare", {})
        wf["vip"] = {"state": int(v["state"]), "day": int(v["day"]),
                     "count": int(v["count"])}
        db.set_char_data(char_id, data)

    def _vip_state(self, char_id: int) -> int:
        """Live card state after rolling the daily clock: an active card whose
        stored day is not today becomes claimable again."""
        v = self._vip_ledger(char_id)
        if v["state"] != -1 and v["day"] != self._day_index():
            return 0
        return v["state"]

    def _vip_blob(self, char_id: int) -> bytes:
        v = self._vip_ledger(char_id)
        return P._enc.encode_object({
            0: self.VIP_CARD_ID, 1: v["count"],
            2: self._vip_state(char_id)})

    async def h_require_vip_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            s.push(P.RET_REQUIRE_VIP_INFO, {0: self._vip_blob(row["id"])})
        s.respond(msg, {})

    async def h_require_vip_reward(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        if self._vip_state(row["id"]) != 0:
            s.respond(msg, {})          # not bought / already claimed
            return
        card = GD.monthly_card_by_id(self.VIP_CARD_ID)
        if not card:
            s.respond(msg, {})
            return
        grants = [(int(card.get("ItemID%d" % i) or 0),
                   int(card.get("ItemCount%d" % i) or 0)) for i in range(1, 6)]
        grants = [(i, c) for i, c in grants if i]
        if grants:
            self._grant_reward_items(row["id"], grants)
        v = self._vip_ledger(row["id"])
        v["day"] = self._day_index()
        if v["state"] == -1:
            v["state"] = 0
        if v["count"] <= 1:
            v["state"], v["count"] = -1, 0      # card expired
            v["day"] = 0
        else:
            v["state"], v["count"] = 1, v["count"] - 1
        self._save_vip_ledger(row["id"], v)
        s.respond(msg, {})
        s.push(P.RET_REQUIRE_VIP_REWARD, {0: self._vip_blob(row["id"])})
        log.info("char %s claimed monthly-card reward (%d items)",
                 row["name"], len(grants))

    # -- city dance (227/623, 229, 228, 313/686) ---------------------------
    # The gather-area "dance" button. request_dance_info(227) {type} ->
    # push ret_request_dance_info(623) {curUse, dance_info map, type}; the
    # map is keyed by the dance's DanceData ID string and each value carries
    # {ID, enable, useType, endTime} (PlayerDanceData.SyncPlayerDanceInfo).
    # The client offers the free dance (DanceData.Price==0) always and the
    # special dance (Price>0) only when enable && endTime > serverTime
    # (IsSpecialDanceDataEnable). Choosing one sends use_dance(229) {id};
    # choosing the special dance while unowned pre-checks the money client-
    # side and the server deducts the DanceData price. The main player's
    # dance animation is triggered by the start_participate_dance(624) push
    # (its handler calls ObjMainPlayer.StartDance). request_dance_state_info
    # (313) -> sync_dance_state_info(686) with the CityDanceData event rows.
    # Free/special for v1.19 (real DanceData table):
    #   10001 price 0   free   (tiaoWu_mianFei)
    #   10002 price 500 pt.gold (tiaoWu_fuFei)
    DANCE_FREE = "10001"
    DANCE_SPECIAL = "10002"
    DANCE_OWNED_END = 4102444800  # ~2100, permanent purchase

    def _dance_ledger(self, char_id: int) -> dict:
        wf = self.server.db.get_char_data(char_id).get("welfare") or {}
        d = wf.get("dance") or {}
        return {"cur": str(d.get("cur") or ""),
                "special": int(d.get("special") or 0),
                "tool_end": dict(d.get("tool_end") or {})}

    def _save_dance_ledger(self, char_id: int, d: dict) -> None:
        db = self.server.db
        data = db.get_char_data(char_id)
        wf = data.setdefault("welfare", {})
        wf["dance"] = {"cur": d["cur"], "special": d["special"],
                       "tool_end": d.get("tool_end") or {}}
        db.set_char_data(char_id, data)

    def _dance_blobs(self, char_id: int) -> list:
        """dance_info blobs (map values keyed by ID)."""
        d = self._dance_ledger(char_id)
        blobs = []
        for row in GD.dance_rows():
            rid = str(row.get("ID") or "")
            if rid == self.DANCE_SPECIAL:
                enable = 1 if d["special"] else 0
                end = self.DANCE_OWNED_END if d["special"] else 0
            else:
                enable = 1
                end = 0
            blobs.append(P._enc.encode_object({
                0: rid, 1: bool(enable), 2: int(row.get("UseType") or 0),
                3: end}))
        return blobs

    def _dance_map(self, char_id: int) -> bytes:
        return sproto.encode_object_array(self._dance_blobs(char_id))

    async def h_request_dance_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        d = self._dance_ledger(row["id"])
        s.push(P.RET_REQUEST_DANCE_INFO, {
            0: d["cur"], 1: self._dance_map(row["id"]),
            2: int(msg.body.get(0) or 0)})
        s.respond(msg, {})

    async def h_use_dance(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        did = str(msg.body.get(0) or "")
        d = self._dance_ledger(row["id"])
        cd = GD.dance_by_id(did)
        if cd is None:
            s.respond(msg, {})
            return
        if did == self.DANCE_SPECIAL and not d["special"]:
            price_type = int(cd.get("PriceType") or 0)
            cost = int(cd.get("Price") or 0)
            if cost > 0 and db.get_currency(row["id"], price_type) < cost:
                self._ack(s, msg, 2)            # not enough money
                return
            if cost > 0:
                db.add_currency(row["id"], price_type, -cost)
            d["special"] = 1                    # permanent purchase
        d["cur"] = did
        self._save_dance_ledger(row["id"], d)
        s.respond(msg, {})
        # trigger the main player's dance animation + refresh the picker
        s.push(P.START_PARTICIPATE_DANCE, {
            0: d["cur"], 1: self._dance_map(row["id"])})
        log.info("char %s dances %s", row["name"], did)

    async def h_pause_participate_dance(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            d = self._dance_ledger(row["id"])
            d["cur"] = ""
            self._save_dance_ledger(row["id"], d)
        s.respond(msg, {})

    def _dance_state_blob(self, did: str, state: int, start: int = 0,
                          end: int = 0, parm: int = 0, duration: int = 0,
                          reset_time: int = 0, parm2: int = 0) -> bytes:
        """encode a SprotoType.dance_state_info (uuid0 ID1 start2 end3
        state4 parm5 duration6 reset7 parm2 8)."""
        return P._enc.encode_object({
            0: int(did) if did.isdigit() else 0, 1: str(did), 2: start,
            3: end, 4: state, 5: parm, 6: duration, 7: reset_time,
            8: parm2})

    def _guild_dance_blob(self, g) -> bytes:
        """Guild dance slot (CityDanceData 103) for a member's guild.

        parm = the guild's selected slot (1-based; 0 = none chosen yet so the
        chief must pick one). state = 1 while the chosen daily window runs;
        reset_time carries the running window's end (in-window countdown).
        """
        db = self.server.db
        danc = GD.city_dance_by_id("103") or {}
        duration = int(danc.get("DurationTime") or 1800)
        st = db.get_guild_dance_state(g["id"]) if g else \
            {"dance_index": 0, "dance_tool_end": 0}
        idx = int(st["dance_index"] or 0)
        now = int(time.time())
        if idx <= 0 or not (idx <= len(_split_start_times(danc))):
            return self._dance_state_blob("103", 0, 0, 0, 0, duration)
        sec = _split_start_times(danc)[idx - 1]
        day0 = now - (now % 86400)
        start = day0 + sec
        if start <= now < start + duration:
            return self._dance_state_blob("103", 1, start, start + duration,
                                          idx, duration,
                                          reset_time=start + duration)
        nxt = start if start > now else day0 + 86400 + sec
        return self._dance_state_blob("103", 0, nxt, nxt + duration, idx,
                                      duration)

    def _dance_state_blobs(self, char_id: int = None) -> list:
        """dance_state_info list for sync_dance_state_info(686).

        Rows 101 (free) stay always-available; rows 102/104 (tool dances)
        only show a live window while the placed sound box is up, so the
        dance button's CD reflects an actual placement; row 103 carries the
        player's guild slot when in a guild.
        """
        blobs = []
        now = int(time.time())
        db = self.server.db
        g = None
        tool = {}
        if char_id is not None:
            g = db.get_guild_by_member(char_id)
            d = self._dance_ledger(char_id)
            tool = d.get("tool_end") or {}
        for row in GD.city_dance_rows():
            rid = str(row.get("ID") or "")
            dur = int(row.get("DurationTime") or 0)
            if rid == "102":
                end = int(tool.get("102") or 0)
                if end > now:
                    blobs.append(self._dance_state_blob(
                        "102", 1, end - dur, end, 0, dur))
                else:
                    blobs.append(self._dance_state_blob("102", 0, 0, 0, 0, dur))
            elif rid == "103":
                blobs.append(self._guild_dance_blob(g))
            elif rid == "104":
                gst = db.get_guild_dance_state(g["id"]) if g else \
                    {"dance_tool_end": 0}
                end = int(gst.get("dance_tool_end") or 0)
                if g and end > now:
                    blobs.append(self._dance_state_blob(
                        "104", 1, end - dur, end, 0, dur, parm2=g["id"]))
                else:
                    blobs.append(self._dance_state_blob("104", 0, 0, 0, 0, dur))
            else:
                blobs.append(self._dance_state_blob(rid, 1, now, now + dur,
                                                   0, dur))
        return blobs

    def _push_dance_state(self, s: Session, char_id: int) -> None:
        """Push sync_dance_state_info for one character's dance windows."""
        s.push(P.SYNC_DANCE_STATE_INFO, {
            0: 1, 1: 1,
            2: sproto.encode_object_array(self._dance_state_blobs(char_id))})

    async def h_request_dance_state_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            self._push_dance_state(s, row["id"])
        s.respond(msg, {})

    async def h_play_social_dance(self, s: Session, msg) -> None:
        """play_social_dance {id(ServerId int), danceId}.

        ObjMainPlayer.SocialDance sends it once the local dance animation
        starts; the server relays the dance to every other player on the same
        map via the aoi_social_dance(657) push, whose handler calls
        ObjOtherPlayer.PlayeSocialDance on the visible character. No reply
        frame (no client response class; a fire-and-forget broadcast).
        """
        wp = s.world_player
        row = self._require_char(s)
        if wp is None or row is None:
            return
        dancer_id = msg.body.get(0, 0) or wp.char_id
        dance_id = str(msg.body.get(1, "") or "10001")
        self.server.world.broadcast(wp.map_id, P.AOI_SOCIAL_DANCE,
                                    {0: dancer_id, 1: dance_id},
                                    exclude=wp.char_id)
        log.info("char %s social dance %s on map %s",
                 row["name"], dance_id, wp.map_id)

    async def h_update_sex_mini_score(self, s: Session, msg) -> None:
        """update_sex_mini_score {id(activityId), score}.

        SexGameUIRootLogic.FinishGame posts the run's score when the
        mini-game ends; the server keeps the best score of the day (feeds the
        SEX leaderboard via request_top_rank_list sortType 8) and bumps the
        activity's CurNum shown on the daily-activity page.
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        activity_id = str(msg.body.get(0, ""))
        score = max(0, int(msg.body.get(1, 0) or 0))
        db = self.server.db
        if activity_id:
            db.set_sex_mini_score(row["id"], activity_id, score)
        db.set_progress(row["id"], "sexy_plays_%s" % economy.day_key(),
                        self._sex_plays(row["id"]) + 1)
        self._ack(s, msg, 0)
        if score:
            log.info("char %s sex-mini activity %s score %d",
                     row["name"], activity_id, score)

    def _sex_plays(self, char_id: int) -> int:
        return self.server.db.get_progress(
            char_id, "sexy_plays_%s" % economy.day_key())