# Auto Theft Gangsters v1.19 — Backend Reconstruction

A research and preservation project that reverse-engineers **Auto Theft
Gangsters v1.19** (`com.doodlemobile.vicecity`, Unity 4.7 / Mono, data
version **235**) and rebuilds a compatible online backend from the original
client. The client is treated as the **source of truth**: every protocol
spec, response shape and game system is verified against the decompiled
classes (`analysis/`), the real `Data.bundle` tables, and finally against
the **original `Assembly-CSharp.dll` running headlessly under Mono**.

---

## Status

- **M13 — consign / auction house — DONE & committed** (`bbee2d9` +
  `6b7563a`). Tags 186–190 → 593–597, verified end-to-end through the real
  client with `tools/sim_client/scenarios/consign.json`.
- **M14 — team / multi-copy system — DONE & verified**. Team handlers, DB
  tables, protocol specs and the live-session registry landed (commit
  `e84e921`), then M14 was verified end-to-end against the **original client**
  (`tools/sim_client/scenarios/team.json`, 34 PASS / 0 FAIL) after fixing a
  `GameServer.__init__` truncation bug that broke every `verfiy` (committed
  with this README update).
- **Friends / social sub-system — DONE & verified against the original
  client.** The Friend UI now works end-to-end: add (124 → `ret_add_friend`
  533 push + `notice_add_friend` 536 push), apply/approve/refuse
  (`approve_resverve_friend` 158 → `syn_friend_info` 538 pushes),
  delete (125 → `ret_del_friend` 535 push + `be_deleted_friend` 537 push),
  search-by-name (160 → `ret_search_online_character_by_name` 571 push),
  random online list (159 → `ret_random_online_character_list` 570 push) and
  friend/enemy list refresh (`request_update_friend_useinfo` 126 →
  `ret_request_update_friend_useinfo` 534 push). The **enemy** half rides the
  SAME protocols with `type=1`: `add_friend type=1` (popup "Add Enemy" /
  rebirth "Add Foe") → `ret_add_friend` with friendType 6, `del_friend
  type=1` → `ret_del_friend`, and `request_update_friend_useinfo type=1` →
  the enemy list.
  **Key wire fix:** none of these friend requests register a client
  `SetResponse` — the client routes all feedback through `ret_*`/`notice_*`
  PUSHES (NetReceiver `AddHandler`, pushes decode with the `request` class),
  so the server must `push` these tags, never `s.respond`. Two other client-
  source-driven fixes: `request_update_friend_useinfo` field 0 is the
  requester's own id (never a friend filter), and ENEMY entries carry
  friendType 6 with the client's **friendId↔timeInfo swap** in
  `FriendInfo.AddFriend/FilterEnemy` (`timeInfo` = the other player's id on
  the wire); `del_friend` confirmation must carry the REMOVED friend's id so
  the client drops the right entry. The friend_info wire blob (fields 0-11
  including `guildId` int / `guildName` string) and the enemy swap shape are
  both validated by the genuine client (`friends.json` 30 PASS / 0 FAIL; a
  seeded non-empty enemy list returns `friend_list=<dict 1>` cleanly). Full
  pytest suite: **178 passed** (incl. `test_friends.py` apply/approve/refuse,
  self/missing rejection, search, random list, useinfo, enemy add/list/delete
  and deleted-friend id push).

Implemented game systems (all handler-tested, ~170 pytest cases):

login/visitor/verfiy + multi-account isolation, character creation & pick,
world AOI + movement + heartbeats, chat (private/guild/global/offline mail),
missions + daily missions, shops + car shop, full inventory (weapons, armor,
badges, fashion, storage, packages), equipment appraise / refine / inherit /
badge merge (real `EquipData`/`QualityData` math), skills (bar slots,
positions, weapon signature skills), NPC combat with loot/exp/level-ups,
respawn, guilds (create/join/donate/ranks/skills/invite), friends, mail,
sign-in rewards, cars/mounts, copy scenes (wave dungeons + countdown),
rank PvP ladder, endless tower, slot machine, map/line switching + teleports,
tutorial/progress tags, open-world wild boss raid, survive mode, weekly
guild battle (real schedule), daily retrieve 找回, the five guild activity
panes (city map, domination, boss, damage rank, rewards), the download
reward, and (WIP) teams with multi-copy entry.

---

## What is verified vs. what is assumed

- **Verified against the original client under Mono** (headless real client,
  see below): login/create/pick wire, world-entry push burst, move/chat/
  unlock, the consign auction-house cycle, the retrieve flow, sign-in,
  welfare, dance, guild panes, and the team lifecycle (create / reconfigure /
  list / leave decode cleanly through the client's own sproto).
- **Verified against the real phone client via Frida**: full login → world
  entry → `map_ready` → in-game (equip, chat, heartbeats) with no decode
  errors. See `AGENTS.md` for the device flow.
- **Pinned against real data tables**: equipment math
  (`tests/test_equipment_math.py`), item prices, refine/quality/badge tables.
- Everything else is explicitly documented as provisional in the docs below.

---

## Prerequisites

- **Python 3.10+** — the server itself uses only the standard library.
- For tests: `pip install pytest pytest-asyncio`.
- For the **real-client headless harness** (recommended): `mono-complete`
  (provides `mcs`, `monodis`, `mono`). On Debian/Ubuntu:
  `sudo apt-get install -y mono-complete mono-utils`.
- For on-device runs (optional): a v1.19 APK, a rooted Android device and
  `frida`/`frida-server` (`tools/frida/`).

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

All configuration is via environment variables (`ATG_PORT`, `ATG_BIND_HOST`,
`ATG_ADVERTISE_IP`, `ATG_DB_PATH`, `ATG_DATA_VERSION`, …) — there is no
config file. See `server/config.py`.

## Point the real client at the server

1. **Headless (no device)** — see the real-client harness below.
2. **Frida hook on a rooted phone** — `tools/frida/atg_redirect.js` rewrites
   `connect()` for :9777/:9555 and a bind-mounted hosts file fixes Mono's
   DNS. Full procedure in `AGENTS.md` ("On-device redirect").
3. **Repacked APK / local VPN / adb reverse** — only the login host needs
   redirecting; the gate returns the game-server address in `verfiy`, so the
   client hops automatically.

---

## The real-client headless tool (Mono sim harness)

The most important verification tool for continuation work is
**`tools/sim_client/`**. It runs the **original, unmodified
`Assembly-CSharp.dll`** under Mono on x86_64 and drives it against a live
server, so every request and every response/push is generated and decoded by
the client's *own* networking and sproto code (`SocketAPI`, `NetLogic`,
`NetSender`/`NetReceiver`, `Protocol`, all `SprotoType.*`). Nothing on the
client side is reimplemented — a passing run proves the server speaks bytes
the real client can handle, and vice versa.

What is substituted (pure I/O plumbing only): a minimal `UnityEngine.dll`
shim and a `System.Net.Sockets` facade masquerading as the Unity
`System, 2.0.5.0` assembly so the original `SocketAPI` can dial out.

Build & run:

```bash
bash tools/sim_client/build.sh                 # needs mono-complete
python3 tools/sim_client/run_sim_client.py --scenario-file \
    tools/sim_client/scenarios/team.json       # e.g. the team lifecycle
```

Built-in scenarios: `login`, `spawn`, `play`, `capture` (dumps the raw TX
frames). **Generic scenario runner**: any server feature can be exercised by
data-driven JSON (`scenarios/*.json`) with no C# changes:

```json
{"rpc": "req_invite_team", "mode": "fb",
 "request": {"characterid": -1, "goalId": "1", "minLevel": 1, "maxLevel": 99,
             "isVerfiy": 1, "recruit": 1}},
{"wait_pushes": 3.0,
 "see": [{"tag": "update_team",
          "save": [{"path": "team.id", "var": "teamId"}],
          "expect": {"team.isVerfiy": 1}}]}
```

Step types: `rpc` (with `request`, optional `mode: "fb"` fire-and-forget,
`expect`/`save` on the decoded response), `wait_pushes` (assert/`save` on
pushes decoded by the original client), `pump`. The same JSON runs inside a
Unity Editor via `unity/` if one is ever available. **Every push tag that
has a client Request type is auto-decoded by the original client** and
logged, so server pushes whose shape is wrong surface as real decode
exceptions, not silent drops. A dump of every decoded push is printed at the
end of a scenario run (added in M14).

Tests wrapping the harness: `python3 -m pytest tests/test_sim_client.py -v`
(skipped if mono is absent).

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

---

## Protocol documentation & conventions

- `docs/protocol.md` — protocol overview; the M8 audit docs in `docs/`
  (`FEATURE_COVERAGE.md`, `CLIENT_SERVER_MAPPING.md`, `ASSET_INTEGRATION.md`,
  `DATABASE_SCHEMA.md`, `IMPLEMENTATION_STATUS.md`, `ASSEMBLY_AUDIT.md`).
- `server/protocol.py` — authoritative request/response specs.
- `analysis/SprotoType/*.cs` — the decompiled client classes, i.e. truth.
- `research/notes/protocol_tags.json` — tag → name map (409+ tags).

Conventions (enforced by `tools/check_protocol_specs.py`, run it after spec
edits: `python3 tools/check_protocol_specs.py` — 0 issues = clean):

- `REQUEST_SPECS` must match the client's `request` class; server replies the
  client's `response` class; **client pushes are decoded via the `request`
  class** (`Sync`/`Ret`/`Notice` handlers receive `X.request`).
- A wire-type mismatch at a shared tag (string vs int) desyncs sproto and
  silently drops a frame — the primary bug class.
- Server-initiated acks invert roles: the server pushes the `request` class
  and the client replies with its `response` class (`SYNC_SKILL_INFO` 540,
  `ASK_CONFIRM_MULTI_COPY_SCENE` 602, …).

## Testing

```bash
python3 -m pytest tests/ -q     # full suite (176 tests, ~2 min)
```

Every handler ships integration tests that drive a real server over a socket
(distinct accounts where multiple players are needed; no mocks). Multi-player
suites: `test_friends.py` (apply/approve/refuse/search/random/useinfo),
`test_team.py` (M14), `test_economy.py`, `test_game_systems.py`,
`test_guild_battle.py`, `test_world_entry.py`, `test_pvp_dungeons.py`,
`test_wild_survive.py`.

Real-client scenarios (run against the original `Assembly-CSharp.dll` under
Mono, see below): `team.json`, `consign.json`, `guild.json`, `signin.json`,
`dance.json`, `friends.json` (search / random list / friend + enemy *useinfo*
through the client's own sproto decode).

---

## Next steps for the next session

Handoff state (2026-12-11, after the friends/social sub-system):

1. **M14 and the friends/social sub-system are committed/verified on
   `main`.** Full suite **176 passed**. Real-client scenarios: team (34/0),
   consign (36/0), guild (49/0), signin (36/0), dance (39/0) and friends
   (30/0). A seeded non-empty friend_info blob also decodes cleanly in the
   genuine client, so the friend/world-entry wire shapes are solid.
2. **Friend/social wire convention (verified against the client):** these
   friend requests have NO client `SetResponse` — the client consumes the
   server reply via `ret_*`/`notice_*` PUSHES registered in NetReceiver
   (decoded with the `request` class). Server replies for
   add/del/search/random/useinfo must therefore be `s.push(...)`, and
   `approve_resverve_friend` has no reply of its own (the confirmations are
   the `syn_friend_info`/`be_deleted_friend` pushes). `ask_character_info`
   (142) is the exception: it registers a `SetResponse`, so it stays an
   inline `s.respond`.
3. **Candidate next milestones** (each: client-path trace → implement →
   spec-audit → e2e test → real-client scenario):
   - A two-client variant of the sim harness for real multiplayer pushes —
     the friend apply/approve *push handshake* (notice_add_friend → approve →
     syn_friend_info) is pytest-covered but not yet pushed through two Mono
     clients;
   - Team matchmaking / random selection (tags 214/216/681) already stubbed
     in `server/handlers_team.py` but not yet fully verified;
   - `ask_confirm(601)` / remaining unhandled server push tags;
   - Self-host the streamed map-scene assets (`Bundle/Scene/*.bundle`) so the
     real 3D scene loads (see `AGENTS.md` "Asset download");
   - Any system with a UI the client exposes but the server still lacks.

General continuation workflow (see `AGENTS.md` for the accumulated RE notes):

- Trace each feature from the client UI → request → server handler →
  response/push → state change; never assume a button works.
- Run `tools/check_protocol_specs.py` after spec edits and
  `tools/audit_protocol_coverage.py` to refresh `docs/PROTOCOL_COVERAGE.md`.
- Verify against the real client: write a `tools/sim_client/scenarios/*.json`
  scenario first; use Frida on the phone only for in-world behavior.
- Keep the README/`AGENTS.md`/milestone docs updated alongside code, and
  commit in small, meaningful steps.

---

## Troubleshooting

- **Sim scenario times out at `verfiy`** — see
  [Next steps](#next-steps-for-the-next-session), item 2. Check the server
  actually started (`wait_server` in `run_sim_client.py`); a freshly-minted
  `mono-complete` install rebuilds the harness deterministically with
  `build.sh`.
- **Client stuck on "Connecting to update server…"** — the gate domain is
  NXDOMAIN; on a phone, bind-mount a hosts file mapping
  `gangsterlogin.galaxyaura.com` / `gangsterlogin2.galaxyaura.com` to the
  server IP (Mono's resolver bypasses libc hooks).
- **Loading bar stuck / "98%" / reconnect loop** — a required server push
  never arrived. Check `logcat -d | grep "Unity   :"` for sproto decode
  exceptions; see `AGENTS.md` for the world-entry push burst and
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
- Some minor UI panels depend on pushes not yet reproduced; documented in
  `docs/IMPLEMENTATION_STATUS.md` and `AGENTS.md`.

---

## Legal compliance

Reverse-engineering / interoperability research for an abandoned game. Only
authorized client binaries and open sources are used; no DRM is bypassed and
no encrypted secrets are extracted. This repository holds **no game client
code or copyrighted assets** — it contains protocol documentation and an
independent server implementation derived from observed behavior. The
original game and its assets belong to their respective rights holders
(Doodle Mobile).