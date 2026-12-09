"""Real game content extracted from the APK's `Bundle/Data/Data.bundle`.

Everything here is recovered data, not invention:

* Cars — `CarData` table (7 buyable vehicles + the guild-boss placeholder
  cars 900101+). Names/descriptions are string-table keys resolved to the
  official English localization (North Star, Bison, Conqueror, Thunder,
  Night Walker, Golden King + the Christmas special).
* Weapons — `EquipData` table rows with Position=0, Job=-1. There are three
  weapon classes (the client's `WeaponType`): 0 = Batfighter (械斗, bat),
  1 = Boxer (拳击, fists), 2 = Gunner (枪手, gun) — one per playable
  profession. Each class has 8 tiers (`Class` column 1..8) plus event
  variants; BaseSkills 101-104/201-204/301-304 are the profession's skill
  set (normal attack x3 + dodge).
* Professions — the client's character create offers exactly three
  (string table 100128-100130): Batfighter, Boxer, Gunner. The profession
  value sent in `character_create.general` field 2 selects the weapon class.
* Items — `ItemData` table subset with prices: health potions (定值-血药),
  percent potions, revive potion (复活药), stamina potions (药剂), car
  exchange vouchers (汽车兑换券), sweep/exp/gold tickets, rename card.

Localizations from the client string table:
  101410 North Star  101411 Bison  101412 Conqueror  101413 Thunder
  101414 Night Walker 101415 Golden King 101428 Christmas car
  100128 Batfighter  100129 Boxer  100130 Gunner
"""

# --- professions -------------------------------------------------------------
# value sent in character_create.general field 2 -> weapon class
PROFESSIONS = {
    0: {"name": "Batfighter", "weapon_type": 0, "model": "XD",
        "skills": [101, 102, 103, 104]},
    1: {"name": "Boxer", "weapon_type": 1, "model": "QJ",
        "skills": [201, 202, 203, 204]},
    2: {"name": "Gunner", "weapon_type": 2, "model": "NQS",
        "skills": [301, 302, 303, 304]},
}

# --- cars (real CarData rows) ------------------------------------------------
# id -> {"name", "item" (voucher item), "hp", "atk", "speed", "accel", "model"}
CARS = {
    1001: {"name": "North Star",  "item": 9301, "hp": 20000, "atk": 2400,
           "speed": 15, "accel": 2400, "model": "DJ_Car_01"},
    1002: {"name": "Thunder",     "item": 9303, "hp": 20000, "atk": 2700,
           "speed": 16, "accel": 2700, "model": "DJ_Car_03"},
    1003: {"name": "Conqueror",   "item": 9304, "hp": 25000, "atk": 3000,
           "speed": 18, "accel": 3000, "model": "DJ_Car_04"},
    1004: {"name": "Bison",       "item": 9302, "hp": 40000, "atk": 3300,
           "speed": 15, "accel": 3300, "model": "DJ_Car_02"},
    1005: {"name": "Night Walker", "item": 9305, "hp": 25000, "atk": 3600,
           "speed": 20, "accel": 3600, "model": "DJ_Car_05"},
    1006: {"name": "Golden King", "item": 9306, "hp": 35000, "atk": 4000,
           "speed": 20, "accel": 4000, "model": "DJ_Car_06"},
    1007: {"name": "Christmas Sleigh", "item": 9307, "hp": 20000,
           "atk": 3150, "speed": 17, "accel": 3150,
           "model": "DJ_Car_shengDanJie_01"},
    1008: {"name": "North Star GT", "item": 9301, "hp": 10000, "atk": 2400,
           "speed": 16, "accel": 2400, "model": "DJ_Car_101"},
}

# --- weapons (real EquipData rows, Position=0 Job=-1) -------------------------
# id -> {"name", "class" (weapon class 0/1/2), "tier" (1..8), "atk", "skills"}
# The BaseSkills column is the tier's skill group; attack uses the BSValue
# (Basestatus 1001 = attack) column.
def _weapons():
    out = {}
    # (wtype, tier, voucher-drop id offset, atk) recovered per class:
    # tier attack values from BSValue: 180, 300, 486, 732, 1044, 1416, 1848, 2340
    tier_atk = {1: 180, 2: 300, 3: 486, 4: 732, 5: 1044, 6: 1416, 7: 1848,
                8: 2340}
    names = {
        0: "Bat",      # LVLn武器 (械斗)
        1: "Fists",    # LVLn武器 (拳击)
        2: "Gun",      # LVLn武器 (枪手)
    }
    for wtype in (0, 1, 2):
        for tier in range(1, 9):
            # real EquipData ids: 10001/10101/.../10701 (wtype 0),
            # 20001/20101/.../20701 (wtype 1), 30001/.../30701 (wtype 2)
            item_id = (wtype + 1) * 10000 + (tier - 1) * 100 + 1
            out[item_id] = {
                "name": "%s Weapon Lv.%d" % (names[wtype], tier),
                "class": wtype, "tier": tier, "atk": tier_atk[tier],
                "skills": [(wtype + 1) * 100 + k for k in (1, 2, 3, 4)],
                "slot": 0,
                "equip_type": 2,       # ItemData type 2 = equipment
            }
    return out


WEAPONS = _weapons()


# --- full EquipData / QualityData / EquipmentUpgradeData tables ---------------
# Extracted verbatim from the v1.19 APK Data.bundle into
# server/data/equip_tables.json (see tools/extract_equip_tables.py).
#   equip:    item_id -> [job, position, basestatus, bsv, status1, es1v,
#                         status2, es2v, exstatus, exv, qualityid]
#   quality:  qualityid -> [[equipQualityScore, modulus*10000] per quality 0..5]
#   upgrade:  position -> {level: [k1..k4 (bat), qj1..4, nq1..4]}
_EQUIP_TABLES = None


def equipment_tables() -> dict:
    """Lazy-load the real EquipData/QualityData/Upgrade tables from JSON."""
    global _EQUIP_TABLES
    if _EQUIP_TABLES is None:
        import json
        from pathlib import Path
        _path = Path(__file__).resolve().parent / "data" / "equip_tables.json"
        _EQUIP_TABLES = json.loads(_path.read_text("utf-8"))
    return _EQUIP_TABLES


def _armor() -> dict:
    """All non-weapon equipment (helmet/chest/leggings/belt/necklace) from the
    real EquipData rows (Position 1..5, every class and tier)."""
    tables = equipment_tables()
    out = {}
    slot_names = {1: "Helmet", 2: "Chest", 3: "Leggings", 4: "Belt", 5: "Necklace"}
    for iid, row in tables["equip"].items():
        iid = int(iid)
        job, position = row[0], row[1]
        if position == "0":            # slot 0 is the weapon (WEAPONS)
            continue
        slot = int(position)
        # standard class ids: base (10000/20000/30000) + (tier-1)*100 + slot
        if not (10001 <= iid <= 30706) or (iid % 100) not in (2, 3, 4, 5, 6):
            continue
        tier = ((iid - slot) % 10000) // 100 + 1
        out[iid] = {
            "name": "%s Lv.%d" % (slot_names[slot], tier),
            "slot": slot,
            "job": int(job) if job.isdigit() else -1,
            "tier": tier,
            "equip_type": 2,           # ItemData type 2 = equipment
        }
    return out


ARMOR = _armor()


# Profession weapon class the character's equipment must live in. Weapons carry
# Job=-1 with WeaponType 0/1/2 as the actual class; armor rows have Job set.
# map from (equip slot) -> slot container type on the client (ITEM_CONTAINER_TYPE)
EQUIP_SLOT_NAMES = {0: "weapon", 1: "helmet", 2: "chest", 3: "leggings",
                    4: "belt", 5: "necklace"}


def combat_weight(profession: int) -> dict:
    """GameDefine.ATTRIBUTE_COMBAT_VAL_DIC_* — per-class weight of each
    attribute id in the item/character combat-value formula."""
    return _COMBAT_WEIGHT.get(profession, _COMBAT_WEIGHT[0])


_COMBAT_WEIGHT = {
    # Batfighter (XD)
    0: {1001: 16.0, 1002: 1.0, 1003: 11.0, 1004: 2.0, 1005: 5.5, 1006: 10.0,
        1007: 10.0, 1008: 5.0, 1009: 5.0, 1012: 5.0, 1013: 5.0},
    # Boxer (QJ)
    1: {1001: 20.0, 1002: 1.0, 1003: 12.0, 1004: 1.0, 1005: 6.0, 1006: 5.0,
        1007: 10.0, 1008: 5.0, 1009: 5.0, 1012: 5.0, 1013: 5.0},
    # Gunner (NQS)
    2: {1001: 7.0, 1002: 1.0, 1003: 7.4, 1004: 3.0, 1005: 3.7, 1006: 15.0,
        1007: 10.0, 1008: 5.0, 1009: 5.0, 1012: 5.0, 1013: 5.0},
}

# --- item combat value (replicas of GameItem/EquipData math) ------------------
# The client computes an item's displayed combat value itself
# (GameItem.GetItemCombatVal) from the item's EquipData base attributes,
# the QualityData modulus for its quality and the EquipmentUpgradeData K
# values for its upgrade level. The server mirrors it so the character's
# combValue (attribute_other.combValue) equals the sum of the equipped
# items' combat values the client shows.


def equip_row(item_id) -> list:
    """Raw EquipData list for an item id or None.

    [job, position, basestatus, bsv, status1, es1v, status2, es2v,
     exstatus, exv, qualityid]
    """
    return equipment_tables()["equip"].get(str(item_id))


def _quality_modulus(qualityid: str, item_quality: int) -> float:
    """QualityData modulus for a quality tier (white..red)."""
    rows = equipment_tables()["quality"].get(qualityid)
    if not rows or item_quality < 0 or item_quality >= len(rows):
        return 1.0
    try:
        return rows[item_quality][1] / 10000.0
    except (IndexError, TypeError):
        return 1.0


def attribute_value_by_quality_and_level(item_id, quality_value_idx: int,
                                         item_quality: int,
                                         item_level: int) -> int:
    """EquipData.GetAttrValByQualityAndLevel replica.

    `quality_value_idx` is 0..3 (Basestatus/Status1/Status2/ExStatus);
    returns the base attribute value scaled by the quality modulus plus the
    per-level upgrade K contribution.
    """
    row = equip_row(item_id)
    if row is None:
        return 0
    values = [int(row[3] or 0), int(row[5] or 0), int(row[7] or 0),
              int(row[9] or 0)]
    if quality_value_idx < 0 or quality_value_idx >= len(values):
        return 0
    base = int(values[quality_value_idx] *
               _quality_modulus(row[10], item_quality))
    if item_level > 0:
        base += _upgrade_k(item_id, row, quality_value_idx, item_level)
    return int(base)


def _upgrade_k(item_id, row, quality_value_idx: int, item_level: int) -> int:
    """floor(K * itemLevel) from EquipmentUpgradeData (class specific)."""
    position = int(row[1])
    lv_rows = equipment_tables()["upgrade"].get(str(position), {})
    krow = lv_rows.get(item_level)
    if not krow:
        return 0
    job = int(row[0] or 0)
    # job -1 (weapons) use the Batfighter (XD) column set
    idx = quality_value_idx
    if idx > 3:
        return 0
    if job == 1:
        return int(krow[4 + idx] / 100.0 * item_level)
    if job == 2:
        return int(krow[8 + idx] / 100.0 * item_level)
    return int(krow[idx] / 100.0 * item_level)


def get_base_attribute_ids(item_id) -> list:
    """List of (qualityValueIdx, attributeId) for [Basestatus, Status1,
    Status2, ExStatus] — EquipData.GetBaseAttCount order."""
    row = equip_row(item_id)
    if row is None:
        return []
    ids = [int(row[2] or 0), int(row[4] or 0), int(row[6] or 0),
           int(row[8] or 0)]
    return [(i, attid) for i, attid in enumerate(ids) if attid != 0]


def item_combat_value(item_id, quality: int, item_level: int,
                      appraise: int = 0, random_attri=None,
                      profession: int = 0) -> int:
    """GameItem.GetItemCombatVal replica for EQUIP items.

    For weapons (subtype 0) only the base attack attribute counts. For all
    other equipment, an appraised item's random attributes add their value
    weighted by the class combat weight. The item's effective quality is the
    appraised score when IsAppraise, else the raw quality field.
    """
    from . import game_data as _gd
    row = equip_row(item_id)
    if row is None:
        return 0
    weights = combat_weight(profession)
    eff_quality = quality
    if appraise == 1:
        eff_quality = _appraised_quality(item_id, random_attri)
    total = 0.0
    for qidx, attid in get_base_attribute_ids(item_id):
        val = attribute_value_by_quality_and_level(
            item_id, qidx, eff_quality, item_level)
        total += val * weights.get(attid, 5.0)
    if random_attri and int(row[1]) != 0:   # SubType == 0 → weapon, skip random
        for entry in random_attri:
            total += (int(entry.get("value", 0))
                      * weights.get(int(entry.get("id", 1001)), 5.0))
    return int(total)


def _appraised_quality(item_id, random_attri) -> int:
    """GetQualityByScore replica: the item's quality tier derived from the
    summed attribute scores of its (appraised) random attributes."""
    tables = equipment_tables()
    row = equip_row(item_id)
    if row is None:
        return 0
    qualityid = row[10]
    qrows = tables["quality"].get(qualityid, [])
    score = 0
    if random_attri:
        for entry in random_attri:
            qidx = int(entry.get("quality", 0))
            if qrows and 0 <= qidx < len(qrows):
                score += qrows[qidx][0]
    quality = 0
    for i, qr in enumerate(qrows):
        if score < qr[0]:
            quality = max(0, i - 1)
            break
        quality = i
    return quality


def item_level_power(level: int) -> int:
    """BaseLvData.RecomPower — the real recommended combat power per level."""
    base = equipment_tables().get("base", {})
    row = base.get(str(level)) or base.get(str(level - 1)) or base.get("1")
    if not row:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 0


# --- consumables & goods (real ItemData rows with prices) ---------------------
# id -> {"name", "type", "heal"/"effect", "price"} (price from ItemData; the
# voucher/kit items were paid with the premium currency in the original shop)
ITEMS = {
    9001: {"name": "Health Potion S", "type": "consumable", "heal": 500,
           "price": 5},
    9002: {"name": "Health Potion M", "type": "consumable", "heal": 1500,
           "price": 10},
    9003: {"name": "Health Potion L", "type": "consumable", "heal": 3000,
           "price": 20},
    9004: {"name": "Percent Health Potion 1", "type": "consumable",
           "heal_pct": 20, "price": 100},
    9005: {"name": "Percent Health Potion 2", "type": "consumable",
           "heal_pct": 40, "price": 100},
    9006: {"name": "Percent Health Potion 3", "type": "consumable",
           "heal_pct": 60, "price": 100},
    9011: {"name": "Revive Potion", "type": "consumable", "revive": 1,
           "price": 100},
    9501: {"name": "Stamina Potion - HP", "type": "consumable", "buff": "hp",
           "price": 1},
    9502: {"name": "Stamina Potion - ATK", "type": "consumable",
           "buff": "atk", "price": 1},
    9503: {"name": "Stamina Potion - DEF", "type": "consumable", "buff": "def",
           "price": 1},
    9201: {"name": "Sweep Ticket", "type": "ticket", "price": 1},
    9202: {"name": "EXP Ticket", "type": "ticket", "price": 1},
    9203: {"name": "Gold Ticket", "type": "ticket", "price": 1},
    9204: {"name": "Equip Ticket", "type": "ticket", "price": 1},
    9205: {"name": "Street Race Ticket", "type": "ticket", "price": 1},
    5024: {"name": "Rename Card", "type": "consumable", "rename": 1,
           "price": 1},
    5026: {"name": "World Chat Mic", "type": "consumable", "chat": 1,
           "price": 1},
    # car exchange vouchers (real items; cars are exchanged from these)
    9301: {"name": "Car Voucher 1 (North Star)", "type": "car_voucher",
           "car": 1001, "price": 1888},
    9302: {"name": "Car Voucher 4 (Bison)", "type": "car_voucher",
           "car": 1004, "price": 1888},
    9303: {"name": "Car Voucher 2 (Thunder)", "type": "car_voucher",
           "car": 1002, "price": 5888},
    9304: {"name": "Car Voucher 3 (Conqueror)", "type": "car_voucher",
           "car": 1003, "price": 5888},
    9305: {"name": "Car Voucher 5 (Night Walker)", "type": "car_voucher",
           "car": 1005, "price": 1888},
    9306: {"name": "Car Voucher 6 (Golden King)", "type": "car_voucher",
           "car": 1006, "price": 0},
    9307: {"name": "Car Voucher 7 (Christmas)", "type": "car_voucher",
           "car": 1007, "price": 0},
}

# --- skills (real SkillData: per-class 3 attacks + 1 dodge) -------------------
SKILLS = {
    101: {"name": "Bat Combo", "class": 0, "damage": 8, "cd": 1.0},
    102: {"name": "Bat Combo", "class": 0, "damage": 8, "cd": 1.0},
    103: {"name": "Bat Combo", "class": 0, "damage": 12, "cd": 1.0},
    104: {"name": "Roll", "class": 0, "damage": 0, "cd": 3.0, "dodge": 1},
    201: {"name": "Straight Punch", "class": 1, "damage": 8, "cd": 1.0},
    202: {"name": "Straight Punch", "class": 1, "damage": 8, "cd": 1.0},
    203: {"name": "Straight Punch", "class": 1, "damage": 12, "cd": 1.0},
    204: {"name": "Sidestep", "class": 1, "damage": 0, "cd": 3.0, "dodge": 1},
    301: {"name": "Snap Shot", "class": 2, "damage": 8, "cd": 1.0},
    302: {"name": "Snap Shot", "class": 2, "damage": 8, "cd": 1.0},
    303: {"name": "Snap Shot", "class": 2, "damage": 12, "cd": 1.0},
    304: {"name": "Backroll", "class": 2, "damage": 0, "cd": 3.0, "dodge": 1},
}

# --- guild battle (real GuildBattleData row 1501) ----------------------------
# map 1501, 10 entries per guild, 1800s survival duration, weekly schedule:
# round 1 signup/siege weekday 5, round 2 weekday 6, round 3 (final) weekday 7,
# battle windows start at 70200/73800 minutes-of-week (19:30 UTC-8 style times
# encoded as seconds-of-week in the client's convention).
GUILD_BATTLE = {
    "copy_id": 1501,
    "map_id": "1501",
    "max_members": 10,
    "duration": 1800,
    "wait_close": 10,
    "guess_item": 1002,          # gold-bar betting (guild_battle_guess)
    "guess_amount": 200,
    "guess_win": 500,
    # weekly schedule (client convention: weekday 1..7 = Mon..Sun; the time
    # value is seconds-of-day: 70200 = 19:30, 73800 = 20:30)
    #   signup/filter: weekday 5 at 19:30; battles: weekdays 5/6/7 at 19:30/20:30
    "rounds": [
        {"weekday": 5, "start": 70200},
        {"weekday": 6, "start": 73800},
        {"weekday": 7, "start": 73800},
    ],
    "rewards": {1: 37001, 2: 37002, 3: 37003},   # top-3 reward drop ids
}
