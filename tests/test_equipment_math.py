"""Unit tests for the reconstructed equipment/attribute math.

These replicate the decompiled client logic (EquipData, GameItem,
QualityData, GameDefine) against the full tables now loaded from the APK's
Data.bundle (server/data/equip_tables.json), so the server's power/combValue
and quality derivation match exactly what the v1.19 client displays.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import game_data as GD
from server.handlers import Handlers


def test_weapon_base_attack_scales_with_quality():
    # EquipData 10501 = LVL6 bat weapon, BSValue 1416, QualityID 1001
    moduli = [r["Modulus"] for r in GD._quality_rows("1001")]
    vals = [GD.attribute_value_by_quality_and_level(10501, 0, q, 0)
            for q in range(6)]
    expected = [int(1416 * m / 10000.0) for m in moduli]
    assert vals == expected
    assert vals[5] > vals[0], "higher quality must give stronger base stats"


def test_combat_value_matches_client_formula():
    # GameItem.GetItemCombatVal: sum(baseValues * combatWeight); for a weapon
    # only the Basestatus (ATK=1001) counts, XD weight 16.
    for q in range(6):
        base = GD.attribute_value_by_quality_and_level(10501, 0, q, 0)
        assert GD.item_combat_value(10501, q, 0, profession=0) == int(base * 16.0)


def test_armor_combat_value_adds_random_attrs():
    # 10503 = LVL6 chest (Position 2, non-weapon): random attrs are included
    ra = [{"index": 0, "id": 1001, "value": 100, "quality": 2}]
    with_random = GD.item_combat_value(10503, 1, 0, appraise=1,
                                       random_attri=ra, profession=0)
    q = GD._appraised_quality(10503, ra)
    base_only = GD.item_combat_value(10503, q, 0, profession=0)
    assert with_random == base_only + 100 * 16


def test_upgrade_k_uses_weapon_class_column():
    # weapons have Job=-1 so the WeaponType decides the K column set
    row = GD.equip_row(30501)          # Gunner weapon, WeaponType 2
    assert GD._attr_class(row) == 2
    krow = GD.equipment_tables()["upgrade"]["0"]["5"]
    assert GD._upgrade_k(30501, row, 0, 5) == krow[8] / 100.0 * 5


def test_appraised_quality_buckets_by_att_initial_score():
    # GetQualityByScore: score = sum(AttInitialScore), band = EquipQualityScore
    qrows = GD._quality_rows(GD.equip_row(10502)["qualityid"])
    for ra in ([{"index": 0, "id": 1002, "value": 30, "quality": 0}],
               [{"index": 0, "id": 1002, "value": 90, "quality": 1},
                {"index": 1, "id": 1003, "value": 90, "quality": 1}]):
        q = GD._appraised_quality(10502, ra)
        score = sum(qrows[e["quality"]]["AttInitialScore"] for e in ra)
        hi = qrows[q + 1]["EquipQualityScore"] if q + 1 < len(qrows) else 10 ** 9
        assert qrows[q]["EquipQualityScore"] <= score < hi


def test_rolled_attrs_are_quality_consistent():
    # attributes are rolled first and the item's quality derives from them,
    # so re-deriving after an appraise never changes the tier
    h = object.__new__(Handlers)
    for _ in range(300):
        ra = h._roll_random_attrs(80)
        q1 = GD._appraised_quality(10502, ra)
        q2 = GD._appraised_quality(10502, ra)
        assert q1 == q2
        assert 0 <= q1 <= 5


def test_star_is_item_class_minus_one():
    assert GD.get_star_by_score(10501) == 5    # Class 6
    assert GD.get_star_by_score(30706) == 7    # Class 8


def test_real_base_stats_and_combat_value():
    # BaseLvData row 80: Batfighter HP 165000 / ATK 8200; RecomPower 2275125
    s = GD.base_stats(80, 0)
    assert s["hp"] == 165000 and s["atk"] == 8200
    assert s["power"] == 2275125
    assert GD.base_stats(80, 1)["hp"] == 180000   # Boxer
    assert GD.base_stats(80, 2)["hp"] == 111000   # Gunner
    assert GD.item_level_power(80) == 2275125


def test_character_attributes_aggregates_base_plus_equip():
    equip = [(0, 10501, 1)]          # Lv6 bat at green quality
    attrs = {"10501": {"quality": 1, "level": 0, "appraise": 0}}
    out, comb = GD.character_attributes(80, 0, equip, attrs)
    base = GD.base_stats(80, 0)
    atk = base["atk"] + GD.attribute_value_by_quality_and_level(10501, 0, 1, 0)
    assert out["atk"] == atk
    assert out["hp"] == base["hp"]
    assert comb == GD.item_combat_value(10501, 1, 0, profession=0)