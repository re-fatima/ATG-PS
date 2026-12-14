"""attribute_inhert (302) / weapon_inhert (305) — the EquipInhertRootLogic
attribute-move flow, the sibling of equip_inhert (184).

Evidence from analysis/EquipInhertRootLogic.cs OnClickInhertBtn: sends
{index1(0)=source IndexId, index2(1)=target IndexId,
attribute_index1(2)/attribute_index2(3)=1-based random-attr slots} where the
source is the equipped piece (leftInhert) and the target is the bag piece
(rightInhert); IsWeaponFlag (right item SubType == 0) picks weapon_inhert
over attribute_inhert. The gold fee is GameItem.GetInhertPrice ==
QualityData.EquipInherit / WeaponInherit for the target's quality tier.
Replies are state (0 ok / 2 invalid / 3 no gold); the client refreshes the
panel through the update_item(525) handler (UpdateInhertItem).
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
from tests.test_economy import login_and_pick  # noqa


@pytest.mark.asyncio
async def test_attribute_inhert_moves_attr_and_charges_fee(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "AttrInherit")
        # source = equipped helmet (slot 1), target = bag helmet
        srv.db.add_item(char_id, 10102, 1)
        dst_index = srv.db.get_item_index(char_id, 10102)
        srv.db.set_equipped(char_id, 1, 10002)
        src_ra = [{"index": 1, "id": 7, "value": 55, "quality": 3},
                  {"index": 2, "id": 8, "value": 21, "quality": 2}]
        dst_ra = [{"index": 1, "id": 3, "value": 9, "quality": 1},
                  {"index": 3, "id": 4, "value": 4, "quality": 1}]
        srv.db.set_item_attr(char_id, 10002, random_attri=src_ra, quality=3)
        srv.db.set_item_attr(char_id, 10102, random_attri=dst_ra, quality=3)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 50000)
        fee = GD.inherit_price(10102, 3, is_weapon=False)
        assert fee > 0
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.ATTRIBUTE_INHERT,
                           {0: 10001, 1: dst_index, 2: 1, 3: 3})
        assert resp.body[0] == 0
        # source lost slot 1, target gained it at slot 3 (overwriting)
        src = srv.db.get_item_attr(char_id, 10002)
        dst = srv.db.get_item_attr(char_id, 10102)
        assert [e["index"] for e in src["random_attri"]] == [2]
        moved = [e for e in dst["random_attri"] if e["index"] == 3]
        assert len(moved) == 1
        assert moved[0]["id"] == 7 and moved[0]["value"] == 55
        assert [e["index"] for e in dst["random_attri"]] == [1, 3]
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == before - fee
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_weapon_inhert_moves_skill(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "WeapInherit")
        srv.db.add_item(char_id, 10101, 1)
        dst_index = srv.db.get_item_index(char_id, 10101)
        srv.db.set_equipped(char_id, 0, 10001)
        src_ra = [{"index": 0, "id": 0, "value": 1, "quality": 99,
                   "skill_id": "203", "quality_id": ""},
                  {"index": 1, "id": 5, "value": 12, "quality": 2}]
        dst_ra = [{"index": 1, "id": 2, "value": 6, "quality": 1}]
        srv.db.set_item_attr(char_id, 10001, random_attri=src_ra, quality=4)
        srv.db.set_item_attr(char_id, 10101, random_attri=dst_ra, quality=4)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, 50000)
        fee = GD.inherit_price(10101, 4, is_weapon=True)
        assert fee > 0
        before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        resp = await c.rpc(P.WEAPON_INHERT,
                           {0: 10000, 1: dst_index, 2: 1, 3: 2})
        assert resp.body[0] == 0
        src = srv.db.get_item_attr(char_id, 10001)
        dst = srv.db.get_item_attr(char_id, 10101)
        # the attribute entry moved; the innate skill (index 0) stays put
        assert [e["index"] for e in src["random_attri"]] == [0]
        got = [e for e in dst["random_attri"] if e["index"] == 2]
        assert len(got) == 1 and got[0]["id"] == 5 and got[0]["value"] == 12
        assert srv.db.get_currency(
            char_id, economy.CURRENCY_GOLD) == before - fee
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_inhert_rejects_bad_slot_and_no_gold(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "BadInhert")
        srv.db.add_item(char_id, 10102, 1)
        dst_index = srv.db.get_item_index(char_id, 10102)
        srv.db.set_equipped(char_id, 1, 10002)
        srv.db.set_item_attr(char_id, 10002,
                             random_attri=[{"index": 1, "id": 7,
                                            "value": 55, "quality": 3}])
        srv.db.set_item_attr(char_id, 10102, random_attri=[], quality=3)
        fee = GD.inherit_price(10102, 3, is_weapon=False)
        assert fee > 0

        # no attribute at source slot 2 -> invalid
        resp = await c.rpc(P.ATTRIBUTE_INHERT,
                           {0: 10001, 1: dst_index, 2: 2, 3: 3})
        assert resp.body[0] == 2

        # valid request but not enough gold -> insufficient-funds state
        bal = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, -bal)
        srv.db.add_currency(char_id, economy.CURRENCY_GOLD, fee - 1)
        resp = await c.rpc(P.ATTRIBUTE_INHERT,
                           {0: 10001, 1: dst_index, 2: 1, 3: 3})
        assert resp.body[0] == 3

        # armor target from a weapon slot request -> invalid
        resp = await c.rpc(P.WEAPON_INHERT,
                           {0: 10001, 1: dst_index, 2: 1, 3: 3})
        assert resp.body[0] == 2
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_enter_empty_scene_switches_map(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "EmptyScene")
    try:
        assert "101" in GD.map_ids()
        resp = await c.rpc(P.ENTER_EMPTY_SCENE, {0: "101"})
        assert resp.body[0] == "0"   # string ack through enter_empty_scene.request
        assert srv.db.get_character(char_id)["map_id"] == "101"
        em = await c.next_push(P.ENTER_MAP)
        assert em is not None and em.body[0] == "101", \
            "interior switch must hand off the scene via enter_map"
        # an unknown interior is refused and the player stays where they were
        resp = await c.rpc(P.ENTER_EMPTY_SCENE, {0: "999999"})
        assert resp.body[0] == "1"   # string ack through enter_empty_scene.request
        assert srv.db.get_character(char_id)["map_id"] == "101"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_unused_endpoints_ack_without_error(server):
    srv, _gate, game_port = server
    c, _char_id = await login_and_pick(game_port, "DeadAck")
    try:
        # These are registered-but-unused client endpoints: they must ack so
        # an errant send never kills the session, with no state changes.
        # (open_multi_tower_reward is now a real reward handler — no session
        # reply, it pushes SHOW_REWARD_ITEMS_TIPS; see
        # test_multi_tower_reward_claims in test_pvp_dungeons.py)
        for tag, body in [
            (P.REAL_PVP_REGISTER, {0: 0}),
            (P.REQUEST_GUILD_REWARD, {0: "1"}),
            (P.EQUIP_INLAY, {0: 0, 1: 1, 2: 1, 3: 2}),
            (P.ENTER_SINGLE_EXP_SCENE, {0: "1"}),
            (P.USE_DANCE_SOUND_BOX, {0: 1, 1: 0, 2: 0}),
        ]:
            resp = await c.rpc(tag, body)
            assert resp.body == {} or resp.body.get(0) is not None
    finally:
        await c.close()