"""Weapon-skill + skill-bar index tests.

A weapon must carry a signature skill on its random attributes
(random_attri.skillId) or the client's item-info panel shows no skill, and
the character's skill_info entries must carry indexPos/indexPos2 or the
skill bar stays empty (ObjMainPlayer.UpdateSkillIdList).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick


def test_weapon_skill_mapping():
    # tier 1 weapon -> base signature attack; tier 8 -> highest known group
    assert GD.weapon_skill_id(10001) == "105"     # class 0 tier 1 (旋风斩)
    assert GD.weapon_skill_id(10101) == "10001"   # class 0 tier 2
    assert GD.weapon_skill_id(10701) == "13001"   # class 0 tier 8 (capped)
    assert GD.weapon_skill_id(20001) == "205"     # class 1 tier 1 (连拳)
    assert GD.weapon_skill_id(30001) == "305"     # class 2 tier 1 (丢雷)
    assert GD.weapon_skill_id(20701) == "23001"


def test_skill_info_index_pos():
    # base profession group: X1/X2/X3 attacks -> indexes 4/5/6, X4 dodge -> 3
    spec = {0: "s", 1: "i", 2: "i", 4: "i"}
    assert sproto.decode_typed(P.encode_skill_info(101, 3), spec)[2] == 4
    assert sproto.decode_typed(P.encode_skill_info(102, 3), spec)[2] == 5
    assert sproto.decode_typed(P.encode_skill_info(103, 3), spec)[2] == 6
    assert sproto.decode_typed(P.encode_skill_info(104, 1), spec)[2] == 3


@pytest.mark.asyncio
async def test_starting_weapon_holds_skill(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "SkillBear")
    await c.drain(0.4)
    equip = srv.db.list_equipped_quality(char_id)
    weapon_id = next((iid for slot, iid, _q in equip if slot == 0), None)
    assert weapon_id is not None
    ra = srv.db.get_item_attr(char_id, weapon_id)["random_attri"]
    skills = [e for e in ra if e.get("skill_id")]
    assert skills, "starting weapon must carry a skill"
    assert skills[0]["skill_id"] == GD.weapon_skill_id(weapon_id)
    await c.close()


@pytest.mark.asyncio
async def test_weapon_skill_survives_appraise(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "SkillAppraise")
    await c.drain(0.4)
    # a fresh bag weapon with no attrs yet
    item_id = 10001
    srv.db.add_item(char_id, item_id, 1)
    srv.db.set_item_attr(char_id, item_id, appraise=0)
    index = srv.db.get_item_index(char_id, item_id)
    resp = await c.rpc(P.EQUIP_APPRAISE, {0: index})
    assert resp.body[0] == 0
    ra = srv.db.get_item_attr(char_id, item_id)["random_attri"]
    skills = [e for e in ra if e.get("skill_id")]
    assert skills, "appraised weapon must gain a skill"
    await c.close()