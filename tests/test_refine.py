"""Milestone 8: equip_refine (tag 183) — the equip-strengthen (星级强化) system.

Evidence-backed from analysis/RefineUIRootLogic.cs OnClickRefineUpgradeBtn
(request fields Id/preId/curId/partId/level/safe) and the RefineData table
(Chance/Safty/Cost rows) extracted from the v1.19 Data.bundle. The server
charges the material/money costs, rolls the RefineData Chance %, persists
per-part levels under the character's data JSON and replies with
{state, partId, level, allstar} (SprotoType equip_refine.response).
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import (create_character, register_and_login)  # noqa


async def logged_in_char(server, name="Refiner"):
    """Gate-free: login on the game port, create a character."""
    _srv, _gate, game_port = server
    c = await _connect(game_port)
    await register_and_login(c, game_port)
    char_id = await create_character(c, name)
    return c, char_id


def grant_resources(srv, char_id, gold=0, items=()):
    db = srv.db
    if gold:
        db.add_currency(char_id, economy.CURRENCY_GOLD, gold)
    for item_id, count in items:
        db.add_item(char_id, item_id, count)


@pytest.mark.asyncio
async def test_refine_success_persists_level_and_allstar(server):
    srv, _gate, _game_port = server
    c, char_id = await logged_in_char(server)
    try:
        # RefineData part 1 (neck) upgrade 0->1 safe: MoneyCost 100000 gold.
        grant_resources(srv, char_id, gold=200_000,
                        items=[(4001, 10), (4002, 10), (4003, 10)])
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.EQUIP_REFINE,
                           {0: "2", 1: "", 2: "1", 3: 1, 4: 1, 5: True})
        assert resp.body[0] == 0, "safe refine must succeed"
        assert resp.body[1] == 1       # partId
        assert resp.body[2] == 1       # level
        assert resp.body[3] == 1       # allstar (only part 1 upgraded)

        levels = srv.db.get_refine_levels(char_id)
        assert levels.get("1") == 1
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == before - 100_000

        # second part (ring1) -> allstar grows to 2
        resp = await c.rpc(P.EQUIP_REFINE,
                           {0: "5", 1: "", 2: "4", 3: 2, 4: 1, 5: True})
        assert resp.body[0] == 0
        assert resp.body[3] == 2
        assert srv.db.get_refine_levels(char_id).get("2") == 1
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_refine_failure_when_materials_insufficient(server):
    srv, _gate, _game_port = server
    c, char_id = await logged_in_char(server, "PoorRefiner")
    try:
        # Enough gold but NO refine materials (item 4001) -> must fail while
        # leaving the part at level 0 and the money untouched.
        grant_resources(srv, char_id, gold=500_000)
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.EQUIP_REFINE,
                           {0: "2", 1: "", 2: "1", 3: 1, 4: 1, 5: False})
        assert resp.body[0] == 2, "missing materials -> state 2"
        assert resp.body[1] == 1
        assert resp.body[2] == 0          # stays at level 0
        assert srv.db.get_refine_levels(char_id).get("1", 0) == 0
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == before, "nothing should be spent"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_refine_bonus_feeds_character_attributes(server):
    """RefineData Stat/Value rows must become part of the character's real
    combat attributes (the HUD/panel attrs the server pushes)."""
    srv, _gate, _game_port = server
    c, char_id = await logged_in_char(server, "Buffed")
    try:
        grant_resources(srv, char_id, gold=500_000,
                        items=[(4001, 10), (4003, 10)])
        base_attrs, _ = GD.character_attributes(1, 0, [], None)
        resp = await c.rpc(P.EQUIP_REFINE,
                           {0: "2", 1: "", 2: "1", 3: 1, 4: 1, 5: True})
        assert resp.body[0] == 0

        # part 1 at lvl 1 (ID 2): Stat1 1001 atk +130, Stat2 1002 hp +7815,
        # Stat3 1005 dge +45, Stat4 1006 cri +210 (profession 0)
        attrs, _ = GD.character_attributes(
            1, 0, [], None, refine=srv.db.get_refine_levels(char_id))
        rd = GD.refine_data(1, 1, 0)
        assert rd is not None
        assert attrs["atk"] == base_attrs["atk"] + int(rd["Value1"])
        assert attrs["hp"] == base_attrs["hp"] + int(rd["Value2"])
        assert attrs["cri"] == base_attrs["cri"] + int(rd["Value4"])
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_refine_rejects_bad_part(server):
    srv, _gate, _game_port = server
    c, char_id = await logged_in_char(server, "OddRefiner")
    try:
        grant_resources(srv, char_id, gold=100_000, items=[(4001, 10)])
        resp = await c.rpc(P.EQUIP_REFINE,
                           {0: "2", 1: "", 2: "1", 3: 9, 4: 1, 5: True})
        assert resp.body[0] == 2         # unknown part rejected
        assert srv.db.get_refine_levels(char_id).get("9", 0) == 0
    finally:
        await c.close()