# Auto Theft Gangsters v1.19 Revival Project

A research and preservation project focused on reverse engineering, documenting, and recreating the backend infrastructure of **Auto Theft Gangsters v1.19**, an abandoned Android multiplayer game.

The goal of this project is to understand how the original client works, recover lost functionality, and develop a new compatible server implementation to bring the game back online.

---

## Project Status

✅ **Revival server implemented** — a protocol-compatible Python backend now
lives in [`server/`](server/). Protocol/setup details for operators live in
[`research/server/README.md`](research/server/README.md) and the full RE notes
in [`AGENTS.md`](AGENTS.md).

✅ **Milestone 8 (systems audit & asset integration) done.** The inventory
now runs on the real `Data.bundle` tables: `economy.ITEMS` is rebuilt from
`ItemData` (560 real items with vendor prices), `BadgeData` drives badge
merge costs, `RefineData` drives `equip_refine`, and `equip_appraise`,
`equip_inhert`, `badge_merge` are fully implemented/tested. Every client RPC
tag now has a handler (140 total). See the audit docs in
[`docs/`](docs/IMPLEMENTATION_STATUS.md).

Implemented game systems: login/character flow, world AOI + movement sync,
chat, missions + daily missions, shops + car shop, full inventory (weapons,
armor, badges, fashion, storage, item packages), NPC combat with loot/exp/
level-ups, skills, respawn, guilds (create/join/donate/guild shop/ranks),
friends, mail, sign-in rewards, car/mount ownership, copy scenes (wave-based
dungeons with countdown + rewards), the rank PvP ladder (matchmaking,
score/history/win-count rewards), the endless tower climb (floors, rewards,
reset, wipe-out), the slot machine (spins + accumulating sum-reward pool),
map/line switching + teleport points, client progress tags (tutorial,
function unlocks, renames), the open-world wild boss raid (shared boss HP
pool, boss info + entry sync), the survive mode (escalating NPC waves,
wave-scaled rewards, best-wave leaderboard), the weekly guild battle
(tags 285–295 / 662–677 with the real schedule from the client's
`GuildBattleData`), the daily retrieve 找回 welfare flow (`request_
retrieve_info(278)`/`request_retrieve(279)` with real `RetriveData` prices +
per-level `AdaptData`→`ShowRewardData` rewards), and the guild activity
panes — the guild city map (`request_guild_map_info(319)`→689 with real
`GuildCaptureData` nodes 101-105), city domination (`request_domin_info(310)`
→684 with real `DominData` buildings), the guild activity tab
(`request_guild_boss(195)`→599), the city damage ranking
(`request_guild_map_domine_top(318)`→688) and the city reward claim
(`request_guild_map_reward(320)`→690). Guild-city node ownership and city
domination persist in the `guild_capture` + `dominium` tables.

Content uses the real values recovered from the APK's `Data.bundle`
(`server/game_data.py`): the three playable professions (Batfighter, Boxer,
Gunner), 24+ weapons across 8 tiers per class, 7 real vehicles with real
CarData stats, real consumables/tickets with ItemData prices, and the real
per-class skill groups. `server/game_data.py` also faithfully replicates the
client's equipment math (base attrs from `BSValue*QualityModulus + K*level`,
appraised quality, combat value), pinned by
[`tests/test_equipment_math.py`](tests/test_equipment_math.py).

---

## Supported client versions

- **Auto Theft Gangsters v1.19** (`com.doodlemobile.vicecity`),
  Android APK, data version **235** (`ATG_DATA_VERSION` defaults to `235`).
- Signed with the Unity 4.7 / Mono (32-bit armeabi-v7a) runtime; gate over
  raw TCP `gangsterlogin.galaxyaura.com:9777`, game hop `:9555`.
- The protocol was verified end-to-end against the real client on a rooted
  phone via Frida (login → character → world entry → in-game heartbeats).

---

## Prerequisites

- **Python 3.10+** (the server itself uses only the standard library:
  `asyncio`, `sqlite3`, `struct`, ... — no third-party runtime deps).
- For tests: `pytest` and `pytest-asyncio` (`pip install pytest pytest-asyncio`).
- To run/analyze the client (optional): a v1.19 APK, an Android device/emulator,
  and `frida`/`frida-server` for the on-device redirect (`tools/frida/`).

---

## Setup & configuration

All configuration is via environment variables; there is no config file.

| Variable            | Default           | Meaning                                 |
|---------------------|-------------------|-----------------------------------------|
| `ATG_SINGLE_PORT`   | `1`               | `1` = one listener, `0` = gate + game   |
| `ATG_PORT`          | `13103`           | Single-mode listener port               |
| `ATG_GATE_PORT`     | `9777`            | Login gate port (two-port mode)         |
| `ATG_GAME_PORT`     | `9555`            | Game server port (two-port mode)        |
| `ATG_ADVERTISE_PORT`| listen port       | Port advertised in the server list      |
| `ATG_ADVERTISE_IP`  | `78.154.103.21`   | IP advertised in the server list        |
| `ATG_BIND_HOST`     | `0.0.0.0`         | Listen address                          |
| `ATG_DB_PATH`       | `atg_server.db`   | SQLite database file                    |
| `ATG_SERVER_NAME`   | `Revival-1`       | Server name shown in server list        |
| `ATG_DATA_VERSION`  | `235`             | `dataVersionCode` the gate advertises   |

The gate advertises a `game_server` with IP/port from `ATG_ADVERTISE_IP` +
`ATG_ADVERTISE_PORT`, so operators behind NAT should point those at their
public address (see `tools/publish_server.sh` for a TTL-limited public
tunnel).

## Run the server

```bash
python3 -m server.main               # single-port: gate + game on :13103
ATG_SINGLE_PORT=0 python3 -m server.main   # legacy gate :9777 + game :9555
```

Logs go to stdout. For a repeatable clean state:

```bash
ATG_FRESH_DB=1 python3 -m server.main   # wipe + recreate the database
python3 tools/reset_db.py               # same, as a standalone script
```

## Point the client at the server

The client hardcodes `gangsterlogin.galaxyaura.com:9777`. Redirect it to the
server (choose one):

1. **Frida hook (rooted phone)** — `tools/frida/atg_redirect.js` rewrites the
   `connect()` target and a bind-mounted hosts file fixes Mono's DNS lookup.
   See the "On-device redirect" section of `AGENTS.md`.
2. **Repacked APK** — patch the host string under `assets/bin/Data/...`, re-sign.
3. **Local VPN / adb reverse** — map the original host:port to the server.

Only the login host needs redirecting: the gate returns the game-server
address in `update_game_server`/`verfiy`, so the client hops automatically.

---

## High-level architecture

```
Client (v1.19 APK, Unity 4.7)
        │  raw TCP, sproto-over-length-prefixed frames
        ▼
server/main.py ──► server/server.py ─ socket accept / frame loop
        │                  │
        │                  ├─ protocol.py    tag tables + request/response specs
        │                  ├─ sproto.py      binary (de)serializer
        │                  ├─ handlers*.py   message handlers
        │                  ├─ world.py       AOI, NPC sim, server pushes
        │                  ├─ economy.py     content/sim tables
        │                  ├─ game_data.py   client-faithful data + equipment math
        │                  └─ db.py          SQLite persistence
        ▼
SQLite (accounts, characters, items, guilds, mails, ...)
```

Key points:

- **Single listener protocol switch** — `server.main` demuxes gate vs game
  messages on one socket; `update_game_server`/`visitor`/`verfiy` are gate,
  everything else is game.
- **Server push model** — most state is pushed asynchronously
  (`sync_*`/`ret_*`/`notice_*` tags), not returned per RPC.
- **Spec audit tool** — [`tools/check_protocol_specs.py`](tools/check_protocol_specs.py)
  cross-checks `REQUEST_SPECS`/`RESPONSE_SPECS` against the decompiled
  `SprotoType/*.cs` classes to catch wire-type mismatches (see
  **Protocol documentation** below).
- The `AGENTS.md` device/protocol notes document the proven on-device Frida
  redirect, the asset self-hosting flow, and resolved blockers.

---

## Protocol documentation

- **[`docs/protocol.md`](docs/protocol.md)** — full protocol spec.
- Milestone 8 audit docs: [`FEATURE_COVERAGE.md`](docs/FEATURE_COVERAGE.md),
  [`CLIENT_SERVER_MAPPING.md`](docs/CLIENT_SERVER_MAPPING.md),
  [`ASSET_INTEGRATION.md`](docs/ASSET_INTEGRATION.md),
  [`DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md),
  [`IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md),
  [`ASSEMBLY_AUDIT.md`](docs/ASSEMBLY_AUDIT.md).
- **[`research/notes/protocol_tags.json`](research/notes/protocol_tags.json)** —
  tag → message-name mapping (409 tags).
- **[`research/notes/HASHES.md`](research/notes/HASHES.md)** — captured
  message evidence/hashes.
- **[`server/protocol.py`](server/protocol.py)** — authoritative
  `REQUEST_SPECS` / `RESPONSE_SPECS` (tag → `{field: kind}`).
- **[`analysis/SprotoType/*.cs`](analysis/SprotoType/)** — decompiled client
  SprotoType classes used as ground truth.
- **`tools/check_protocol_specs.py`** — run it after editing specs:

  ```bash
  python3 tools/check_protocol_specs.py   # reports wire-type mismatches, 0 = clean
  ```

  Convention: `REQUEST_SPECS` must match the client's `request` class, server
  replies the client's `response` class, and client **pushes** are decoded via
  the `request` class. A wire-type mismatch at a shared tag (string vs int) is
  what desyncs sproto and silently drops a frame — the primary bug class.

---

## Database schema / persistence

Persistence is a single SQLite file (`atg_server.db` by default) managed by
`server/db.py` (plain `sqlite3`, created at startup). Tables:

- `accounts` — id, account_key, created/last login. `visitor` mints a
  **fresh** account per first install (one install = one save);
  `config.STABLE_VISITOR` opts back into the legacy stable-guest heuristic.
- `characters` — profile (name, level, profession, gold/diamond, map, pos),
  plus `current` flag for the picked character (survives the game-hop
  reconnect). `data` JSON column holds extended state.
- `items` / `item_attrs` — inventory, with `index_id < 10000` = bag items,
  `>= 10000` = worn-gear slots (wire uses `10000 + slot`). `item_attrs` holds
  per-item `quality` / upgrade `level` / `appraise` / `random_attri` — the
  state appraise, refine and equip-inherit read and write.
- `missions`, `equip_slots`, `storagepack`, `skills` — per-character progress.
- `guilds`, `guild_members`, `guild_requests`, `guild_log`,
  `guild_battle`, `guild_battle_members`, `guild_battle_guess` — guild + war;
  `guild_capture`, `dominium` — guild-city node ownership + city domination.
- `friends`, `mails`, `progress` (tutorial/function-unlock tags), `pvp_history`.

Use `tools/reset_db.py` or `ATG_FRESH_DB=1` for a clean slate.

---

## Testing

```bash
pip install pytest pytest-asyncio
python3 -m pytest tests/           # full suite (144 tests, ~73 s)
```

Every handler ships with unit/integration tests that drive a real server over
a socket (no mocks). Key suites:

- `test_sproto.py` — binary codec round-trips.
- `test_equipment_math.py` — pins reconstructed equipment math vs real tables.
- `test_e2e.py` — full login/character/world flows, movement broadcast.
- `test_game_systems.py`, `test_guild_battle.py`, `test_guild_city.py`,
  `test_world_entry.py`, `test_economy.py`, `test_pvp_dungeons.py`,
  `test_wild_survive.py` — per-system flows using distinct accounts where
  multiple players are needed.

The Mono sim harness (`tools/sim_client/`) drives the **original**
`Assembly-CSharp.dll` through the real client networking/sproto code; e.g.
`python3 tools/sim_client/run_sim_client.py --scenario \
tools/sim_client/scenarios/guild.json` verifies all five guild activity
panes on the real client (39 PASS, 0 FAIL).

---

## Troubleshooting

- **Client stuck on "Connecting to update server…"** — the gate domain is dead
  (NXDOMAIN); the phone's hosts file must map `gangsterlogin.galaxyaura.com`
  and `gangsterlogin2.galaxyaura.com` to the server IP (Mono's resolver is
  not intercepted by libc hooks).
- **Loading bar stuck / "98%" / reconnect loop** — a server push the client
  needs never arrived. Check `logcat -d | grep "Unity   :"` for sproto
  decode exceptions; replay the world-entry push burst (`_WORLD_ENTRY_PUSHES`).
- **Frames silently ignored** — a wire-type mismatch in a request spec
  desyncs sproto. Run `tools/check_protocol_specs.py` and fix the flagged tag.
- **Fresh state** — `ATG_FRESH_DB=1` wipes accounts/characters.
- **Public access** — free tunnels expire (~60 min); re-run
  `tools/publish_server.sh` and update the Frida `TARGET_IP`/`TARGET_PORT`.

---

## Known limitations

- **Map-scene assets are not self-hosted.** The APK ships only built-in
  `level0`/`level1` and no `Bundle/Scene/*.bundle`; the CDN is dead, so
  streamed map scenes (e.g. `DSJ_GTA`) cannot load — world entry is verified
  in the loading pipeline but the 3D scene itself may be unavailable.
- **Provisional field layouts** for systems whose `SprotoType` classes did not
  survive decompilation (some dungeons/PvP/tower/slot messages) follow the
  server's conventions and are documented as provisional in
  `research/server/README.md` and `AGENTS.md`.
- **Account recovery** (`retrieve_account`) is not supported.
- **One server → one data version** — the gate always reports `235`.
- Some niche UI panels may not update because the client depends on additional
  pushes not yet reproduced.

---

## Legal compliance

This is a **reverse-engineering / interoperability** research project for an
abandoned game. Only authorized client binaries and open sources are used; no
DRM is bypassed and no encrypted secrets are extracted. Reverse engineering
for interoperability is permitted for a legitimate user under applicable law
(e.g. EU Software Directive 2009/24/EC). This repository holds **no game
client code or copyrighted assets**; it contains protocol documentation and an
independent server implementation derived from observed behavior. The original
game and its assets belong to their respective rights holders (Doodle Mobile).

---

# Goals

- Preserve the original game client and protocol knowledge
- Recover game assets and configuration data from the APK
- Document the original protocol (the "missing documentation")
- Build and maintain a compatible replacement server
- Restore online functionality to the original client

---

# Contributions

Useful contributions:

- Old APK versions and captures
- Server information and gameplay recordings
- Protocol documentation / decompiled class notes
- Pull requests with passing tests

---

# Credits

Original Game: **Auto Theft Gangsters v1.19** — Original Developer:
**Doodle Mobile** — Project: **Community Revival Research**.
