"""Milestone 8: equip_inhert (tag 184) — the InhertUIRootLogic flow.

Evidence from analysis/InhertUIRootLogic.cs: ClickInhertBtn sends
{containertype1(1), indexId1(0), containertype2(3), indexId2(2)}; a response
state of 0 updates both GameItems in place (item1 tag 3 / item2 tag 4).
costCoinsN == 1: the cash fee equals the number of upgrade levels gained.
The v1.19 EXP-curve (EquipData.GetUpgradeLevelByExp) is not replicated — the
server transfers the source's whole stored upgrade `level` onto the target
and consumes the source (documented divergence, see FEATURE_COVERAGE.md).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa


@pytest.mark.asyncio
async def test_inherit_transfers_levels_and_consumes_source(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Inheritor")
        # two weapons (equip slot subtype 0)
        srv.db.add_item(char_id, 10001, 1)
        srv.db.add_item(char_id, 10101, 1)
        srv.db.set_item_attr(char_id, 10001, level=5)   # source upgrade level
        srv.db.set_item_attr(char_id, 10101, level=0)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 1000)
        src = srv.db.get_item_index(char_id, 10001)
        dst = srv.db.get_item_index(char_id, 10101)
        cash_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.EQUIP_INHERT,
                           {0: src, 1: 0, 2: dst, 3: 0})
        assert resp.body[0] == 0
        assert resp.body[1] == 0
        assert resp.body[2] == 0
        # source consumed, target levelled, 5 gold charged (costCoinsN==1)
        assert srv.db.get_item_count(char_id, 10001) == 0
        assert srv.db.get_item_count(char_id, 10101) == 1
        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs[10101].get("level", 0)) == 5
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == cash_before - 5
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_inherit_rejects_cross_slot(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "WrongSlot")
        srv.db.add_item(char_id, 10001, 1)  # weapon (subtype 0)
        srv.db.add_item(char_id, 10002, 1)  # helmet (subtype 1)
        srv.db.set_item_attr(char_id, 10001, level=3)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 1000)
        src = srv.db.get_item_index(char_id, 10001)
        dst = srv.db.get_item_index(char_id, 10002)

        resp = await c.rpc(P.EQUIP_INHERT,
                           {0: src, 1: 0, 2: dst, 3: 0})
        assert resp.body[0] == 2
        assert srv.db.get_item_count(char_id, 10001) == 1
        assert int(srv.db.list_item_attrs(char_id).get(
            10002, {}).get("level", 0)) == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_inherit_rejects_empty_source(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "NoLevels")
        srv.db.add_item(char_id, 10001, 1)
        srv.db.add_item(char_id, 10101, 1)   # both level 0
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 1000)
        src = srv.db.get_item_index(char_id, 10001)
        dst = srv.db.get_item_index(char_id, 10101)

        resp = await c.rpc(P.EQUIP_INHERT,
                           {0: src, 1: 0, 2: dst, 3: 0})
        assert resp.body[0] == 2
        assert srv.db.get_item_count(char_id, 10001) == 1
    finally:
        await c.close()