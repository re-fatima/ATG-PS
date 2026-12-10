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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa

MAP_SPEC = {0: "s", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i"}
BOSS_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "oa"}
DOMIN_SPEC = {0: "s", 1: "i", 2: "i", 3: "i", 4: "i", 5: "i", 6: "i", 7: "i",
              8: "i", 9: "i", 10: "i", 11: "i", 12: "i"}


def _rows(frame, spec, field=0):
    return [sproto.decode_typed(b, spec) for b in frame.body[field]]


@pytest.mark.asyncio
async def test_guild_city_panels_match_tables(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        await create_character(c, "GuildCity")

        # -- 319/689: every GuildCaptureData node reported, none captured
        await c.rpc(P.REQUEST_GUILD_MAP_INFO, {})
        frame = await c.next_push(P.RET_REQUEST_GUILD_MAP_INFO)
        assert frame is not None
        rows = _rows(frame, MAP_SPEC)
        assert [r[0] for r in rows] == \
            [str(r["ID"]) for r in GD.guild_capture_rows()]
        assert all(r[1] == 0 for r in rows)          # guildId 0 = unowned
        assert all(r[5] == 0 for r in rows)          # state 0 = unconquered

        # -- 310/684: every DominData building reported, all unowned
        await c.rpc(P.REQUEST_DOMIN_INFO, {})
        frame = await c.next_push(P.RET_DOMIN_INFO)
        assert frame is not None
        rows = _rows(frame, DOMIN_SPEC)
        assert [r[0] for r in rows] == \
            [str(r["ID"]) for r in GD.domin_rows()]
        assert all(r[8] == 0 for r in rows)          # state 0 = unowned
        assert all(rows[i][1] == int(d["DominantMax"])   # building control
                   for i, d in enumerate(GD.domin_rows()))

        # -- 195/599: every GuildBossData row + guild level + the city map
        await c.rpc(P.REQUEST_GUILD_BOSS, {})
        frame = await c.next_push(P.RET_REQUEST_GUILD_BOSS)
        assert frame is not None
        bosses = _rows(frame, BOSS_SPEC)
        assert [b[0] for b in bosses] == \
            [str(r["ID"]) for r in GD.guild_boss_rows()]
        # 599 body carries level (field 2) and guild_map_info (field 4)
        assert frame.body[2] == 0                    # no guild -> level 0
        map_rows = _rows(frame, MAP_SPEC, field=4)
        assert [m[0] for m in map_rows] == \
            [str(r["ID"]) for r in GD.guild_capture_rows()]

        # -- 318/688: city damage ranking is empty on a fresh server
        await c.rpc(P.REQUEST_GUILD_MAP_DOMINE_TOP, {0: "101"})
        frame = await c.next_push(P.RET_GUILD_MAP_DOMINE_TOP)
        assert frame is not None
        assert frame.body[0] == [] and frame.body[1] == []
        assert frame.body[2] == -1 and frame.body[4] == -1

        # -- 320/690: no guild -> the claim is a quiet no-op (no push)
        await c.rpc(P.REQUEST_GUILD_MAP_REWARD, {0: "101"})
        assert await c.next_push(P.RET_GUILD_MAP_REWARD, timeout=0.5) is None
    finally:
        await c.close()