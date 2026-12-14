"""Active guild-activity interactions: the guild-boss sub-panel
(open_guild_boss 233 -> ret 628), domin resource collection
(require_domin_rewards 312) and the guild scene entries
(enter_guild_boss_scene 194 / enter_domin_pk_scene 311).

Evidence (decompiled client):
  * GuildActivityRootLogic.OnClickOpenBtn sends open_guild_boss {id} and
    opens wait box 233; ret_open_guild_boss_handler(628) closes it and calls
    refershOpenBtn(guild_boss) — the guild_boss element {id, state, time,
    curNum, sort_item}.
  * DominInfoRootLogic.OnClickReward1Btn/2Btn sends require_domin_rewards
    {id, index 0/1, cost} when the building is owned (state==1); when `cost`
    is set the client pre-checks a top-up fee of ceil(remaining*Price/10000)
    and the server must re-verify and charge it.
  * GuildActivityRootLogic.OnClickStartBtn sends enter_guild_boss_scene {id}
    for a running guild boss; DominLineLogic.ClickTargetLine opens the
    domin-info page whose attack sends enter_domin_pk_scene {id}. The dev
    server starts the fight with an in-map npc spawn + countdown.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick  # noqa

BOSS_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "oa"}


@pytest.mark.asyncio
async def test_guild_membership_admin_and_leave(server):
    """Guild membership admin: req_seting_guild_appro {guildId, isNeedAppro}
    is leader-only; guild_leave {characterId} is sent only by NON-chief
    members (Guild.CanLeaveGuild() returns false for JOB_Chief) and the
    server answers with the ret_guild_leave (565) push {guildId, dismissTime}
    plus clears the char's guild row."""
    from tests.test_guild_economy import _new_guild
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "AdminSoc")
    db = srv.db
    try:
        # SetGuildNeedAppro -> {guildId, isNeedAppro}
        resp = await leader.rpc(P.REQ_SETING_GUILD_APPRO,
                                {0: guild_id, 1: True})
        assert resp.body[0] == 0
        assert db.get_guild(guild_id)["is_need_appro"] == 1
        resp = await leader.rpc(P.REQ_SETING_GUILD_APPRO,
                                {0: guild_id, 1: False})
        assert resp.body[0] == 0
        assert db.get_guild(guild_id)["is_need_appro"] == 0
        # a non-leader member cannot change the policy
        resp = await member.rpc(P.REQ_SETING_GUILD_APPRO,
                                {0: guild_id, 1: True})
        assert resp.body[0] == 2

        # member leaves -> ret_guild_leave push {guildId, dismissTime}
        await member.send_request(P.GUILD_LEAVE, {0: member_id})
        frame = await member.next_push(P.RET_GUILD_LEAVE)
        assert frame is not None
        assert frame.body[0] == guild_id
        assert frame.body[1] == 0
        assert db.get_guild_by_member(member_id) is None
        assert db.get_guild_member(guild_id, member_id) is None
        # the leader stays in the guild
        assert db.get_guild_member(guild_id, leader_id) is not None
    finally:
        await leader.close()
        await member.close()


@pytest.mark.asyncio
async def test_open_guild_boss_subpanel(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "BossOpener")
    try:
        await c.send_request(P.GUILD_CREATE, {0: "OpenGang"})
        await c.next_push(P.RET_GUILD_CREATE)
        # 233 -> 628: ok + the requested boss's guild_boss element
        await c.rpc(P.OPEN_GUILD_BOSS, {0: "1001"})
        frame = await c.next_push(P.RET_OPEN_GUILD_BOSS)
        assert frame is not None
        assert frame.body[0] is True
        boss = sproto.decode_typed(frame.body[1], BOSS_SPEC)
        assert boss[0] == "1001"
        assert boss[1] in (0, 1)     # state 1 when the schedule window is open
        assert boss[4] == []         # empty damage ranking
        # unknown id -> ok = false and no guild_boss element
        await c.rpc(P.OPEN_GUILD_BOSS, {0: "999999"})
        frame = await c.next_push(P.RET_OPEN_GUILD_BOSS)
        assert frame is not None
        assert frame.body[0] is False
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_require_domin_rewards_collects_owned_building(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "DomCollect")
    try:
        await c.send_request(P.GUILD_CREATE, {0: "DomGang"})
        await c.next_push(P.RET_GUILD_CREATE)
        guild = srv.db.get_guild_by_member(char_id)
        now = int(time.time())
        # the guild owns building 1; resource 1 started 500 s ago
        srv.db.set_dominium(1, state=1, guild_id=guild["id"],
                            guild_name="DomGang", server_id=char_id,
                            donmin_time=now - 1200, end_time=now + 1200)
        srv.db._conn.execute(
            "UPDATE dominium SET res_time1 = ? WHERE id = 1",
            (now - 500,))
        srv.db._conn.commit()
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        # 312 {id, index 0, cost false}: grants the 500 // Speed1(50) = 10
        # cash that has accumulated
        await c.rpc(P.REQUIRE_DOMIN_REWARDS, {0: "1", 1: 0, 2: False})
        gold_after = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        assert gold_after == gold_before + 10
        # the collector is re-sent to the map (panel refresh)
        assert await c.next_push(P.RET_DOMIN_INFO, timeout=1.0) is not None
        # a second collect is a no-op (the 500 s have been banked)
        gold_mid = gold_after
        await c.rpc(P.REQUIRE_DOMIN_REWARDS, {0: "1", 1: 0, 2: False})
        gold_after2 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        assert gold_after2 == gold_mid

        # buyout path: cost=true charges the remaining-amount fee
        # remaining = 150000 (full cap) * Price1(7) / 10000 = ceil(105)
        srv.db._conn.execute(
            "UPDATE dominium SET res_time1 = ? WHERE id = 1",
            (int(time.time()),))     # reset accumulation to zero
        srv.db._conn.commit()
        srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 500)
        ingot_before = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)
        await c.rpc(P.REQUIRE_DOMIN_REWARDS, {0: "1", 1: 0, 2: True})
        ingot_after = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)
        assert ingot_before - ingot_after == 105

        # a building the guild does NOT own stays untouched
        srv.db.set_dominium(2, state=1, guild_id=guild["id"] + 999,
                            guild_name="Other", server_id=777,
                            donmin_time=now, end_time=now + 1200)
        await c.rpc(P.REQUIRE_DOMIN_REWARDS, {0: "2", 1: 0, 2: False})
        assert srv.db.dominium(2)["res_count1"] == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_guild_scene_entries_spawn_guard(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "SceneEnter")
    try:
        # discard the world-entry NPC spawns pushed on login
        c.pushes.clear()
        await c.drain(quiet=0.2)
        c.pushes.clear()
        # guild boss scene: spawns the real BossID npc + a countdown push
        await c.rpc(P.ENTER_GUILD_BOSS_SCENE, {0: "1001"})
        npc = await c.next_push(P.NPC_CREATE, timeout=1.0)
        assert npc is not None
        cd = await c.next_push(P.COUNT_DOWN, timeout=1.0)
        assert cd is not None
        await c.drain(quiet=0.2)
        c.pushes.clear()
        # domin PK scene: same shape
        await c.rpc(P.ENTER_DOMIN_PK_SCENE, {0: "1"})
        npc = await c.next_push(P.NPC_CREATE, timeout=1.0)
        assert npc is not None
        cd = await c.next_push(P.COUNT_DOWN, timeout=1.0)
        assert cd is not None
        await c.drain(quiet=0.2)
        c.pushes.clear()
        # unknown ids are rejected without any pushes
        await c.rpc(P.ENTER_GUILD_BOSS_SCENE, {0: "999999"})
        assert await c.next_push(P.NPC_CREATE, timeout=0.6) is None
    finally:
        await c.close()