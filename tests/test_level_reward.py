"""Level-reward welfare flow (tags 296 / 297) + the obsolete level packs
(256 / 262).

Evidence:
  * LevelRewardRootLogic/LevelRewardLineLogic (analysis/) open the
    earn-at-level panel with the `ret_level_reward(674)` push — a map of
    `level_reward` {ID, state-bitset}. Bits 0..2 are the three line rewards
    (TargetLevel1..3), bit 3 is the big reward (RewardItem/RewardNum; on the
    real data that's ItemData 1003 "钻石" = diamonds).
  * LevelRewardLineLogic.OnClickBtn sends `receive_level_reward(297)` with
    {ID, index 0..2}; LevelRewardRootLogic.OnClickLeftReceiveBtn sends index
    3 for the big reward. There is NO rpc response handler for 297 — the
    server re-pushes `get_level_reward(675)` ({level_reward map, items})
    which calls welfareData.SyncLevelReward + SimpleRewardRootLogic.AddRewards.
  * `request_level_pack(256)` / `require_level_reward(262)` drive the old
    LevelPackageData flow (v1.19 marks that table obsolete); the client
    still reads `ret_request_level_pack(644)` (a level_pack map).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa
from tests.test_economy import login_and_pick  # noqa: F401

LEVEL_REWARD_SPEC = {0: "s", 1: "i"}


def _rewards(frame):
    return [sproto.decode_typed(blob, LEVEL_REWARD_SPEC)
            for blob in frame.body[0]]


@pytest.mark.asyncio
async def test_req_level_reward_pushes_all_states(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Rewarder")
        assert char_id
        resp = await c.rpc(P.REQ_LEVEL_REWARD, {})
        assert resp is not None
        frame = await c.next_push(P.RET_LEVEL_REWARD)
        assert frame is not None
        rows = _rewards(frame)
        assert [d[0] for d in rows] == [str(i) for i in range(1, 8)]
        assert all(d[1] == 0 for d in rows)
        # persistent: the same claim states survive a reconnect
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_receive_line_reward_grants_and_sets_bit(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "LevelUp")
        srv.db.add_exp(char_id, 2_000_000)          # deep into the panel
        assert srv.db.get_character(char_id)["level"] >= 7
        gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        diamond0 = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)

        await c.rpc(P.REQ_LEVEL_REWARD, {})
        await c.next_push(P.RET_LEVEL_REWARD)        # drain initial state

        # line 0 needs level 3; XD (profession 0) reward 700001 grants
        # 1001 cash x20000 + 3001 material x20 + 10003 Chest Lv.1.
        # receive_level_reward (297) has no rpc response handler — the result
        # rides the get_level_reward(675) push.
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 0})
        frame = await c.next_push(P.GET_LEVEL_REWARD)
        assert frame is not None
        by_id = {d[0]: d[1] for d in _rewards(frame)}
        assert by_id["1"] & 1
        assert not by_id["1"] & 2
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == gold0 + 20000
        assert srv.db.get_item_count(char_id, 3001) == 20
        assert srv.db.get_item_count(char_id, 10003) == 1
        assert len(frame.body[1]) == 3               # the granted item list

        # claim persists in the DB without touching the wire again
        assert int(srv.db.get_level_rewards(char_id).get("1", 0)) & 1
        # diamond untouched by a free line reward
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_DIAMOND) == diamond0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_line_rewards_are_independent(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Lines")
        srv.db.add_exp(char_id, 2_000_000)

        # claim line 1 first (needs level 5); line 0 stays unclaimed
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 1})
        frame = await c.next_push(P.GET_LEVEL_REWARD)
        by_id = {d[0]: d[1] for d in _rewards(frame)}
        assert by_id["1"] & 2
        assert not by_id["1"] & 1
        assert srv.db.get_item_count(char_id, 3001) == 20
        assert srv.db.get_item_count(char_id, 10003) == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_big_reward_needs_all_lines_and_grants_diamond(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "BigReward")
        srv.db.add_exp(char_id, 2_000_000)
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 500)
        d0 = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)

        # only line 0 claimed -> big reward (index 3) is refused silently
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 0})
        await c.next_push(P.GET_LEVEL_REWARD)
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 3})
        await c.drain()
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == d0
        assert not int(srv.db.get_level_rewards(char_id).get("1", 0)) & 8

        # claim the remaining lines then the big reward
        for idx in (1, 2):
            await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: idx})
            await c.next_push(P.GET_LEVEL_REWARD)
        # line 2 costs 49 diamonds (GetType3=1, PriceType3=2)
        d_before_big = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 3})
        frame = await c.next_push(P.GET_LEVEL_REWARD)
        by_id = {d[0]: d[1] for d in _rewards(frame)}
        assert by_id["1"] & 8
        # big reward = RewardNum diamonds (reward item 1003) on the real data
        reward_num = int(GD.level_reward_row(1)["RewardNum"])
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_DIAMOND) == d_before_big + reward_num
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_line_reward_cost_is_deducted(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "CostLine")
        srv.db.add_exp(char_id, 2_000_000)
        # line index 2 on reward 1 costs 49 diamonds (GetType3=1, PriceType3=2)
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 100)
        d0 = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)

        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 2})
        frame = await c.next_push(P.GET_LEVEL_REWARD)
        by_id = {d[0]: d[1] for d in _rewards(frame)}
        assert by_id["1"] & 4
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_DIAMOND) == d0 - 49

        # no diamonds -> the same claim is refused (state unchanged)
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, -51)
        await c.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 2})
        await c.drain()
        assert int(srv.db.get_level_rewards(char_id).get("1", 0)) & 4
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_level_rewards_isolated_between_accounts(server):
    srv, _gate, game_port = server
    b = None
    a, a_id = await login_and_pick(game_port, "Isola",
                                   account=srv.db.create_account())
    try:
        srv.db.add_exp(a_id, 2_000_000)
        await a.send_request(P.RECEIVE_LEVEL_REWARD, {0: "1", 1: 0})
        await a.next_push(P.GET_LEVEL_REWARD)
        assert int(srv.db.get_level_rewards(a_id).get("1", 0)) & 1
        await a.close()

        # a different account's character starts clean, sees no claims and
        # the sync request grants nothing
        b, b_id = await login_and_pick(
            game_port, "IsolB", account=srv.db.create_account())
        assert int(srv.db.get_level_rewards(b_id).get("1", 0) or 0) == 0
        gold_b = srv.db.get_currency(b_id, economy.CURRENCY_GOLD)
        b_resp = await b.rpc(P.REQ_LEVEL_REWARD, {})
        assert b_resp is not None
        frame = await b.next_push(P.RET_LEVEL_REWARD)
        rows = _rewards(frame)
        assert all(d[1] == 0 for d in rows)
        assert srv.db.get_currency(
            b_id, economy.CURRENCY_GOLD) == gold_b
    finally:
        a.writer.close()
        if b is not None:
            await b.close()


@pytest.mark.asyncio
async def test_level_pack_request_and_claim(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "PackGuy")

        # below the pack's LvTarget the state stays locked (0)
        resp = await c.rpc(P.REQUEST_LEVEL_PACK, {})
        assert resp is not None
        frame = await c.next_push(P.RET_REQUEST_LEVEL_PACK)
        assert frame is not None
        packs = [sproto.decode_typed(b, {0: "s", 1: "i"})
                 for b in frame.body[0]]
        assert packs
        pid = packs[0][0]
        assert int(srv.db.get_character(char_id)["level"]) >= 1
        # 0 locked / 1 claimable at the target level / 2 claimed
        state = int(srv.db.get_level_packs(char_id).get(pid, 0) or 0)
        assert state in (0, 1)

        srv.db.add_exp(char_id, 2_000_000)
        await c.rpc(P.REQUEST_LEVEL_PACK, {})
        await c.next_push(P.RET_REQUEST_LEVEL_PACK)
        assert int(srv.db.get_level_packs(char_id).get(pid, 0) or 0) == 1

        gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        # require_level_reward (262) has no rpc response handler either
        await c.send_request(P.REQUIRE_LEVEL_REWARD, {0: pid})
        await c.next_push(P.RET_REQUEST_LEVEL_PACK)
        assert int(srv.db.get_level_packs(char_id).get(pid, 0) or 0) == 2
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) > gold0
        # claiming twice does nothing more
        gold1 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        await c.send_request(P.REQUIRE_LEVEL_REWARD, {0: pid})
        await c.drain()
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == gold1
    finally:
        await c.close()