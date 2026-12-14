"""equip_enhance (tag 167) — the EnhanceUIRootLogic "强化" flow.

Evidence from analysis/EnhanceUIRootLogic.cs:
  * OnClickUpLevelBtn sends {indexId} (one level),
    OnClickAllLevelBtn sends {indexId, level} (the max affordable target).
  * Costs are EquipData.GetUpgradeExpValByLevel (enhance material ItemData
    3001 "零散配件", one unit per exp) + GetUpgradeMoneyByQualityAndLevel
    (gold), replicas in game_data.upgrade_*_cost against the real
    EquipmentUpgradeData table.
  * The client caps enhance level at the character's level.
  * There is NO response handler wired for equip_enhance: the result reaches
    the client through update_item.gameitem.level, whose handler calls
    SetEquipEnhanceLevel(subType, level). parm[0] accumulates the upgrade EXP
    that equip_inhert later transfers.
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
async def test_enhance_single_level_deducts_material_and_gold(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Enhancer")
        srv.db.add_item(char_id, 10001, 1)            # LVL1 weapon (part 0)
        srv.db.add_item(char_id, 3001, 100)           # enhance material
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 200_000)
        idx = srv.db.get_item_index(char_id, 10001)
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        mat_before = srv.db.get_item_count(char_id, 3001)

        # single-level: the client sends just the indexId (OnClickUpLevelBtn)
        resp = await c.rpc(P.EQUIP_ENHANCE, {0: idx})
        assert resp.body[0] == 0

        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs[10001].get("level", 0)) == 1
        # 0->1 costs 1 exp (LevelupParameterB) and floor(MoneyB) == 5000 gold
        assert int(attrs[10001]["parm"][0]) == 1
        assert srv.db.get_item_count(char_id, 3001) == mat_before - 1
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == gold_before - 5000
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enhance_all_to_target_level(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "EnhanceAll")
        srv.db.add_exp(char_id, 2_000_000)   # level >= 3 (enhance cap = level)
        srv.db.add_item(char_id, 10001, 1)
        srv.db.add_item(char_id, 3001, 10_000_000)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 20_000_000_000)
        idx = srv.db.get_item_index(char_id, 10001)
        exp_0_3 = GD.upgrade_exp_for_levels(0, 0, 3)     # 1 + 1 + 2 = 4
        gold_0_3 = GD.upgrade_money_for_levels(0, 0, 3)  # 5k+10k+15k = 30k
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.EQUIP_ENHANCE, {0: idx, 1: 3})
        assert resp.body[0] == 0

        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs[10001].get("level", 0)) == 3
        assert int(attrs[10001]["parm"][0]) == exp_0_3
        assert srv.db.get_item_count(char_id, 3001) == 10_000_000 - exp_0_3
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == gold_before - gold_0_3
        # capping: asking beyond the character level clamps at it
        player_level = srv.db.get_character(char_id)["level"]
        resp = await c.rpc(P.EQUIP_ENHANCE, {0: idx, 1: 999})
        assert resp.body[0] == 0
        assert int(srv.db.list_item_attrs(char_id)
                   [10001].get("level", 0)) == player_level
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enhance_blocked_without_materials(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "NoMats")
        srv.db.add_item(char_id, 10001, 1)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 200_000)
        idx = srv.db.get_item_index(char_id, 10001)
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        # no material 3001 at all -> the server drops the request (the client
        # pre-validates and would never send it), so nothing changes and no
        # response is emitted
        await c.send_request(P.EQUIP_ENHANCE, {0: idx})
        await c.drain()
        attrs = srv.db.list_item_attrs(char_id)
        assert int(attrs.get(10001, {}).get("level", 0)) == 0
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == gold_before
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enhance_unknown_item_is_ignored(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "BadEnhance")
        # no such bag row -> dropped, no crash, no response
        await c.send_request(P.EQUIP_ENHANCE, {0: 999999})
        await c.drain()
        # a consumable (type != equipment) must not be enhanced either
        srv.db.add_item(char_id, 1, 5)                     # Health Potion
        consumable_idx = srv.db.get_item_index(char_id, 1)
        await c.send_request(P.EQUIP_ENHANCE, {0: consumable_idx})
        await c.drain()
        assert srv.db.get_item_count(char_id, 1) == 5
        assert srv.db.get_item_count(char_id, 3001) == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enhance_update_push_keeps_appraise_and_random_attrs(server):
    """update_item_handler nulls Appraise/Random_AttriDic when its gameitem omits
    them: the item then renders with the raw stored quality (looks appraised/
    recolored) and loses its rolled attributes until the next backpack sync —
    the reported "improves quality + removes attribute" bug. The enhance
    UPDATE_ITEM push must carry appraise (8) and random_attri (9)."""
    from server import sproto
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "AttrKeep")
        srv.db.add_item(char_id, 3001, 500)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 500_000)
        attrs = srv.db.list_item_attrs(char_id)
        worn = srv.db.get_equipped(char_id, 0)
        assert attrs[worn].get("appraise") == 1
        assert attrs[worn].get("random_attri")

        resp = await c.rpc(P.EQUIP_ENHANCE, {0: 10000})    # worn slot 0
        assert resp.body[0] == 0
        push = await c.next_push(P.UPDATE_ITEM)
        assert push.body[0] == P.CONTAINER_EQUIPPACK
        gameitem = sproto.decode_fields(push.body[2])
        assert 8 in gameitem, "appraise field must ride the update push"
        assert 9 in gameitem, "random_attri field must ride the update push"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enhance_worn_weapon_pushes_comb_value_up_tip(server):
    """Enhancing a worn weapon raises the combat value and pushes
    comb_value_up_tip(651) {current, next}.

    analysis/comb_value_up_tip_handler.cs hands {current, next} to
    FightingValUpgradeRootLogic for the count-up overlay, so `current` is the
    pre-upgrade power and `next` the persisted post-upgrade power.
    """
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "CombTip")
        worn_weapon = srv.db.get_equipped(char_id, 0)
        assert worn_weapon is not None          # starting outfit has a weapon
        srv.db.add_item(char_id, 3001, 500)     # enhance material
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 500_000)
        old_power = (srv.db.get_char_data(char_id) or {}).get("power") or 0

        resp = await c.rpc(P.EQUIP_ENHANCE, {0: 10000})   # worn slot 0
        assert resp.body[0] == 0

        tip = await c.next_push(P.COMB_VALUE_UP_TIP)
        assert tip.body[1] > tip.body[0]          # value went up
        assert tip.body[0] == old_power           # current = pre power
        assert tip.body[1] == (srv.db.get_char_data(
            char_id) or {}).get("power")          # next = persisted power
        assert srv.db.list_item_attrs(char_id)[worn_weapon]["level"] == 1
    finally:
        await c.close()