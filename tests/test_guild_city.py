"""Guild activity panes: guild city map (319/689), city domination
(310/684), guild activity panel (195/599), city damage ranking (318/688)
and the city reward claim (320/690).

Evidence (decompiled client):
  * NewMapUIRootLogic opens the guild WorldMapRoot + wait box 319 and sends
    request_guild_map_info; ret_request_guild_map_info(689) carries one
    guild_map_info {id, guildId, guildName, guildIcon, requireState, state}
    per GuildCaptureData node (read_map keyed by id). GuildCityItemLogic
    renders state==1 as captured (enter button), guildId==my guild with
    requireState 1/2 as reward claimable/claimed.
  * NewActivityUIRootLogic opens DominPageRoot + wait box 310 and sends
    request_domin_info; ret_domin_info(684) carries domin_infos (map keyed
    by building id) + the dominating characters (map). DominInfoRootLogic
    renders state 0 = unowned (attack button), 1 = owned (collect/grab).
  * GuildActivityRootLogic.RefershBossInfo opens wait box 195 and sends
    request_guild_boss; ret_request_guild_boss(599) carries the guild_boss
    map (id/state/time/curNum/sort_item), the player's `level`, the
    dance_state_info and the guild_map_info; the boss line shows the local
    GuildBossData schedule and is flagged warning until state==1.
  * FunctionBtnRootLogic opens CityDamageRoot + wait box 318 (the current
    map's NodeId) and request_guild_map_domine_top; the 688 push closes it.
  * GuildCityItemLogic.OnClickBtn sends request_guild_map_reward(320) when
    its own guild captured the node and requireState==1; the 690 push {id,
    state} updates the row.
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

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_economy import (decode_object_array,  # noqa
                                login_and_pick)  # noqa

MAP_SPEC = {0: "s", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i"}
BOSS_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "oa"}
DOMIN_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "i", 5: "i", 6: "i", 7: "i",
              8: "i", 9: "i", 10: "i", 11: "i", 12: "i"}


def _rows(frame, spec, field=0):
    return [sproto.decode_typed(b, spec) for b in frame.body[field]]


@pytest.mark.asyncio
async def test_guild_city_panels_match_tables(server):
    srv, _gate, game_port = server
    try:
        c, _char_id = await login_and_pick(game_port, "GuildCity")

        # -- 319/689: every GuildCaptureData node reported, none captured
        frame = await c.rpc(P.REQUEST_GUILD_MAP_INFO, {})
        rows = _rows(frame, MAP_SPEC)
        assert [r[0] for r in rows] == \
            [str(r["ID"]) for r in GD.guild_capture_rows()]
        assert all(r[1] == 0 for r in rows)          # guildId 0 = unowned
        # GuildCityItemLogic.UpdateInfo keys the ENTER button on state==1
        # (OnClickBtn's OKCancelBox -> enter_guild_city_scene), so every
        # unowned node is capturable (1); captured nodes report state 2.
        assert all(r[5] == 1 for r in rows)          # state 1 = capturable

        # -- 310/684: every DominData building reported, all unowned
        frame = await c.rpc(P.REQUEST_DOMIN_INFO, {})
        rows = _rows(frame, DOMIN_SPEC)
        assert [r[0] for r in rows] == \
            [str(r["ID"]) for r in GD.domin_rows()]
        assert all(r[8] == 0 for r in rows)          # state 0 = unowned
        assert all(rows[i][1] == int(d["DominantMax"])   # building control
                   for i, d in enumerate(GD.domin_rows()))

        # -- 195/599: every GuildBossData row + guild level + the city map
        frame = await c.rpc(P.REQUEST_GUILD_BOSS, {})
        bosses = _rows(frame, BOSS_SPEC)
        assert [b[0] for b in bosses] == \
            [str(r["ID"]) for r in GD.guild_boss_rows()]
        # 599 body carries level (field 2) and guild_map_info (field 4)
        assert frame.body[2] == 0                    # no guild -> level 0
        map_rows = _rows(frame, MAP_SPEC, field=4)
        assert [m[0] for m in map_rows] == \
            [str(r["ID"]) for r in GD.guild_capture_rows()]

        # -- 318/688: city damage ranking is empty on a fresh server
        frame = await c.rpc(P.REQUEST_GUILD_MAP_DOMINE_TOP, {0: "101"})
        assert frame.body[0] == [] and frame.body[1] == []
        assert frame.body[2] == -1 and frame.body[4] == -1

        # -- 320/690: no guild -> no reward push (nothing claimable)
        frame = await c.rpc(P.REQUEST_GUILD_MAP_REWARD, {0: "101"})
        assert frame is None
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_domin_capture_by_guild(server):
    """Killing a domin building's guard hands the building to the killer's
    guild (enter_domin_pk_scene 311 -> guard death -> owned row + the
    sample_activity_result(685) win push). Unowned rows list state 0 and the
    challenge button stays available; after the capture the row is owned with
    the capturing guild id."""
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "CityDomin")
    await a.rpc(P.GUILD_CREATE, {0: "SteelGuild"})
    did = str(GD.domin_rows()[0]["ID"])
    # unowned -> attackable
    frame = await a.rpc(P.REQUEST_DOMIN_INFO, {})
    rows = [sproto.decode_typed(e, DOMIN_SPEC)
            for e in decode_object_array(frame.body[0])]
    assert any(r[0] == did and r[8] == 0 for r in rows)
    # capture fight: the building's guard (NpcData kind 3) spawns + countdown
    before = set(srv.world.npcs.get(economy.MAIN_CITY_MAP, {}).keys())
    await a.rpc(P.ENTER_DOMIN_PK_SCENE, {0: did})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values()
        if n.kind == 3 and n.npc_id not in before]
    assert guards, "the domin guard must spawn on the current map"
    guard = guards[-1]
    guard.hp = 1
    await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    # the kill wins the building for the attacker's guild
    state = srv.db.dominium(int(did))
    assert state and state["state"] == 1, state
    assert srv.db.get_guild(state["guild_id"])["name"] == "SteelGuild"
    assert state["server_id"] == a_id
    # the win frame rides the killer's session
    win = await a.next_push(P.SAMPLE_ACTIVITY_RESULT, 2.0)
    assert win is not None
    assert win.body[0] and win.body[2] == did
    # the panel now lists the building owned by the guild
    frame = await a.rpc(P.REQUEST_DOMIN_INFO, {})
    rows = [sproto.decode_typed(e, DOMIN_SPEC)
            for e in decode_object_array(frame.body[0])]
    row = next(r for r in rows if r[0] == did)
    assert row[8] == 1 and row[9] == state["server_id"], row
    await a.close()


@pytest.mark.asyncio
async def test_domin_rewards_collect_accrued(server):
    """A guild that owns a domin building collects the accrued resource by
    sending require_domin_rewards(312) {id, index 0/1, cost=false}: the
    server counts (now - res_time)/Speed against the building's Total,
    grants the Resource item (real ItemData, gold here), fires the reward
    tips push and resets the counters."""
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "CityCollect")
    await a.rpc(P.GUILD_CREATE, {0: "CollectGuild"})
    did = str(GD.domin_rows()[0]["ID"])
    did_n = int(did)
    before = set(srv.world.npcs.get(economy.MAIN_CITY_MAP, {}).keys())
    await a.rpc(P.ENTER_DOMIN_PK_SCENE, {0: did})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values()
        if n.kind == 3 and n.npc_id not in before]
    assert guards, "the domin guard must spawn on the current map"
    guard = guards[-1]
    guard.hp = 1
    await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    state = srv.db.dominium(did_n)
    assert state and state["state"] == 1
    # flush the buffered capture broadcast so the next request reads fresh
    await a.drain()

    drow = GD.domin_by_id(did)
    total1 = int(drow["Total1"])
    speed1 = int(drow["Speed1"])
    # backdate res_time1 so the full Total1 has accrued
    now = int(time.time())
    srv.db._conn.execute(
        "UPDATE dominium SET res_time1 = ? WHERE id = ?",
        (now - total1 * speed1, did_n))
    srv.db._conn.commit()

    # the panel row carries the backdated res_time1 (field 4) so the client's
    # count formula (res_count + (now-res_time)/Speed) shows the full Total
    frame = await a.rpc(P.REQUEST_DOMIN_INFO, {})
    rows = [sproto.decode_typed(e, DOMIN_SPEC)
            for e in decode_object_array(frame.body[0])]
    row = next(r for r in rows if r[0] == did)
    assert row[8] == 1 and row[5] == 0 and row[4] < now \
        and row[4] <= now - total1 * speed1, row

    gold_before = srv.db.get_currency(a_id, economy.CURRENCY_GOLD)
    await a.rpc(P.REQUIRE_DOMIN_REWARDS, {0: did, 1: 0, 2: False})
    tips = await a.next_push(P.SHOW_REWARD_ITEMS_TIPS, 2.0)
    assert tips is not None, "collect grants the reward-tips push"
    assert srv.db.get_currency(a_id, economy.CURRENCY_GOLD) == \
        gold_before + total1
    # counters reset; a fresh claim accrues from (approximately) now
    await a.drain()
    frame = await a.rpc(P.REQUEST_DOMIN_INFO, {})
    rows = [sproto.decode_typed(e, DOMIN_SPEC)
            for e in decode_object_array(frame.body[0])]
    row = next(r for r in rows if r[0] == did)
    assert row[5] == 0 and now - row[4] < 5, row
    await a.close()


@pytest.mark.asyncio
async def test_domin_rewards_buyout_pays_full_total(server):
    """The costing claim require_domin_rewards {cost=true} tops the resource
    up to its full Total and grants the WHOLE lot (the client's confirm
    dialog shows item x Total1), charging ingots for the missing remainder.
    A fresh capture has accrued 0, so the full Total1 is paid for."""
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "CityBuyout")
    await a.rpc(P.GUILD_CREATE, {0: "BuyoutGuild"})
    did = str(GD.domin_rows()[0]["ID"])
    did_n = int(did)
    before = set(srv.world.npcs.get(economy.MAIN_CITY_MAP, {}).keys())
    await a.rpc(P.ENTER_DOMIN_PK_SCENE, {0: did})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values()
        if n.kind == 3 and n.npc_id not in before]
    assert guards
    guard = guards[-1]
    guard.hp = 1
    await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    state = srv.db.dominium(did_n)
    assert state and state["state"] == 1

    drow = GD.domin_by_id(did)
    total1 = int(drow["Total1"])
    price1 = int(drow["Price1"])
    fee = (total1 * price1 + 9999) // 10000
    assert fee > 0
    # a fresh character owns no ingots; fund the buy-out fee
    srv.db.add_currency(a_id, economy.CURRENCY_INGOT, 1000)
    ingot_before = srv.db.get_currency(a_id, economy.CURRENCY_INGOT)
    gold_before = srv.db.get_currency(a_id, economy.CURRENCY_GOLD)
    await a.rpc(P.REQUIRE_DOMIN_REWARDS, {0: did, 1: 0, 2: True})
    assert srv.db.get_currency(a_id, economy.CURRENCY_INGOT) == \
        ingot_before - fee
    assert srv.db.get_currency(a_id, economy.CURRENCY_GOLD) == \
        gold_before + total1
    await a.close()


@pytest.mark.asyncio
async def test_domin_capture_requires_guild(server):
    """A guildless killer cannot hold a building: the guard dies and the
    building stays unowned (the guard respawns)."""
    srv, _gate, game_port = server
    a, _a_id = await login_and_pick(game_port, "LoneDomin")
    did = str(GD.domin_rows()[0]["ID"])
    before = set(srv.world.npcs.get(economy.MAIN_CITY_MAP, {}).keys())
    await a.rpc(P.ENTER_DOMIN_PK_SCENE, {0: did})
    guards = [n for n in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {}).values()
        if n.kind == 3 and n.npc_id not in before]
    assert guards
    guard = guards[-1]
    guard.hp = 1
    await a.rpc(P.ATTACK_LOCAL_NPC, {0: guard.npc_id, 1: "1"})
    state = srv.db.dominium(int(did))
    assert state is None or not state["state"]
    # the respawned guard is present on the map again
    assert guard.npc_id in srv.world.npcs.get(
        economy.MAIN_CITY_MAP, {})
    await a.close()