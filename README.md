# Auto Theft Gangsters v1.19 — Backend Reconstruction (Handoff)

A research and preservation project that reverse-engineers **Auto Theft
Gangsters v1.19** (`com.doodlemobile.vicecity`, Unity 4.7 / Mono, data
version **235**) and rebuilds a compatible online backend from the original
client. The client is treated as the **source of truth**: every protocol
spec, response shape and game system is verified against the decompiled
classes (`analysis/`), the real `Data.bundle` tables, and finally against
the **original `Assembly-CSharp.dll` running headlessly under Mono**.

> This file is the **handoff document**. It describes exactly where the
> project stands, what is verified, what is still open, and how to keep going.
> For the full per-session reverse-engineering notes read `AGENTS.md`; for
> the per-tag protocol report regenerate `docs/PROTOCOL_COVERAGE.md`.

---

## Handoff status (2026-12-10)

Everything below is committed on `main` and covered by the regression suite
(**187 passed, 9 skipped** — the skips are real-client sim scenarios that
need `mono-complete`).

| | System | Status |
|--|--------|--------|
| M13 | Consign / auction house (186–190 → 593–597) | ✔ verified vs **original client** |
| M14 | Team / multi-copy (lifecycle + matchmaking stubs) | ✔ verified vs **original client** |
| — | Friends / social sub-system (apply/approve/refuse, enemy list) | ✔ verified vs **original client** |
| — | PK mode `request_change_pk_mode` (226) | ✔ committed, HP/pkMode repaint via `aoi_update_attribute` |
| — | In-world PvP `local_character_attack` (128) | ✔ committed, damage + authoritative HP sync + relife push |
| — | Leaderboard `request_top_rank_list` (191 → 598) | ✔ committed, FIGHT/LEVEL/GUILD from real DB |
| — | Quick-use potion `change_potion` (185 → char.potionIndex tag 12) | ✔ committed, persists + rides spawn blob |
| — | Mount customization (`mount_use_color` 241 → 632, `change_mount_state` 267, car list/equip rewired to 630/631 pushes, `MountData`/`ColorData` tables) | ✔ committed, colors persist in `characters.car_colors` |
| — | Enemy-revenge warp `gather_other_player` (321) | ✔ committed, consumes `EnemyWarpToolItem` (5025), resolves target map/pos (online else DB), teleports via fresh `enter_map` + spawn push |
| 16 | Mission dialogs / surveys (`update_misison_parm` 178 / `update_misison_complete` 182) | ✔ committed, sub-step advance until objectives met → complete pays reward + auto-accepts chain |
| — | Team protocol audit (`gather_team` 177) | ✔ closed: registered but **never sent** by the client (dead protocol, no behavior guessed) |
| — | README rewritten as this handoff; `pytest.ini` added | ✔ |

On top of the long list of fully rebuilt systems (see
[Verified systems](#verified-systems) below): accounts/sessions, character
create/list/pick, world AOI + movement, chat + offline mail, missions,
shops, full inventory + appraise/refine/inherit/badge-merge (real
`EquipData`/`QualityData` math), skills (bar slots + positions + weapon
signatures), NPC combat, respawn, guilds + all five activity panes, friends,
mail, sign-in/rewards, cars/mounts, copy scenes, PvP rank ladder, tower,
slot machine, teleports, tutorial tags, wild boss raid, survive mode, weekly
guild battle, daily retrieve, dance, welfare/VIP, invest/daily-active/daily
buy packs, download reward, teams, PK, in-world PvP, leaderboards.

---

## Run the server

```bash
python3 -m server.main                     # single-port: gate+game on :13103
ATG_SINGLE_PORT=0 python3 -m server.main   # legacy gate :9777 + game :9555
```

Clean state:

```bash
ATG_FRESH_DB=1 python3 -m server.main   # wipe + recreate the database
python3 tools/reset_db.py               # same, standalone
```

Configuration is entirely via environment variables (`ATG_PORT`,
`ATG_BIND_HOST`, `ATG_ADVERTISE_IP`, `ATG_DB_PATH`, `ATG_DATA_VERSION`, …) —
there is no config file. See `server/config.py`. Existing SQLite databases
are migrated automatically on boot (an explicit `PRAGMA table_info` migration
list in `server/db.py` adds new columns like `pk_mode`/`potion_index`).

## Point the real client at the server

1. **Headless — no device**: the Mono sim harness (next section).
2. **Frida hook on a rooted phone** — `tools/frida/atg_redirect.js` rewrites
   `connect()` for `:9777`/`:9555` and a bind-mounted hosts file fixes Mono's
   DNS. Full device procedure in `AGENTS.md` ("On-device redirect").
3. **Repacked APK / local VPN** — only the login host needs redirecting; the
   gate returns the game-server address in `verfiy`, so the client hops
   automatically.

## The real-client headless tool (Mono sim harness)

The most important verification tool for continuation work is
**`tools/sim_client/`**. It runs the **original, unmodified
`Assembly-CSharp.dll`** under Mono on x86_64 and drives it against a live
server, so every request and every response/push is generated and decoded by
the client's *own* networking and sproto code (`SocketAPI`, `NetLogic`,
`NetSender`/`NetReceiver`, `Protocol`, all `SprotoType.*`). Nothing on the
client side is reimplemented — a passing run proves the server speaks bytes
the real client can handle, and vice versa.

Build & run:

```bash
bash tools/sim_client/build.sh                 # needs mono-complete
python3 tools/sim_client/run_sim_client.py --scenario-file \
    tools/sim_client/scenarios/team.json       # e.g. the team lifecycle
```

Scenarios are data-driven JSON (`rpc`, `wait_pushes`, `pump`) — any server
feature can be exercised with no C# changes. Every push tag that has a client
`Request` type is auto-decoded by the original client and logged, so server
pushes whose shape is wrong surface as real decode exceptions, not silent
drops. `python3 -m pytest tests/test_sim_client.py -v` wraps it (skipped if
mono is absent). Existing scenarios: `login`, `spawn`, `play`, `capture`,
`team.json`, `consign.json`, `guild.json`, `signin.json`, `dance.json`,
`friends.json`.

---

## Verified systems

The authoritative per-system audit is `docs/FEATURE_COVERAGE.md` and the
per-tag report is `docs/PROTOCOL_COVERAGE.md`. Quick summary:

- **Account/session**: visitor registration (fresh account per install,
  `config.STABLE_VISITOR` opts back into stable-guest), `verfiy` →
  `login` → gate→game handoff (`dataVersionCode=235`), multi-account
  isolation, account switching, `characters.current` survives the hop
  reconnect. `tests/test_accounts.py`.
- **Character**: create/list/pick, real `BaseLvData` attrs, level/exp,
  currencies, respawn.
- **World**: `enter_map`/`main_player_create` (+~50 captured dev pushes) →
  `map_ready`, AOI, movement, NPC combat + loot/exp, `accept_damge`,
  **in-world PvP (128)** gated by **PK mode (226)** with authoritative HP
  sync + `notice_relife_player`, map/line switching + teleports.
- **Items/economy**: 560 real items from `ItemData`, backpack/storage,
  sell/buy/use/open packages, `equip_appraise(303)`/`refine(183)`/
  `inherit(184)`/`badge_merge(199)` (real `EquipData`/`QualityData` math),
  `equip_enhance(167)` (real EXP curve), consign auction house.
- **Skills**: bar slots/positions (dev-canonical layout), weapon-signature
  skill learned at create, `SYNC_SKILL_INFO`/`CHANGE_SKILL_POSITION`/
  `CHANGE_SKILL_INDEX`/`SKILL_LEVEL_UP`.
- **Social**: friends + enemies (add/del/search/random/useinfo/apply/
  approve/refuse — all via `ret_*`/`notice_*` **pushes**, never inline
  responses), offline chat + mail.
- **Guilds**: create/join/donate/ranks/skills/invite, weekly city battle
  (real schedule), all five activity panes, city capture + domination +
  boss + damage rank + rewards.
- **Progression events**: missions + daily, sign-in (7/30d), welfare,
  level packs, daily retrieve, daily active, daily buy, invest pack, VIP /
  monthly card, dance, download reward, wild boss raid, survive mode, tower,
  slot machine.
- **Mission dialog flow (178/182)**: `update_misison_parm` advances one
  sub-step per dialog OK until the `MissionData` count is met (state flips
  to complete), `update_misison_complete` pays the reward + auto-accepts the
  chain mission — both fire-and-forget pushes backed by the real 622-mission
  `MissionData` table (`tests/test_mission_dialog.py`).
- **Leaderboard (191→598)**: FIGHT / LEVEL / GUILD boards from real DB.
- **Quick-use potion (185)**: selection persisted (`characters.potion_index`)
  and carried in the spawn blob (`character.potionIndex` field 12).

### What is verified vs. what is assumed

- **Verified against the original client under Mono** (headless real client):
  login/create/pick wire, world-entry push burst, move/chat/unlock, consign
  cycle, retrieve, sign-in, welfare, dance, guild panes, team lifecycle,
  friend/enemy useinfo.
- **Verified against the real phone client via Frida**: full login → world
  entry → `map_ready` → in-game (equip, chat, heartbeats) with no decode
  errors. Device flow in `AGENTS.md`.
- **Pinned against real data tables**: equipment math
  (`tests/test_equipment_math.py`), item prices, refine/quality/badge tables.
- Everything else is explicitly documented as provisional in the docs below.

---

## Protocol documentation & conventions

- `docs/protocol.md` — protocol overview; the audit docs in `docs/`
  (`FEATURE_COVERAGE.md`, `CLIENT_SERVER_MAPPING.md`, `ASSET_INTEGRATION.md`,
  `DATABASE_SCHEMA.md`, `IMPLEMENTATION_STATUS.md`, `ASSEMBLY_AUDIT.md`,
  `PROTOCOL_COVERAGE.md`).
- `server/protocol.py` — authoritative request/response specs.
- `analysis/SprotoType/*.cs` — the decompiled client classes, i.e. truth.
- `research/notes/protocol_tags.json` — tag → name map (409+ tags).

Conventions (enforced by `tools/check_protocol_specs.py`; run it after spec
edits — 0 issues = clean):

- `REQUEST_SPECS` match the client's `request` class; server replies use the
  client's `response` class; **client pushes are decoded via the `request`
  class** (`Sync`/`Ret`/`Notice` handlers receive `X.request`). A wire-type
  mismatch at a shared tag (string vs int) desyncs sproto and silently drops
  a frame — the primary bug class.
- Server-initiated acks invert roles: server pushes the `request` class and
  the client replies with its `response` class (`SYNC_SKILL_INFO` 540, …).
- Some client "requests" are fire-and-forget with **no response class**
  (`change_potion` 185, most friend requests) — feedback arrives as a `ret_*`
  / `notice_*` **push**, never `s.respond`.

---

## Project layout

```
server/            Python backend (stdlib only)
  main.py          GameServer: sockets, session routing, runtime registries
  server.py        frame loop / sessions
  protocol.py      tag tables + REQUEST_SPECS/RESPONSE_SPECS (the authority)
  sproto.py        sproto binary (de)serializer
  handlers*.py     message handlers (handlers_team.py = M14 team mixin)
  world.py         AOI, NPC sim, server pushes, WorldPlayer
  economy.py       content tables (items, copies, NPCs, shops, …)
  game_data.py     client-faithful data + equipment math
  db.py            SQLite persistence (one file, table per system)
analysis/          decompiled client sources (Unity C#) used as ground truth
tools/             frida (device), relay, sim_client (headless real client)
docs/              protocol + milestone audit docs
tests/             pytest suite (real server over a socket, no mocks)
research/          client dumps, notes, extracted tables
```

## Testing

```bash
python3 -m pytest tests/ -q     # full suite (274 passed, ~4.2 min; sim tests run when mono+sim_client are built)
```

Every handler ships integration tests that drive a real server over a socket
(distinct accounts where multiple players are needed; no mocks). Multi-player
suites: `test_friends.py`, `test_team.py`, `test_economy.py`,
`test_game_systems.py`, `test_guild_battle.py`, `test_world_entry.py` (incl.
PvP HP-sync + leaderboard + potion), `test_pvp_dungeons.py`,
`test_wild_survive.py`, `test_rank_list.py`, `test_mission_dialog.py`,
`test_gather_other_player.py`.

---

## Handoff — next steps for the next session

Current coverage baseline (regenerate with
`python3 tools/audit_protocol_coverage.py`): client tags **409**, server
handlers **202**, request specs **162**, response specs **155**, unhandled
client→server request tags (**<500**) **23**.

The audit table in `docs/PROTOCOL_COVERAGE.md` marks every unhandled tag.
Ranked candidates to tackle next (each: client-path trace → implement →
spec-audit → e2e test → real-client scenario):

1. **`ask_pickup_item` (119)** — dangling loot pickup. The client's
   `ObjDropItem` walks over a drop (CheckPickRange 5f, interval 0.5f) and
   sends `{serverId long}`; `drop_item_info` (527) pushes already exist in
   `_spawn_test_env`, the pickup grant + `update_item`/`aoi`-broadcast and
   loot-owner/permission rules are not yet implemented.
2. **`select_pk_character` (135)** — pick a target G for PK in PK mode
   (client `SelectPKCharacter` flow); request/response classes exist, no
   handler yet (one of only 23 unhandled <500).
3. **`real_pvp_register` (138) / `car_chase_result` (193) /
   `request_guild_reward` (196)** — the discounted PvP "real battle"
   registration, the car-chase minigame result, and guild reward claims all
   have client classes but no server handler yet.
4. **Attribute inheritance** (`attribute_inhert` 351, `weapon_inhert` 305,
   `equip_inlay` 304, `gem_use` 549/cluster). `EquipInhertRootLogic` copies
   a selected `random_attri` row between items; inlay/gem needs the gem +
   socket model neither server nor captures define — genuinely new ground.
5. **Team matchmaking** (214/216/681) — the M14 lifecycle is verified but
   random/pvp matching is still stubbed in `server/handlers_team.py`.
6. **`ask_confirm` (601)** — the one `SetResponse` tag without a server
   handler; we never emit the prompt today.
7. **Self-host the streamed map-scene assets** (`Bundle/Scene/*.bundle`) so
   the real 3D scene loads on device (see `AGENTS.md` "Asset download").
8. **Two-client Mono sim variant** to push a real multiplayer handshake
   (e.g. PvP damage) through two genuine clients.

General continuation workflow (see `AGENTS.md` for the accumulated RE notes):

- Trace each feature from the client UI → request → server handler →
  response/push → state change; never assume a button works.
- Run `tools/check_protocol_specs.py` after spec edits (must be 0 issues) and
  `tools/audit_protocol_coverage.py` to refresh `docs/PROTOCOL_COVERAGE.md`.
- Verify against the real client: write a `tools/sim_client/scenarios/*.json`
  scenario first; use Frida on the phone only for in-world behavior.
- Keep README / `AGENTS.md` / milestone docs in sync with code, commit in
  small meaningful steps.

---

## Troubleshooting

- **Sim scenario times out at `verfiy`** — confirm the server actually
  started (`wait_server` in `run_sim_client.py`); a freshly-minted
  `mono-complete` install rebuilds the harness deterministically with
  `build.sh`.
- **Client stuck on "Connecting to update server…"** — the gate domain is
  NXDOMAIN; on a phone, bind-mount a hosts file mapping
  `gangsterlogin.galaxyaura.com` / `gangsterlogin2.galaxyaura.com` to the
  server IP (Mono's resolver bypasses libc hooks).
- **Loading bar stuck / "98%" / reconnect loop** — a required server push
  never arrived. Check `logcat -d | grep "Unity   :"` for sproto decode
  exceptions; see `AGENTS.md` for the world-entry push burst and the
  `main_player_create` double-wrap bug class.
- **Frames silently ignored** — wire-type mismatch in a spec; run
  `tools/check_protocol_specs.py`.
- **Public access** — free tunnels expire (~60 min); re-run
  `tools/publish_server.sh` and update the Frida `TARGET_IP`/`TARGET_PORT`.

## Known limitations

- **Streamed map scenes are not self-hosted** — the stripped APK ships no
  `Bundle/Scene/*.bundle` and the CDN is dead, so the 3D map scene cannot
  render; world entry is verified through the loading pipeline.
- **Account recovery** (`retrieve_account`) is not supported.
- **One data version (235)** per server.
- `equip_inlay`/`weapon_inhert`/gem flows are **not** implemented (see
  `docs/FEATURE_COVERAGE.md` "explicitly unsupported registry"); mount
  colors are single-car only.
- Some minor UI panels depend on pushes not yet reproduced — see
  `docs/FEATURE_COVERAGE.md` and `AGENTS.md`.

---

## Legal compliance

Reverse-engineering / interoperability research for an abandoned game. Only
authorized client binaries and open sources are used; no DRM is bypassed and
no encrypted secrets are extracted. This repository holds **no game client
code or copyrighted assets** — it contains protocol documentation and an
independent server implementation derived from observed behavior. The
original game and its assets belong to their respective rights holders.
