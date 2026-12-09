# Changelog

This project follows Milestones 1-7 of the reverse-engineering plan (see
`AGENTS.md`). Early milestones (1-6: inventory, tag extraction, asset
catalog, handler mapping, incremental implementation, integration testing)
are summarized from the historical working state; Milestone 7 work is listed
per commit.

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