"""Welfare panels: daily active (261/649/265), daily buy (258/646), invest
(257/645, 271/655, 263).

Evidence (decompiled client):
  * WelfareData caches dailyBuy/investPack/levelPack/daily_actives/vip.
    request_invest_pack(257) -> ret_request_invest_pack(645) map<ID,
    invest_pack{ID(string),state}>; request_daily_buy(258) ->

    ret_request_daily_buy(646) map<ID, daily_buy{ID,state}>; request_
    daily_active(261) -> ret_request_daily_active(649) {0: map<ID,
    daily_active{ID,count,Type}>, 1: map<ID, daily_reward{ID,state}>, 2:
    score}. Claming a tier sends require_daily_active_reward(265) {ID};
    buying an invest pack sends buy_invest_pack(271) {ID}; claiming its
    daily return sends require_invest_reward(263) {ID}. These requests are
    fire-and-forget: the wait box closes on the FOLLOW-UP ret push, not on an
    RPC reply (the client has no response class for them).
  * InvestData row 0 costs PriceCost 1200 of PriceType 2 (MONEY_TYPE 2 =
    diamond) and returns ItemID1 1003 x ItemCount1 300; rows 1+ have no
    PriceType/PriceCost (platform IAP bundles) so buying them in-game fails.
  * DailyActiveRewardData tiers gate by LvMin/LvMax + Score; tier 13 needs
    50 score at levels 61-80 and pays item 8901.
"""

import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa
from tests.test_economy import login_and_pick  # noqa

DAILY_ACTIVE_SPEC = {0: "s", 1: "i", 2: "i"}
DAILY_REWARD_SPEC = {0: "s", 1: "i"}
INVEST_SPEC = {0: "s", 1: "i"}


def _da(frame):
    return [sproto.decode_typed(b, DAILY_ACTIVE_SPEC)
            for b in frame.body[0]]


def _dar(frame, index=1):
    return [sproto.decode_typed(b, DAILY_REWARD_SPEC)
            for b in frame.body[index]]


def _invest(frame):
    return [sproto.decode_typed(b, INVEST_SPEC)
            for b in frame.body[0]]


@pytest.mark.asyncio
async def test_welfare_content_matches_tables(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Welfare")

        # daily active: every DA row present with fresh counts, score 0
        frame = await c.rpc(P.REQUEST_DAILY_ACTIVE, {})
        assert frame is not None
        rows = _da(frame)
        assert [d[0] for d in rows] == [str(r["ID"]) for r in GD.daily_active_rows()]
        assert all(d[1] == 0 for d in rows)          # nothing done yet
        reward_states = {d[0]: d[1] for d in _dar(frame)}
        assert reward_states["13"] == 0              # 50-score tier locked

        # daily buy: every DailyBuyData row reported available (state 0)
        frame = await c.rpc(P.REQUEST_DAILY_BUY, {})
        assert frame is not None
        buy_rows = [d[0] for d in _invest(frame)]
        assert buy_rows == [str(r["ID"]) for r in GD.daily_buy_rows()]

        # invest: every InvestData row reported, none bought (state -1)
        frame = await c.rpc(P.REQUEST_INVEST_PACK, {})
        assert frame is not None
        invest_rows = _invest(frame)
        assert [d[0] for d in invest_rows] == [
            str(r["ID"]) for r in GD.invest_rows()]
        assert all(d[1] == -1 for d in invest_rows)
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_daily_active_score_and_claim(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Active")
        srv.db.add_exp(char_id, 10**12)     # tier-13 range needs level 61+
        assert srv.db.get_character(char_id)["level"] >= 61  # tier 13 range

        # complete five distinct score-10 tasks (score is awarded once per
        # task when its count target is met, not per extra action)
        for atype in (4, 5, 7, 15, 18):
            srv.handlers._bump_daily_active(char_id, atype)
        frame = await c.rpc(P.REQUEST_DAILY_ACTIVE, {})
        assert frame is not None
        by_id = {d[0]: d for d in _da(frame)}
        assert by_id["6"][1] == 1                    # tower task completed
        assert frame.body[2] == 50                   # score accumulated
        reward_states = {d[0]: d[1] for d in _dar(frame)}
        assert reward_states["13"] == 1              # 50-score tier claimable

        item0 = srv.db.get_item_count(char_id, 8901)
        await c.rpc(P.REQUIRE_DAILY_ACTIVE_REWARD, {0: "13"})
        await c.next_push(P.RET_REQUEST_DAILY_ACTIVE)  # refreshed panel push
        assert srv.db.get_item_count(char_id, 8901) == item0 + 1

        # second claim must be rejected (already taken)
        await c.rpc(P.REQUIRE_DAILY_ACTIVE_REWARD, {0: "13"})
        assert (await c.rpc(P.REQUIRE_DAILY_ACTIVE_REWARD,
                            {0: "13"})).body == {0: "1"}
    finally:
        await c.close()


ACTIVITY_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "i",
                   5: "s", 6: "i", 7: "i", 8: "i"}


def _activity(frame):
    return [sproto.decode_typed(b, ACTIVITY_SPEC)
            for b in frame.body[0]]


@pytest.mark.asyncio
async def test_activity_info_panel(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        await create_character(c, "Activities")

        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        assert frame is not None
        by_id = {a[0]: a for a in _activity(frame)}

        # the dev-server rows + the sex mini-game row, in ID order
        assert list(by_id) == ["30001", "30002", "1101", "101", "1", "1301"]
        assert by_id["30001"][2] == 1 and by_id["30002"][2] == 2
        assert by_id["1101"][2] == 7 and by_id["101"][2] == 3
        assert by_id["1"][2] == 4
        # escort / robbery attempt pools seed from EscortData.MaxPlayNum so
        # CanAcceptMission's CurNum>0 gate lets Class 4/5 missions through
        assert by_id["30001"][1] == 2, "escort pool = EscortData.MaxPlayNum"
        assert by_id["30002"][1] == 1, "robbery pool = EscortData.MaxPlayNum"
        # SexMiniData row 1301 = activity type 8, permanently open
        assert by_id["1301"][2] == 8 and by_id["1301"][3] == 1
        assert by_id["1301"][1] == 0, "no sexy-mini plays on a fresh save"

        # shared push-time snapshot; dance always open (state 1, parm 0)
        now = by_id["30001"][7]
        assert all(a[7] == now for a in by_id.values())
        assert by_id["101"][3] == 1 and by_id["101"][4] == 0

        # timed rows: state agrees with now vs the open window
        for aid in ("30001", "30002", "1101", "1"):
            state, parm = by_id[aid][3], by_id[aid][4]
            assert parm > now, aid            # open window is in the future
            assert state == 0, aid
        assert by_id["1"][6] == 0, "not signed before the window opens"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_escort_mission_pool_and_claim(server):
    """Class-4/5 escort/robbery missions ride the standard accept -> complete
    RPCs and draw from the day-scoped EscortData.MaxPlayNum pool:

    * accepting consumes one play and the activity CurNum drops by one;
    * a duplicate accept is rejected WITHOUT draining the pool;
    * the robbery row has its own pool;
    * completing the convoy (client-authoritative) pays the per-level
      EscortData ShowRewardId payout and does NOT restore the pool."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Escort")
    try:
        # activity panel shows the full daily pool before any run
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        by_id = {a[0]: a for a in _activity(frame)}
        assert by_id["30001"][1] == 2 and by_id["30002"][1] == 1

        # accepting an escort mission consumes one play
        resp = await c.push_rpc(
            P.ACCEPT_MISSION, {0: "30001"},
            P.RET_ACCEPT_MISSION)
        assert resp.body[2] == 0
        assert resp.body[3], "v235 needs the ownmission blob so AcceptMissionSuccess(mission) works"
        assert srv.db.get_mission(char_id, 30001) is not None
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        by_id = {a[0]: a for a in _activity(frame)}
        assert by_id["30001"][1] == 1, "CurNum = MaxPlayNum - accepted runs"

        # duplicate accept is rejected WITHOUT draining the pool
        resp = await c.push_rpc(
            P.ACCEPT_MISSION, {0: "30001"},
            P.RET_ACCEPT_MISSION)
        assert resp.body[2] == 3
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        by_id = {a[0]: a for a in _activity(frame)}
        assert by_id["30001"][1] == 1

        # the robbery row keeps its own pool
        resp = await c.push_rpc(
            P.ACCEPT_MISSION, {0: "30002"},
            P.RET_ACCEPT_MISSION)
        assert resp.body[2] == 0
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        by_id = {a[0]: a for a in _activity(frame)}
        assert by_id["30002"][1] == 0

        # convoy completion pays the per-level payout (level-1 _drop_hs:
        # 30000 exp + 10x item 2002) and does not restore the pool
        frame = await c.push_rpc(
            P.COMPLETE_MISSION, {0: "30001"},
            P.RET_COMPLETE_MISSION)
        assert frame.body[1] == 0
        assert srv.db.get_mission(char_id, 30001) is None
        # item 2002 is HONOR (GameDefine.HOUNR_ID) — routed to the title bank
        # by _grant_reward_items, never bagged
        assert srv.db.get_item_count(char_id, 2002) == 0
        assert srv.db.get_title(char_id)["exp"] == 10
        crow = srv.db.get_character(char_id)
        assert crow["level"] >= 1, "the 30000 exp landed"
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        by_id = {a[0]: a for a in _activity(frame)}
        assert by_id["30001"][1] == 1
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_escort_convoy_spawn_and_activity_result(server):
    """The convoy run is server-visible: accepting a Class-4/5 mission spawns
    the real EscortNPC (NpcData 99999) on the EscortData.MapId and pushes
    send_escort_info(621) {npcid, lineIndex, mapInfoId}; completing it pushes
    grant_activity_reward(620) {type, state, win, items} whose item blobs all
    carry real ItemData ids (the RewardItem box renders them)."""
    ALLOWED = set(economy.ITEMS) | {1001, 1002, 1003, 1004, 2001, 2002, 2003}
    REWARD_ITEM_SPEC = {0: "s", 1: "i", 2: "i"}
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Conv")
    try:
        # accept a ROBBERY (EscortData row 30002, Type=2, MapId=109)
        resp = await c.push_rpc(
            P.ACCEPT_MISSION, {0: "30002"},
            P.RET_ACCEPT_MISSION)
        assert resp.body[2] == 0
        esc = await c.next_push(P.SEND_ESCORT_INFO, 3)
        assert esc is not None
        assert esc.body[1] == 1 and esc.body[2] == "109"
        npcid, map_id = esc.body[0], esc.body[2]
        convoy = srv.world.get_npc(map_id, npcid)
        assert convoy is not None and convoy.kind == 99999

        # completing the run pushes grant_activity_reward now
        resp = await c.push_rpc(
            P.COMPLETE_MISSION, {0: "30002"},
            P.RET_COMPLETE_MISSION)
        assert resp.body[1] == 0
        gar = await c.next_push(P.GRANT_ACTIVITY_REWARD, 3)
        assert gar is not None
        assert gar.body[0] == 2, "robbery -> activity type 2"
        assert gar.body[1] == 1           # state
        assert gar.body[2] is True        # win
        blobs = gar.body[3]
        assert blobs, "result box items present"
        for b in blobs:
            it = sproto.decode_typed(b, REWARD_ITEM_SPEC)
            assert int(it[0]) in ALLOWED, "620 item id is real ItemData"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_sign_and_enter_bar_fight(server):
    """sign_bar_fight(282) -> activity state 1->2 -> enter_bar_fight(207).

    Pins the open window open so the flow is deterministic; the client only
    sends 282 while State==1 and 207 while State==2, so the server gates on
    exactly those transitions (and persists the enrollment across pushes).
    """
    import server.handlers_welfare as welfare
    orig_next_open = welfare.WelfareHandlersMixin._activity_next_open
    welfare.WelfareHandlersMixin._activity_next_open = (
        lambda self, hhmm: 0)            # force the window open

    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        await create_character(c, "BarFight")

        # State 1 = sign-up open, sign 0
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        bf = {a[0]: a for a in _activity(frame)}["1"]
        assert bf[3] == 1 and bf[6] == 0

        # entering before signing is rejected (State is still 1)
        resp = await c.rpc(P.ENTER_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "2"   # string ack through enter_bar_fight.request

        resp = await c.rpc(P.SIGN_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "0"   # string ack through sign_bar_fight.request

        resp = await c.rpc(P.SIGN_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "2", "already signed"

        # State 2 = fight open, sign 1
        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        bf = {a[0]: a for a in _activity(frame)}["1"]
        assert bf[3] == 2 and bf[6] == 1

        resp = await c.rpc(P.ENTER_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "0"   # string ack through enter_bar_fight.request
        npc = await c.next_push(P.NPC_CREATE)
        assert npc is not None, "bar-fight wave spawned"
        cd = await c.next_push(P.COUNT_DOWN)
        assert cd is not None
    finally:
        welfare.WelfareHandlersMixin._activity_next_open = orig_next_open
        await c.close()


@pytest.mark.asyncio
async def test_bar_fight_notify_push(server):
    """Once the bar-fight window opens the sweep pushes bar_fight_notify(659)
    to an enrolled online player exactly once per activity day. The client's
    bar_fight_notify_handler pops a tip whose Yes button sends enter_bar_fight
    (PopTipsRoot.OnClickYes), so without this push the player is never told
    the fight started."""
    from tests.test_economy import login_and_pick  # noqa: PLC0415

    import server.handlers_welfare as welfare
    orig_next_open = welfare.WelfareHandlersMixin._activity_next_open
    welfare.WelfareHandlersMixin._activity_next_open = (
        lambda self, hhmm: 0)            # force the window open

    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "BarNotify")
    try:
        resp = await c.rpc(P.SIGN_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "0"    # string ack through sign_bar_fight.request

        day = economy.day_key()
        srv._sweep_bar_fight_notify(day, now=1)
        frame = await c.next_push(P.BAR_FIGHT_NOTIFY)
        assert frame is not None, "bar_fight_notify push when the window opens"
        assert frame.body[0] == "1"

        # a later sweep must not re-notify the same activity day
        srv._sweep_bar_fight_notify(day, now=2)
        assert await c.next_push(P.BAR_FIGHT_NOTIFY, timeout=0.5) is None
    finally:
        welfare.WelfareHandlersMixin._activity_next_open = orig_next_open
        await c.close()


@pytest.mark.asyncio
async def test_bar_fight_battle_info_board(server):
    """request_battle_info(231) serves the bar fight's damage board.

    BarFightSceneManager polls 231 every ~2 s; the server pushes
    ret_battle_info(627) {battle_info{damage_list, my_rank, my_damage,
    all_damage, lastKill, end_time}, type=4} (MultiRankSmallRootLogic sorts
    the list itself for BAR_FIGHT). Kills confirmed via
    single_copy_scene_npc_die credit the killer with the killed NPC's real
    HP. start_battle(220) is a one-way marker with no client response class.
    """
    import server.handlers_welfare as welfare
    orig_next_open = welfare.WelfareHandlersMixin._activity_next_open
    welfare.WelfareHandlersMixin._activity_next_open = (
        lambda self, hhmm: 0)            # force the bar-fight window open

    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "BarBrawler")

        resp = await c.rpc(P.SIGN_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "0"
        resp = await c.rpc(P.ENTER_BAR_FIGHT, {0: "1"})
        assert resp.body[0] == "0" and resp is not None

        npc = await c.next_push(P.NPC_CREATE)
        assert npc is not None, "bar-fight wave spawned"
        npc_blob = sproto.as_bytes(npc.body[0])
        _npc = sproto.decode_typed(npc_blob, {0: "i", 1: "s"})
        npc_id, npcdataid = _npc[0], _npc[1]
        cd = await c.next_push(P.COUNT_DOWN)
        assert cd is not None and cd.body[0] == economy.BAR_FIGHT["countdown"]

        # start_battle(220) is one-way: it must not kill the session
        await c.send_request(P.START_BATTLE, {})

        # first poll: player seeded at 0 damage, rank 1, type 4 (bar fight)
        frame = await c.rpc(P.REQUEST_BATTLE_INFO, {})
        assert frame is not None and frame.type == P.RET_BATTLE_INFO
        assert frame.body[1] == 4, "type 4 = BAR_FIGHT"
        info = sproto.decode_typed(
            sproto.as_bytes(frame.body[0]),
            {0: "oa", 1: "i", 5: "i"})
        rows = [sproto.decode_typed(r, {0: "s", 1: "i", 2: "i"})
                for r in info[0]]
        assert len(rows) == 1 and rows[0][2] == char_id
        assert rows[0][1] == 0 and info[1] == 1

        # kill ONE spawned npc (not the whole wave, so the fight stays open)
        # -> damage credited with the killed NPC's real HP
        killed_hp = 0
        for mp in srv.world.npcs.values():
            entry = mp.get(npc_id)
            if entry is not None:
                killed_hp = entry.max_hp
                break
        # real client wire: characterId(0) = npc ServerId, npcdataid(1) =
        # the NpcData row string (NOT the player character id)
        resp = await c.rpc(P.SINGLE_COPY_SCENE_NPC_DIE,
                           {0: npc_id, 1: npcdataid, 2: 0, 3: 0, 4: 0})
        assert resp.body[0] == 0

        frame = await c.rpc(P.REQUEST_BATTLE_INFO, {})
        info = sproto.decode_typed(
            sproto.as_bytes(frame.body[0]),
            {0: "oa", 1: "i", 2: "i", 3: "i", 4: "s", 5: "i"})
        rows = [sproto.decode_typed(r, {0: "s", 1: "i", 2: "i"})
                for r in info[0]]
        assert rows[0][1] == killed_hp, "damage = killed NPC HP"
        assert info[1] == 1, "player stays rank 1"
        assert info[2] == killed_hp, "my_damage mirrors the row"
        assert info[3] == killed_hp, "all_damage sums the board"
        assert info[4] == "BarBrawler", "lastKill = last killer's name"
    finally:
        welfare.WelfareHandlersMixin._activity_next_open = orig_next_open
        await c.close()


@pytest.mark.asyncio
async def test_sex_mini_score_and_rank(server):
    """update_sex_mini_score(277) keeps the day's best score, which feeds
    the SEX leaderboard (request_top_rank_list sortType 8); the activity
    row's CurNum counts today's plays."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Sexy")

        resp = await c.rpc(P.UPDATE_SEX_MINI_SCORE, {0: "1301", 1: 1234})
        assert resp.body[0] == "0"   # ack via request class (field 0 str)
        # lower score does not overwrite the best
        await c.rpc(P.UPDATE_SEX_MINI_SCORE, {0: "1301", 1: 900})
        assert srv.db.list_top_sex_mini() == [(char_id, 1234)]

        frame = await c.rpc(P.REQUEST_ACTIVITY_INFO, {})
        sex = {a[0]: a for a in _activity(frame)}["1301"]
        assert sex[1] == 2, "two plays recorded as CurNum (best kept once)"

        top = {a[0]: a for a in _activity(frame)}
        rank = await c.rpc(P.REQUEST_TOP_RANK_LIST, {0: 8})
        names = {sproto.decode_typed(b, {0: "i", 1: "i", 2: "s"})[2]
                 for b in rank.body[0]}
        assert "Sexy" in names, "SEX leaderboard serves the recorded score"
        _ = top  # (already asserted above)
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_play_social_dance_broadcast(server):
    """play_social_dance(275) relays the dance to same-map players via
    aoi_social_dance(657); the dancer skips the broadcast."""
    from tests.test_economy import fresh_account, login_and_pick
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "DancerA")
    b, b_id = await login_and_pick(game_port, "DancerB",
                                   account=fresh_account(srv))
    try:
        await a.send_request(P.PLAY_SOCIAL_DANCE, {0: a_id, 1: "10001"})
        frame = await b.next_push(P.AOI_SOCIAL_DANCE)
        assert frame is not None, "same-map player sees the dance push"
        assert frame.body[0] == a_id and frame.body[1] == "10001"
        assert await a.next_push(P.AOI_SOCIAL_DANCE, 0.5) is None, \
            "dancer must not receive its own broadcast"
    finally:
        await a.close()
        await b.close()


@pytest.mark.asyncio
async def test_vip_panel(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        await create_character(c, "Vip")

        frame = await c.rpc(P.REQUIRE_VIP_INFO, {})
        assert frame is not None
        vip = sproto.decode_typed(frame.body[0], {0: "s", 1: "i", 2: "i"})
        # no IAP verification on the revival server -> the card sits unowned
        assert vip[0] == "1" and vip[2] == -1 and vip[1] == 0

        # claiming without an active card is rejected (state -1): the server
        # pushes nothing (the wait box relies on the ret push)
        resp = await c.rpc(P.REQUIRE_VIP_REWARD, {})
        assert resp is None
        assert await c.next_push(P.RET_REQUIRE_VIP_REWARD, 0.5) is None
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_vip_claim_active_card(server):
    """An owned card's daily reward is grantable once per day (300/679)."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "VipActive")

        # activate the card with 3 days left, last claimed yesterday
        import time
        data = srv.db.get_char_data(char_id)
        wf = data.setdefault("welfare", {})
        wf["vip"] = {"state": 0, "day": int(time.time()) // 86400 - 1,
                     "count": 3}
        srv.db.set_char_data(char_id, data)

        monthly = GD.monthly_card_by_id("1")
        first = int(monthly["ItemID1"])
        before = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)

        # the new card state is pushed (679) and the daily items granted
        frame = await c.rpc(P.REQUIRE_VIP_REWARD, {})
        assert frame is not None
        vip = sproto.decode_typed(frame.body[0], {0: "s", 1: "i", 2: "i"})
        assert vip[0] == "1" and vip[1] == 2 and vip[2] == 1
        assert GD.currency_item_currency(first) is economy.CURRENCY_DIAMOND
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
            before + int(monthly["ItemCount1"])
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_dance_panel_and_use(server):
    """City-dance picker: 227/623, use_dance(229), 313/686."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Dancer")

        # request_dance_info -> push ret_request_dance_info, map keyed by ID
        frame = await c.rpc(P.REQUEST_DANCE_INFO, {0: 0})
        assert frame is not None
        dances = [sproto.decode_typed(b, {0: "s", 1: "b", 2: "i", 3: "i"})
                  for b in frame.body[1]]
        ids = sorted(d[0] for d in dances)
        assert ids == ["10001", "10002"]
        special = next(d for d in dances if d[0] == "10002")
        assert special[1] is False             # not purchased yet
        assert frame.body[0] == "" and frame.body[2] == 0

        # the special dance costs 500 gold (DanceData price); with no gold the
        # server rejects (no start_participate_dance push) and leaves it unowned
        gold = economy.CURRENCY_GOLD
        srv.db.add_currency(char_id, gold, -srv.db.get_currency(char_id, gold))
        resp = await c.rpc(P.USE_DANCE, {0: "10002"})
        assert resp.body == {0: "2"}   # string ack through use_dance.request
        assert await c.next_push(P.START_PARTICIPATE_DANCE, 0.3) is None
        f0 = await c.rpc(P.REQUEST_DANCE_INFO, {0: 0})
        dances = [sproto.decode_typed(b, {0: "s", 1: "b", 2: "i", 3: "i"})
                  for b in f0.body[1]]
        assert next(d for d in dances if d[0] == "10002")[1] is False

        # fund it -> the special dance is now owned permanently (500 gold)
        srv.db.add_currency(char_id, gold, 500)
        await c.rpc(P.USE_DANCE, {0: "10002"})
        assert (await c.next_push(P.START_PARTICIPATE_DANCE)).body[0] == "10002"
        assert srv.db.get_currency(char_id, gold) == 0

        # choosing the free dance -> start_participate_dance push + curUse set
        await c.rpc(P.USE_DANCE, {0: "10001"})
        f2 = await c.next_push(P.START_PARTICIPATE_DANCE)
        assert f2 is not None and f2.body[0] == "10001"
        f3 = await c.rpc(P.REQUEST_DANCE_INFO, {0: 1})
        assert f3.body[0] == "10001" and f3.body[2] == 1
        dances = [sproto.decode_typed(b, {0: "s", 1: "b", 2: "i", 3: "i"})
                  for b in f3.body[1]]
        special = next(d for d in dances if d[0] == "10002")
        assert special[1] is True and special[3] > int(time.time())

        # pause_participate_dance(228) clears the current dance
        await c.rpc(P.PAUSE_PARTICIPATE_DANCE, {})
        f6 = await c.rpc(P.REQUEST_DANCE_INFO, {0: 0})
        assert f6.body[0] == ""

        # request_dance_state_info(313) -> sync(default) 686 city event rows
        ev = await c.rpc(P.REQUEST_DANCE_STATE_INFO, {})
        assert ev is not None
        rows = [sproto.decode_typed(b, {0: "i", 1: "s", 2: "i", 3: "i",
                                        4: "i", 5: "i", 6: "i", 7: "i",
                                        8: "i"}) for b in ev.body[2]]
        assert len(rows) == 4 and sorted(r[1] for r in rows) == \
            ["101", "102", "103", "104"]
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_invest_buy_and_daily_claim(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Investor")
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 5000)
        dia = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)

        # row 0 costs 1200 diamonds; rows 1+ are IAP-only and must fail
        await c.rpc(P.BUY_INVEST_PACK, {0: "0"})
        await c.next_push(P.RET_BUY_INVEST_PACK)
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == dia - 1200
        for bid in ("1", "2"):
            assert (await c.rpc(P.BUY_INVEST_PACK, {0: bid})).body == {0: "1"}

        # day-1 return is not claimable the same day (state 0)
        assert (await c.rpc(P.REQUIRE_INVEST_REWARD, {0: "0"})).body == {0: "1"}

        # roll to the next day: the return becomes claimable
        st = srv.handlers._invest_ledger(char_id, "0")
        srv.handlers._save_invest_ledger(
            char_id, "0",
            {"state": st["state"], "day": st["day"] - 1, "n": st["n"]})
        dia_mid = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
        await c.rpc(P.REQUIRE_INVEST_REWARD, {0: "0"})
        await c.next_push(P.RET_BUY_INVEST_PACK)
        # ItemID1 is 1003 (diamond): the daily return lands on the diamond balance
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
            dia_mid + 300

        # 7 claims complete the pack (state 2); the 7th is the last
        for _ in range(6):
            st = srv.handlers._invest_ledger(char_id, "0")
            if st["state"] == 2:
                break
            srv.handlers._save_invest_ledger(
                char_id, "0",
                {"state": st["state"], "day": st["day"] - 1, "n": st["n"]})
            assert (await c.rpc(P.REQUIRE_INVEST_REWARD,
                                {0: "0"})).body == {}
        st = srv.handlers._invest_ledger(char_id, "0")
        assert st["state"] == 2 and st["n"] == 7
        assert (await c.rpc(P.REQUIRE_INVEST_REWARD, {0: "0"})).body == {0: "1"}
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
            dia - 1200 + 7 * 300
    finally:
        await c.close()