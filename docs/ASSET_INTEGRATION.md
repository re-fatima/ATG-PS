# Asset & Table Integration

How the APK's content tables drive the server. All tables are extracted from
`Data.bundle` into `server/data/game_tables.json` by
`tools/extract_data_tables.py`; `server/game_data.py` exposes lazy accessors
used by the handlers.

## Tables present in game_tables.json (23)

| Table | Rows | Consumers |
|-------|------|-----------|
| `ItemData` | 683 | `economy.ITEMS` (names, sell price from `Price`, `type`/`subtype`, sort) |
| `BadgeData` | 72 | badge equip/merge (`UpgradeCount`, `UpgradeCost`), `game_data.badge_rows()` |
| `RefineData` | 132 | `equip_refine` cost tables, `game_data.refine_data()` |
| `ShowRewardData` | 1,987 | reward item tips, package/drop grants in `_grant_rewards` |
| `SkillData` | 185 | skill list/costs on login & level-up |
| `MissionData` | 624 | mission gating/objectives (`accept/completed`) |
| `NpcData` | 898 | world-entry NPC population |
| `MapInfoData` | 205 | map ids, scene names, `DirectLoad` flags |
| `ShopData` | 135 | shop refresh stock |
| `ConfigData` | 13 | game constants |
| `FunctionData` | 93 | `unlock_function_complete(268)` gating flags |
| `Localization` | 4,391 | `#{NNN}` indexed notice text |
| `EquipData`/`QualityData`/`EquipmentUpgradeData`/`BaseLvData` | (in `equip_tables.json`) | equipment math / combat value / appraise quality, pinned by `tests/test_equipment_math.py` |
| `LevelRewardData`/`StrongerData`/`MonthlyCardData`/`RetrieveData`/`InvestData`/`Ladder*`/`SignIn*` (empty) | — | parsed; not yet wired to active serverside flows |

## Mapping table → message

| Table | Delivered via |
|-------|---------------|
| `ItemData` | `sync_backpack`, `update_item`, `buy_result`, `sell` (vendor price) |
| `BadgeData` | `sync_badgepack_item`, badge merge cost/result |
| `EquipData`/`QualityData` | `equip_appraise` quality + base attrs, `character.equip` gameitem tags |
| `RefineData` | `equip_refine` cost + resulting part level |
| `SkillData` | `sync_skill_info` (540) push |
| `MapInfoData` | `update_game_server` / world entry scene selection |
| `MissionData` | `sync_mission_state`, `mission_can_complete` |
| `NpcData` | `npc_create` broadcasts |

## Note on "game_tables.json was never loaded"

Older code literals hard-coded a handful of items; Milestone 8 replaced the
`server/economy.py` item table with the real `ItemData` rows and added
`GD.badge_rows()` / `GD.refine_data()` / `GD.game_tables()` accessors, so the
full table file is now load-bearing at runtime (validate with
`python3 -c "from server import game_data; print(len(game_data.game_tables()['ItemData']))"`).