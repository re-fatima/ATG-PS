# Changelog

This project follows Milestones 1-8 of the reverse-engineering plan (see
`AGENTS.md`). Early milestones (1-6: inventory, tag extraction, asset
catalog, handler mapping, incremental implementation, integration testing)
are summarized from the historical working state; Milestones 7-8 work is
listed per commit.

## Milestone 8 — Client→server reconstruction, systems audit & asset integration

### 2026-12-10 — Level-reward welfare flow (LevelRewardData / LevelPackageData)

- **Welfare "earn at level" flow implemented.** The client opens the
  `LevelRewardRootLogic` panel from the live `ret_level_reward(674)` push —
  a map of `level_reward` blobs `{ID(string), state}` whose bits 0..2 are the
  three line rewards (`TargetLevel1..3`) and bit 3 the big reward
  (`RewardItem`/`RewardNum`; real row 1 = ItemData 1003 diamonds ×100).
  `h_request_level_reward(296)` serves all real `LevelRewardData` rows with
  the per-character persisted bitset; `h_receive_level_reward(297)` grants
  the line/show rewards from the APK tables, deducts paid-line prices
  (`PriceType3`), enforces level targets and the all-lines-unlocked rule for
  the big reward, then re-pushes `get_level_reward(675)` (state map + granted
  `item` list). The 675 push is what the client's `get_level_reward_handler`
  uses to close the wait box and sync `welfareData`/`AddRewards` — the client
  has **no rpc response handler for 297** (no reply sent, matching the real
  server). State lives in `progress.level_reward_<id>` per character
  (`db.get_level_rewards`/`set_level_reward_state`).
- **Obsolete level-pack table still honored as a feature.** v1.19 marks
  `LevelPackageData` "废弃了的数据表", but the client still reads it via
  `request_level_pack(256)`/`require_level_reward(262)` and renders
  `LevelRewardGetLogic`. The server serves all 7 rows (`ret_request_level_pack
  (644)`, `level_pack` `{ID, state}`), unlocks a pack when the player hits its
  `LvTarget` and records the claim in `progress`.
- **Extraction re-run**: `tools/extract_data_tables.py` gained
  `_build_level_package()` (real `LevelPackageData` rows → `server/data/
  game_tables.json`) alongside the existing `LevelRewardData`/
  `ShowRewardData` tables.
- **Verification** — new `tests/test_level_reward.py` (7 tests): full
  request→push→grant→persist→isolation cycle for line rewards, paid line
  cost, big-reward gating + diamond grant, account isolation, and the pack
  claim path. Full suite: **124 passed (~41 s)**; coverage audit regenerated
  (`tools/audit_protocol_coverage.py`: handlers 147 / req specs 104 / resp
  specs 129).

### 2026-12-09 — Milestone 8 completion

- **Real ItemData integration** (`server/economy.py`): `ITEMS` rebuilt from
  the APK table — 560 real items across 8 types, `#`-separated `Price` lists
  parsed (first value = vendor price), `h_sell_item` now pays the real price;
  badge/fashion items (50001, 40101…) resolved from `ItemData` + `BadgeData`.
- **New equipment/badge handlers** (`server/handlers.py`, `server/protocol.py`):
  `equip_appraise(303)` (gold fee → roll random attrs → quality from score →
  refresh + backpack sync), `equip_refine(183)` (cost/amount from real
  `RefineData`), `equip_inhert(184)` (level transfer, documented
  simplification of the EXP curve), `badge_merge(199)` (consume
  `UpgradeCount` copies + `UpgradeCost` cash → next badge, from `BadgeData`).
  Specs match the decompiled `*UIRootLogic.cs` request/response classes.
- **Full RPC coverage**: `facebook_link/unlink(5,6)` no-op acks and
  `sync_skill_info(540)` ack consumers added; handlers 140/140 client RPCs
  (only `ask_confirm(601)`, a server→client push we never emit, is unhandled).
- **M8 audit docs** — `docs/ASSEMBLY_AUDIT.md`, `CLIENT_SERVER_MAPPING.md`,
  `FEATURE_COVERAGE.md`, `ASSET_INTEGRATION.md`, `DATABASE_SCHEMA.md`,
  `IMPLEMENTATION_STATUS.md`; README updated (Milestone 8 status, schema,
  test count).
- **Verification** — full pytest suite: **95 passed (~27 s)** incl. new
  `tests/test_refine.py`, `tests/test_badge_merge.py`,
  `tests/test_equip_inhert.py`; `tools/check_protocol_specs.py`: 0 issues;
  `tools/audit_protocol_coverage.py`: handlers 140 / req specs 96 / resp
  specs 123.

## Milestone 7 — Repository completion, tag coverage, bug fixes, documentation

### 2026-12-09 — Milestone 7 completion

- **Protocol spec audit tool** — `tools/check_protocol_specs.py` parses every
  decompiled `SprotoType/*.cs` request/response class and cross-checks
  `REQUEST_SPECS`/`RESPONSE_SPECS` for wire-type mismatches, teaching it about
  server-initiated reply inversion (`sync_skill_info` 540) and one-way push
  audits. **Final state: `total issues: 0`**; uncovered client types (informational):
  301.
- **Wire-type fixes from the audit** (`server/protocol.py` + handlers):
  - `SET_GUILD_BATTLE_MEMBER` sends an integer characterId list (`ia`), not a
    string-array blob; handler + `tests/test_guild_battle.py` updated.
  - `SKILL_USE`, `ACCEPT_DAMGE`, `ATTACK_LOCAL_NPC` and other request/response
    specs corrected to the decompiled client classes.
  - Removed duplicate `SYNC_COPYSCENES_INFO` response key.
- **Checker name-map fix** — `CONTAINER_*` enum constants (values 0-6) shadowed
  the real gate tags `visitor/verfiy/login` (2/3/4) in the reverse tag→name
  map, producing bogus `NO-CLIENT-TYPE` noise; they are now skipped, and
  `map_ready` (100, no SprotoType dump) is treated as a verified empty body.
- **Codebase cleanup** (`server/` + checker): removed dead imports/variables
  (`economy` GD alias kept minus its dead parts, `verify_account`/`level` in
  handlers, `kind_def` in world, `time` in pvp/wild handlers).
  Exception/regression caught: `economy.PROFESSIONS` is a re-export the
  handlers rely on — restored after the lint pass flagged it.
- **README rewritten** — full documentation: overview, supported client
  versions, prerequisites, setup/config env table, run commands,
  client-redirect options, architecture, protocol-doc links + audit tool,
  SQLite schema, testing, troubleshooting, known limitations, legal notes.
- **Verification** — full pytest suite: **80 passed (~25 s)**; server starts
  cleanly in single-port mode (`0.0.0.0:13103`); `check_protocol_specs.py`:
  0 issues.

## Milestones 1-6 — implemented game systems (stable baseline)

From prior working state:

- **Milestone 1-3**: APK/DLL disassembly, asset extraction from `Data.bundle`
  (`tools/extract_data_tables.py`, UnityPy) into
  `server/data/{equip_tables,game_tables}.json`; protocol tag inventory in
  `research/notes/protocol_tags.json`.
- **Milestone 4-5**: protocol→handler mapping with docs in
  `research/server/README.md` and `docs/protocol.md`; incremental handlers
  with per-system pytest suites.
- **Milestone 6**: end-to-end client flows verified live via Frida against the
  real APK (login → character → world entry → heartbeats).

Systems: login/character flow, world AOI + movement sync, chat, missions +
daily missions, shops + car shop, inventory (weapons/armor/badges/fashion/
storage/packages), NPC combat + loot/exp/levels, skills, respawn, guilds,
friends, mail, sign-in rewards, cars/mounts, copy-scene dungeons, rank PvP
ladder, tower climb, slot machine, map/line switching, client progress tags,
wild boss raid, survive mode, weekly guild battle.

## Notable fixed bugs (pre-Milestone 7)

- `main_player_create` double-wrap broke scene load (frozen at 98%) — push
  the pre-encoded body verbatim; complete `character` blob from the captured
  1453-byte template.
- Type 268 `unlock_function_complete` request spec was `{0:"i"}` but field 0 is
  a string id — desynced sproto and killed the reconnected session.
- `character_pick` reply must be `{0:1}`; gate→game handoff forced by closing
  the gate after the world-entry pushes.
- Frida `ipToU32`/`u32ToIp` byte-order bug; relay `enqueue()` never registered
  results; `visitor` returns a stable guest account.