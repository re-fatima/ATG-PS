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
from tests.test_economy import decode_object_array, login_and_pick


def test_unset_persisted_pos_keeps_dev_bar():
    """skills whose DB pos is the -1 'never dragged' sentinel must keep the
    dev-canonical layout, not read as a move-to-book (the empty-bar bug)."""
    sids = [301, 302, 303, 304, 30001]
    pos = GD.build_skill_positions(
        sids, persisted_pos={s: -1 for s in sids})
    assert pos[301] == (0, 0) and pos[302] == (0, 0)
    assert pos[304] == (3, 1)               # dodge on the S button
    assert pos[30001][0] == 4               # weapon signature on bar slot 1


def test_weapon_skill_mapping():
    # tier 1 weapon -> base signature attack; tier 8 -> highest known group
    assert GD.weapon_skill_id(10001) == "105"     # class 0 tier 1 (旋风斩)
    assert GD.weapon_skill_id(10101) == "10001"   # class 0 tier 2
    assert GD.weapon_skill_id(10701) == "13001"   # class 0 tier 8 (capped)
    assert GD.weapon_skill_id(20001) == "205"     # class 1 tier 1 (连拳)
    assert GD.weapon_skill_id(30001) == "305"     # class 2 tier 1 (丢雷)
    assert GD.weapon_skill_id(20701) == "23001"


def test_skill_info_index_pos():
    # dev-canonical layout (captured v235 character.skills): combo attacks
    # never occupy a bar slot (index 0) so the bar shows locked slots until a
    # real skill exists; the dodge sits on bar slot 0 (index 3).
    spec = {0: "s", 1: "i", 2: "i", 4: "i"}
    assert sproto.decode_typed(P.encode_skill_info(101, 3), spec)[2] == 0
    assert sproto.decode_typed(P.encode_skill_info(102, 3), spec)[2] == 0
    assert sproto.decode_typed(P.encode_skill_info(103, 3), spec)[2] == 0
    assert sproto.decode_typed(P.encode_skill_info(104, 1), spec)[2] == 3


def test_build_skill_positions_matches_dev_template():
    # The captured dev blob had: 301/302/303 index 0, 304 (dodge) index 3,
    # 30001 (weapon skill) index 4/indexPos2 5.
    pos = GD.build_skill_positions([301, 302, 303, 304, 30001])
    assert pos[301] == (0, 0)
    assert pos[302] == (0, 0)
    assert pos[303] == (0, 0)
    assert pos[304] == (3, 1)
    assert pos[30001][0] == 4 and pos[30001][1] == 5
    # persisted drags (change_skill_position) override the default slot
    pos2 = GD.build_skill_positions([301, 302, 303, 304, 30001],
                                    persisted_pos={30001: 6})
    assert pos2[30001] == (6, 5)
    # unassigned (removed) stays off the bar
    pos3 = GD.build_skill_positions([301, 302, 303, 304, 30001],
                                    persisted_pos={30001: 10})
    assert pos3[30001][0] == 10


def test_skill_positions_never_index_book_negative():
    """The client's Chara/Skills ResetBtn reads SkillBtnLogicList[Index2 - 5]
    for every skill with index > 3 (no bounds check), so a position with
    index > 3 must ALWAYS carry Index2 >= 5 or the tab throws and freezes.
    Legacy saves had pos=10 on every skill (incl. the innate combos)."""
    for pos in (
            GD.build_skill_positions([201, 202, 203, 204, 20001],
                                     persisted_pos={s: 10 for s in
                                                    (201, 202, 203, 204,
                                                     20001)}),
            GD.build_skill_positions([301, 302, 303, 304, 30001],
                                     persisted_pos={30001: 10}),
            GD.build_skill_positions([301, 302, 303, 304, 30001, 30002,
                                      30003, 30004, 30005, 30006, 30007,
                                      30008])):
        for index, index2 in pos.values():
            assert index2 >= 5 or index <= 3, (index, index2)


@pytest.mark.asyncio
async def test_change_skill_position_persists(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PosBear")
    await c.drain(0.4)
    # the starting weapon skill is learned at creation; drag it to slot 3.
    # drop the world-entry pushes (which carry the pre-change skill sync) so
    # the push we assert below is the one sent AFTER the position change.
    c.pushes.clear()
    ws = GD.weapon_skill_id(srv.db.get_equipped(char_id, 0))
    resp = await c.rpc(P.CHANGE_SKILL_POSITION, {0: ws, 1: 6})
    assert resp.body[0] == "0"   # decodes through change_skill_position.request
    assert srv.db.get_skill(char_id, int(ws))["pos"] == 6
    # the persisted position shows up in a fresh skill sync
    frame = await c.next_push(P.SYNC_SKILL_INFO, 2.0)
    infos = {sproto.decode_typed(sproto.as_bytes(b), {0: "s", 2: "i"})[0]: b
             for b in decode_object_array(frame.body[0])}
    assert sproto.decode_typed(sproto.as_bytes(infos[ws]),
                               {0: "s", 2: "i"})[2] == 6
    resp = await c.rpc(P.CHANGE_SKILL_POSITION, {0: ws, 1: 10})  # remove
    assert srv.db.get_skill(char_id, int(ws))["pos"] == 10
    await c.close()


@pytest.mark.asyncio
async def test_change_skill_index_persists(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "PlanBear")
    await c.drain(0.4)
    # pre-existing char_data must survive the plan toggle (set_char_data
    # REPLACES the whole JSON blob — a bare {"skill_index": ...} write would
    # wipe title/refine/equip_quality on every flip).
    srv.db.set_title(char_id, 3, 50)
    resp = await c.rpc(P.CHANGE_SKILL_INDEX, {0: 1})
    assert resp.body[0] == 0
    data = srv.db.get_char_data(char_id)
    assert int(data.get("skill_index", 0)) == 1
    assert data.get("title") == {"level": 3, "exp": 50}
    await c.close()


def test_spawn_blob_skill_positions():
    """main_player_create encodes the same positions build_skill_positions
    computes, so the spawn blob and the skill sync cannot disagree."""
    import tempfile
    from server import world as W
    from server.db import Database
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(path=os.path.join(tmp, "t.db"))
        account_id, _key = db.create_account()
        char = db.create_character(account_id, "Tester", sex=0, profession=2)
        cid = int(char["id"])
        for sid in [301, 302, 303, 304, 30001]:
            db.learn_skill(cid, sid)
        db.set_skill_pos(cid, 30001, 6)
        rows = db.list_skills(cid)
        pos = GD.build_skill_positions(
            [r["skill_id"] for r in rows],
            persisted_pos={r["skill_id"]: r["pos"] for r in rows})
        skills = [(r["skill_id"], r["level"]) for r in rows]
        wp = W.WorldPlayer(None, cid, "Tester", 1, 0, 2)
        blob = W.encode_main_player_create(wp, skills=skills,
                                           skill_positions=pos)
        outer = sproto.Decoder(blob)
        assert outer.next_tag() == 0
        character = sproto.Decoder(outer.read_raw())  # the character object
        fields = {}
        while True:
            t = character.next_tag()
            if t is None:
                break
            fields[t] = character.value if character.value >= 0 \
                else character.read_raw()
        infos = [sproto.decode_typed(sproto.as_bytes(b), {0: "s", 2: "i", 4: "i"})
                 for b in W._split_object_array(fields[8])]
        assert {i[0]: (i[2], i[4]) for i in infos} == {
            str(k): tuple(v) for k, v in pos.items()}
        db.close()


@pytest.mark.asyncio
async def test_pre_fix_character_heals_missing_weapon_skill(server):
    """A character created before weapon-skill learning existed must heal the
    gap on world entry (the skill bar stays empty otherwise for old saves)."""
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "HealBear")
    await c.drain(0.4)
    ws = int(GD.weapon_skill_id(srv.db.get_equipped(char_id, 0)))
    # simulate a pre-fix save: the weapon skill was never learned
    srv.db._conn.execute(
        "DELETE FROM skills WHERE char_id=? AND skill_id=?", (char_id, ws))
    srv.db._conn.commit()
    assert srv.db.get_skill(char_id, ws) is None
    # world entry (spawn blob build) is the heal site
    srv.handlers._ensure_weapon_skill_learned(char_id, equipped:=srv.db.get_equipped(char_id, 0))
    row = srv.db.get_skill(char_id, int(GD.weapon_skill_id(equipped)))
    assert row is not None and row["level"] == 1
    await c.close()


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