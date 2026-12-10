# Assembly & Data Audit

Milestone 8 reconstruction baseline: what evidence the server was built from,
where it came from, and how to re-extract it.

## Provenance

| Evidence | Source | Uses |
|----------|--------|------|
| Decompiled C# sources | `analysis/*.cs` — decompiled `Assembly-CSharp.dll` (Unity 4.7 / Mono, 32-bit armeabi-v7a) from the authorized v1.19 APK (`com.doodlemobile.vicecity`) | Protocol tags/specs, handler logic, UI flows (`*UIRootLogic.cs`, `*_handler.cs`) |
| Sproto protocol classes | `analysis/SprotoType/*.cs` — every `Protocol.<message>` request/response class with its exact field numbers/types | `server/protocol.py` `REQUEST_SPECS` / `RESPONSE_SPECS` names, tag table, and `tools/audit_protocol_coverage.py` |
| Game content tables | `server/data/game_tables.json` — full `Data.bundle` tables extracted with `tools/extract_data_tables.py` (UnityPy) | `server/game_data.py` accessors; economy items, prices, badge/refine data, localization |
| Equipment math tables | `server/data/equip_tables.json` — `EquipData`/`QualityData`/`EquipmentUpgradeData`/`BaseLvData` | `server/game_data.py` equipment math replica, pinned by `tests/test_equipment_math.py` |
| World-entry byte templates | `server/data/my_player_template.bin` / `my_player_movement.bin` / `dev_worldentry.json` (captured from the dev server) | `encode_main_player_create` patch + `_WORLD_ENTRY_PUSHES` replay |

## Client-side vs server-side surface

The v1.19 game is a *thin client*: movement simulation, NPC AI, UI, input and
most rules live in the client. The server is authoritative for persistence,
economy and cross-player state (world entry, chat, guilds, PvP). Because so
much logic is client-side, a faithful private server only needs to answer the
messages the client actually sends and push the state changes it consumes —
this is the boundary documented in `CLIENT_SERVER_MAPPING.md` and
`FEATURE_COVERAGE.md`.

## Re-extraction

```bash
# Re-extract game_tables.json + equip_tables.json from a Data.bundle
python3 tools/extract_data_tables.py <path-to-Data.bundle>
# Regenerate the protocol coverage table from analysis/ + server/protocol.py
python3 tools/audit_protocol_coverage.py     # writes docs/PROTOCOL_COVERAGE.md
```

`extract_data_tables.py` also pulls the `Localization` strings (4,391 rows)
used for indexed `#{NNN}` notice text the client forwards to the server.

## Version inventory

| Component | Version |
|-----------|---------|
| Client APK (`com.doodlemobile.vicecity`) | v1.19 (`1.012.019`) |
| Server-dictated data version (`ATG_DATA_VERSION`) | 235 (`RES_235` asset root) |
| Protocol classes in `analysis/SprotoType` | 409 |
| Content tables in `game_tables.json` | 23 (see `ASSET_INTEGRATION.md`) |