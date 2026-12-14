"""equip_inhert (tag 184) — the InhertUIRootLogic flow (v235 EXP curve).

Evidence from analysis/InhertUIRootLogic.cs: ClickInhertBtn sends
{containertype1(1), indexId1(0), containertype2(3), indexId2(2)}; a response
state of 0 updates both GameItems in place (item1 tag 3 / item2 tag 4).
The fee is costCoinsN == 1 gold per EXP point consumed and the levels the
target gains come from EquipData.GetUpgradeLevelByExp(levelUpItem.ItemLevel,
levelDownItem.Parm[0]) — the source's stored upgrade EXP (gameitem.parm[0]),
not its raw level.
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


@pytest.mark.asyncio
async def test_inherit_moves_exp_and_preserves_source(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Inheritor")
        # two weapons (equip slot subtype 0)
        srv.db.add_item(char_id, 10001, 1)
        srv.db.add_item(char_id, 10101, 1)
        # A level-5 source implies it spent total_exp(0..5) == 9 upgrade EXP
        # (EquipmentUpgradeData LevelupParameterK/B for part 0). Pre-EXP items
        # level straight to 5; the server derives the implied EXP.
        exp_to_lv5 = GD.upgrade_exp_for_levels(0, 0, 5)
        assert exp_to_lv5 == 9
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
        # BOTH items survive: the target took the exp (+9 -> level 5),
        # the source dropped to level 0 with its exp emptied, and the
        # exp-converted fee (costCoinsN == 1 gold per exp used) was charged.
        assert srv.db.get_item_count(char_id, 10001) == 1
        assert srv.db.get_item_count(char_id, 10101) == 1
        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs[10101].get("level", 0)) == 5
        assert int((attrs[10101].get("parm") or [0])[0]) == exp_to_lv5
        assert int(attrs[10001].get("level", 0)) == 0
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == cash_before - exp_to_lv5
        # the response carries both refreshed gameitems (client re-syncs them)
        it1 = sproto.decode_typed(sproto.as_bytes(resp.body[3]),
                                  {3: "i", 5: "i", 7: "ia"})
        it2 = sproto.decode_typed(sproto.as_bytes(resp.body[4]),
                                  {3: "i", 5: "i", 7: "ia"})
        assert it1[3] == 0          # donor level 0
        assert it2[3] == 5          # target level 5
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
async def test_inherit_pack_weapon_pairs_with_same_slot(server):
    """IAP-pack weapons (10407/20407) are real EquipData position-0 rows that
    shipped OUTSIDE the curated REAL_WEAPONS set, so they used to carry no
    subtype. InhertUIRootLogic groups candidates by ItemData.SubType ('0' =
    weapon, same as a starting weapon), so the server must pair them too."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "PackSrc")
        srv.db.add_item(char_id, 10407, 1)   # big-pack weapon (position 0)
        srv.db.add_item(char_id, 10001, 1)   # curated weapon, same slot
        srv.db.set_item_attr(char_id, 10407, level=1)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 1000)
        src = srv.db.get_item_index(char_id, 10407)
        dst = srv.db.get_item_index(char_id, 10001)

        resp = await c.rpc(P.EQUIP_INHERT,
                           {0: src, 1: 0, 2: dst, 3: 0})
        assert resp.body[0] == 0
        assert srv.db.get_item_count(char_id, 10407) == 1
        assert srv.db.get_item_count(char_id, 10001) == 1
        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs[10001].get("level", 0)) == 1
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_equip_iap_pack_weapon(server):
    """Equipping an IAP-pack weapon (10407, slot 0) must not crash the
    handler (idef['slot'] used to KeyError on the un-curated row)."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "PackWeap")
        srv.db.add_item(char_id, 10407, 1)
        idx = srv.db.get_item_index(char_id, 10407)
        resp = await c.rpc(P.EQUIP_ITEM, {0: idx})
        assert resp.body[0] == 0
        assert srv.db.get_equipped(char_id, 0) == 10407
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