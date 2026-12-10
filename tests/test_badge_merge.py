"""Milestone 8: badge_merge (tag 199) — the BadgeMergeRootLogic flow.

Evidence from analysis/BadgeMergeRootLogic.cs: ClickMergeOne/All sends
{indexId, nextItemId(=source id+1, string), count}; a response state of 0 is
a success. Costs come from the SOURCE row's BadgeData: `UpgradeCount` copies
of badge N + `UpgradeCost` cash per merge -> one badge N+1.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa


@pytest.mark.asyncio
async def test_badge_merge_consumes_and_upgrades(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "BadgeSmith")
        # 8 copies of 50001 => 2x merge of 4 -> 2x 50002
        srv.db.add_item(char_id, 50001, 8)
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 500_000)
        index = srv.db.get_item_index(char_id, 50001)

        resp = await c.rpc(P.BADGE_MERGE,
                           {0: index, 1: "50002", 2: 2})
        assert resp.body[0] == 0
        assert srv.db.get_item_count(char_id, 50001) == 0
        assert srv.db.get_item_count(char_id, 50002) == 2
        # 2 merges of 50001 cost 2*UpgradeCost(100000) cash
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
            gold_before + 500_000 - 2 * 100_000
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_badge_merge_insufficient_copies_fails(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "ShortBadge")
        srv.db.add_item(char_id, 50001, 3)     # not enough for a single merge
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 500_000)
        index = srv.db.get_item_index(char_id, 50001)

        resp = await c.rpc(P.BADGE_MERGE,
                           {0: index, 1: "50002", 2: 1})
        assert resp.body[0] == 2
        assert srv.db.get_item_count(char_id, 50001) == 3
        assert srv.db.get_item_count(char_id, 50002) == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_badge_merge_rejects_non_paired_target(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "JumpBadge")
        srv.db.add_item(char_id, 50001, 8)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 500_000)
        index = srv.db.get_item_index(char_id, 50001)

        # 50001 must merge into 50002 only, never a further badge
        resp = await c.rpc(P.BADGE_MERGE,
                           {0: index, 1: "50003", 2: 1})
        assert resp.body[0] == 2
        assert srv.db.get_item_count(char_id, 50001) == 8
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_badge_merge_price_from_real_table(server):
    """BadgeData UpgradeCount/Cost must come from the APK table (4 / 100000)."""
    row = GD.badge_rows().get("50001")
    assert row is not None
    assert int(row["UpgradeCount"]) == 4
    assert int(row["UpgradeCost"]) == 100_000