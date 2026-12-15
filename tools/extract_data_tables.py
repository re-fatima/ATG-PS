"""Extract game data tables from the APK's Data.bundle into JSON.

The v1.19 client ships its content as Unity `TextAsset`s inside
`assets/RES_235/Bundle/Data/Data.bundle` (a UnityWeb/LZMA bundle). Each table
is a small custom CSV:

    <group header line>
    ,STRING,INT,...            (column types)
    *,ID,NAME,...              (column names)
    *,1001,1-白,0,15,...       (data rows; first field is a marker)

We read each TextAsset with UnityPy and write `server/data/equip_tables.json`
(the equipment math tables) plus `server/data/game_tables.json` (the rest of
the content: items/badges/skills/npcs/config) so the server uses the real
values instead of hand-entered approximations.

Usage:  python3 tools/extract_data_tables.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "assets" / "RES_235" / "Bundle" / "Data" / "Data.bundle"
OUT_EQUIP = ROOT / "server" / "data" / "equip_tables.json"
OUT_GAME = ROOT / "server" / "data" / "game_tables.json"

# Data.bundle TextAssets we care about.
EQUIP_TABLES = ("EquipData", "QualityData", "EquipmentUpgradeData", "BaseLvData")
GAME_TABLES = ("ItemData", "BadgeData", "SkillData", "SkillupgradeData",
               "NpcData", "ConfigData", "MissionData", "ShopData", "CarData",
               "FunctionData", "MapInfoData", "CreateRoleData",
               # Milestone 8: progression / reward tables the server now uses
               "RefineData", "ShowRewardData", "LevelRewardData",
               "LevelPackageData",
               "InvestData", "RetrieveData", "StrongerData",
               "MonthlyCardData", "SignInMonthData", "SignInWeekData",
               "LadderRewardData", "LadderDailyReward",
               # welfare/welfare-commercial panels: daily preferred-buy
               # (258/646), daily active (261/649), timed activity (225/619)
               "DailyBuyData", "DailyActiveData", "DailyActiveRewardData",
               "DanceData", "CityDanceData", "SocialDanceData",
               "GuildBossData", "DominData", "TimerActivityData",
               # guild / guild-city tables (request_guild_map_info 319/689,
               # request_guild_boss 195/599, request_domin_info 310/684,
               # guild battle / donate / level / skill / star)
               "GuildCaptureData", "GuildBattleData", "GuildLevelData",
               "GuildDonateData", "GuildSkillData", "GuildStarData",
               # level-scaled stats + welfare reward-key table (DorpKeyDic):
               # the retrieve (找回) ShowRewardID/DropID keys resolve to a
               # concrete ShowRewardData id only through AdaptData[level].
               "AdaptData",
               # mount customization (mount_use_color 241/632): the car UI's
               # color list + per-color price (PriceType/PriceCost) come from
               # ColorData; the car's unlocked colors + default come from
               # MountData.ColorStr / DefaultColorId.
               "ColorData", "MountData",
               # Milestone 19/20: minigame + copy-scene + big-pack tables.
               # The copy-scene (105/107/127/515) and survive/exp/scuffle/big-
               # pack flows (246/273/276/260/648/272) are sourced from these
               # real tables instead of hand-rolled shapes.
               "CopySceneData", "CopySceneRewardData", "ScuffleData",
               # online missions (scuffle pane): the copy scene 1201's `str`
               # field carries an OnlineMissionData id -> MissionId (Class-7
               # kill-monster missions accepted via accept_mission{onlineId}).
               "OnlineMissionData",
               # kill-mission target counts (RequireNum) keyed by the
               # MissionData.LogicID of Class-7 / kill-monster missions.
               "KillTargetMissionData",
               # per-kill-mission required count (RequireNum) keyed by
               # MissionData.LogicID; the scuffle pane renders "n/RequireNum".
               "MissionRequireData",
               "DailyExpData", "BarFightCopyData", "SurviveBattleData",
               "BigPackageData", "BigPackageTimeListData",
               "SexMiniData", "SexMiniRewardData",
               "FirstBuyData", "DownloadRewardData",
               "MultiTowerData", "TowerData", "SlotData", "WildBossData",
               "PurchaseData", "EscortData",
               # slot machine: spin tier prices (SlotAutoData 1..4) + the reel
               # symbol catalog (SlotIconData) the client renders.
               "SlotAutoData", "SlotIconData",
               "Localization",
               # Milestone 9: the FULL Data.bundle inventory. These 54 tables
               # were shipped but never extracted — they carry the real title
               # ladder, daily missions, activity bosses, drop tables, level
               # seals, relife, police/wanted, announce/notify, mission
               # subtypes and ambient-scene tables.
               "AIData", "ActionData", "ActivityBossData", "ActivityMapData",
               "AnnounceData", "AttributeData", "BuffInfoData",
               "CamRockCurveData", "CamRockData", "CarMissionBlockData",
               "CharacterModelData", "ConsignBuyTabData",
               "CopyMountRewardData", "DailyMissionData", "DamageBoardTypeData",
               "EffInfoData", "EquipDrop", "FxEffectData", "LevelSealData",
               "LoadingUIData", "MapAreaInfoData", "MapConnectInfoData",
               "MessageData", "MissionKillNPCData", "ModelData",
               "ModelPartData", "MonsterData", "MoveTargetMissionData",
               "MultiDeliveryMissionData", "NPCDialogData",
               "NPCOptionDialogData", "NPCPathData", "NotifyData",
               "PoliceLevelData", "RandomData", "RefineLevelData",
               "RelifeData", "SceneComponentData", "ServerData",
               "ShowModelData", "SingleMapLockData", "SkillLabelData",
               "SneakingMissionData", "SoundData", "StoryData",
               "SurveyItemData", "SurveyMissionData", "TargetCarMissionData",
               "TeamData", "TimeLimitMissionData", "TimerActivityTipsData",
               "TitleData", "WeaponDrop")


def _read_text_assets(path: Path) -> dict:
    import UnityPy

    out = {}
    env = UnityPy.load(str(path))
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        d = obj.read()
        raw = getattr(d, "m_Script", None)
        if raw is None:
            raw = getattr(d, "script", b"")
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "surrogateescape")
        out[d.m_Name] = raw.decode("utf-8", "replace")
    return out


def _parse_table(text: str):
    """Return (field_names, list_of_row_dicts) for one Data.bundle CSV.

    Every table ships three leading rows: a Chinese label row
    (`,ID,名称,...`), a type row (`STRING,INT,...`), and the usable English
    header row (`*,ID,Type,...`). Some tables put the English header at row
    0; pick the candidate whose column names are readable ASCII so label-row
    matches (`ID` 奖励ID etc.) never shadow the real columns.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    rows = [ln.split(",") for ln in lines]
    # First-column header names beyond the usual "ID" (tower rows are
    # keyed by "FloorID", survive by "LayerID", etc.)
    KEY_HEADS = ("ID", "PartID", "Lv", "Key", "Day", "FloorID", "LayerID",
                 "Floor", "Layer", "level")
    candidates = [
        (sum(ord(c) > 0x7F for c in "".join(r[1:])), i)
        for i, r in enumerate(rows[:12])
        if len(r) > 2 and r[1] in KEY_HEADS
    ]
    if not candidates:
        return [], []
    # fewest non-ASCII header chars wins; earliest row breaks ties
    hdr = min(candidates, key=lambda t: (t[0], t[1]))[1]
    names = [n.strip() for n in rows[hdr][1:]]
    data = []
    for r in rows[hdr + 1:]:
        if not r or all(c == "" for c in r):
            continue
        vals = r[1:]
        if len(vals) < len(names):
            vals = vals + [""] * (len(names) - len(vals))
        data.append(dict(zip(names, vals[:len(names)])))
    return names, data


def _int(v, default=0) -> int:
    v = (v or "").strip()
    if v == "":
        return default
    try:
        return int(float(v))
    except ValueError:
        return default


def _build_equip_tables(tables: dict) -> dict:
    equip = {}
    _, equip_rows = _parse_table(tables["EquipData"])
    for r in equip_rows:
        iid = (r.get("ID") or "").strip()
        if not iid:
            continue
        equip[iid] = {
            "name": r.get("NAME", ""),
            "job": _int(r.get("Job"), -1),
            "position": _int(r.get("Position")),
            "basestatus": _int(r.get("Basestatus")),
            "bsv": _int(r.get("BSValue")),
            "status1": _int(r.get("Status1")),
            "es1v": _int(r.get("ES1V")),
            "status2": _int(r.get("Status2")),
            "es2v": _int(r.get("ES2V")),
            "exstatus": _int(r.get("ExStatus")),
            "exv": _int(r.get("ExV")),
            "qualityid": (r.get("QualityID") or "").strip(),
            "weapon_type": _int(r.get("WeaponType"), -1),
            "class": _int(r.get("Class")),
            "upgrade_max": _int(r.get("UpgradeMaxLevel")),
            # model the client swaps onto the character when this piece is worn
            # (visual.HeadId/BodyId/LegId/WeaponId use these per-part rows)
            "model": (r.get("ModelId") or "").strip(),
        }

    # QualityData: 6 consecutive rows per quality id (tiers white..red),
    # columns EquipQualityScore / AttQualityScore / AttInitialScore / Modulus
    # / EquipInherit / WeaponInherit / EquipStar0..7.
    quality = {}
    _, q_rows = _parse_table(tables["QualityData"])
    for r in q_rows:
        qid = (r.get("ID") or "").strip()
        if not qid:
            continue
        stars = [_int(r.get("EquipStar%d" % k)) for k in range(8)]
        quality.setdefault(qid, []).append({
            "name": r.get("NAME", ""),
            "EquipQualityScore": _int(r.get("EquipQualityScore")),
            "AttQualityScore": _int(r.get("AttQualityScore")),
            "AttInitialScore": _int(r.get("AttInitialScore")),
            "Modulus": _int(r.get("Modulus")),
            "EquipInherit": _int(r.get("EquipInherit")),
            "WeaponInherit": _int(r.get("WeaponInherit")),
            "EquipStar": stars,
        })

    # EquipmentUpgradeData: PartID -> Level -> 12 K values + upgrade costs
    # [ParamK1..4 (Bat), QJK1..4, NQK1..4, LevelupParameterK,
    #  LevelupParameterB, MoneyParameterK1, MoneyParameterB1]
    # (indices 12-15 are appended: equip_enhance(167) uses the EXP and money
    # curves — EquipData.GetUpgradeExpValByLevel / GetUpgradeMoneyByQualityAndLevel.)
    upgrade = {}
    _, u_rows = _parse_table(tables["EquipmentUpgradeData"])
    for r in u_rows:
        part = (r.get("PartID") or "").strip()
        if part == "":
            continue
        lvl = _int(r.get("Level"))
        if lvl <= 0:
            continue
        upgrade.setdefault(part, {})[str(lvl)] = [
            _int(r.get("ParameterK1")), _int(r.get("ParameterK2")),
            _int(r.get("ParameterK3")), _int(r.get("ParameterK4")),
            _int(r.get("QJParameterK1")), _int(r.get("QJParameterK2")),
            _int(r.get("QJParameterK3")), _int(r.get("QJParameterK4")),
            _int(r.get("NQParameterK1")), _int(r.get("NQParameterK2")),
            _int(r.get("NQParameterK3")), _int(r.get("NQParameterK4")),
            _int(r.get("LevelupParameterK")), _int(r.get("LevelupParameterB")),
            _int(r.get("MoneyParameterK1")), _int(r.get("MoneyParameterB1")),
        ]

    # BaseLvData: per-level recommended power + base attributes per class.
    base = {}
    _, b_rows = _parse_table(tables["BaseLvData"])
    for r in b_rows:
        lvl = (r.get("Lv") or "").strip()
        if not lvl:
            continue
        base[lvl] = {k: _int(v) for k, v in r.items() if k != "Lv"}

    return {"equip": equip, "quality": quality, "upgrade": upgrade, "base": base}


def _build_localization(tables: dict) -> dict:
    """Localization.csv is `KEY,备注,Chinese,English,French`; store the
    Chinese label per key so `#{NNNNN}` item names resolve to real text."""
    raw = tables.get("Localization", "")
    out = {}
    for ln in raw.replace("\r\n", "\n").split("\n"):
        if not ln.strip() or ln.startswith("KEY,"):
            continue
        parts = ln.split(",", 4)
        if len(parts) >= 3 and parts[0]:
            out[parts[0]] = parts[2]
    return out


def _build_named_rows(tables: dict, name: str, header_idx: int = 2,
                      require_id: bool = True) -> list:
    """Parse a table whose usable English header is at `header_idx`.

    Some bundle tables carry their column names further down (the first rows
    hold a Chinese label header plus the type row); `_parse_table` guesses
    wrong for those. Returns list of row dicts keyed by the English names.
    """
    raw = tables.get(name, "")
    if not raw:
        return []
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    rows = [ln.split(",") for ln in lines]
    if len(rows) <= header_idx:
        return []
    names = [n.strip() for n in rows[header_idx][1:]]
    out = []
    for r in rows[header_idx + 1:]:
        if not r or all(c == "" for c in r):
            continue
        vals = r[1:]
        if len(vals) < len(names):
            vals = vals + [""] * (len(names) - len(vals))
        d = {n: (vals[i] or "").strip() for i, n in enumerate(names) if n}
        if require_id and not d.get("ID"):
            continue
        out.append(d)
    return out


def _build_guild_skill(tables: dict) -> list:
    """GuildSkillData cards a Chinese-label header + type row above the
    usable English header (row index 2) and has NO `ID` column, so the
    generic parsers drop every row. Key rows by the `GuildSkillType`/level
    identity instead."""
    rows = _build_named_rows(tables, "GuildSkillData", header_idx=2,
                             require_id=False)
    return [r for r in rows if r.get("GuildSkillType") and r.get("SkillLevel")]


def _build_level_package(tables: dict) -> list:
    """LevelPackageData (v1.19 marks it 废弃了的数据表 = obsolete, but the
    client still reads `request_level_pack(256)` / `require_level_reward(262)`
    state off it). Header is at line index 2."""
    return _build_named_rows(tables, "LevelPackageData", header_idx=2)


def _build_level_reward(tables: dict) -> list:
    """LevelRewardData groups the same Chinese column names three times (one
    per reward index), so the generic `_parse_table` collapses them. Parse
    with the English-name row (index 2) as the header instead."""
    return _build_named_rows(tables, "LevelRewardData", header_idx=2)


def _build_game_tables(tables: dict) -> dict:
    out = {}
    for name in GAME_TABLES:
        if name == "Localization":
            out["Localization"] = _build_localization(tables)
            continue
        if name == "LevelRewardData":
            out[name] = _build_level_reward(tables)
            continue
        if name == "LevelPackageData":
            out[name] = _build_level_package(tables)
            continue
        if name == "GuildSkillData":
            # Chinese-label header + type row precede the usable English
            # header (row index 2) and there is no `ID` column.
            out[name] = _build_guild_skill(tables)
            continue
        if name not in tables:
            continue
        _, rows = _parse_table(tables[name])
        out[name] = rows
    return out


def main(argv) -> int:
    if not BUNDLE.exists():
        print("missing bundle:", BUNDLE, file=sys.stderr)
        return 1
    tables = _read_text_assets(BUNDLE)
    print("text assets:", len(tables))
    missing = [n for n in EQUIP_TABLES if n not in tables]
    if missing:
        print("missing equip tables:", missing, file=sys.stderr)
        return 1

    equip_tables = _build_equip_tables(tables)
    OUT_EQUIP.parent.mkdir(parents=True, exist_ok=True)
    OUT_EQUIP.write_text(json.dumps(equip_tables, ensure_ascii=False), "utf-8")
    print("wrote %s  equip=%d quality=%d upgrade=%d base=%d" % (
        OUT_EQUIP.name, len(equip_tables["equip"]),
        len(equip_tables["quality"]), len(equip_tables["upgrade"]),
        len(equip_tables["base"])))

    game_tables = _build_game_tables(tables)
    OUT_GAME.write_text(json.dumps(game_tables, ensure_ascii=False), "utf-8")
    print("wrote %s  tables=%s" % (OUT_GAME.name, list(game_tables)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
