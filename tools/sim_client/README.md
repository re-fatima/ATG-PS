# Original ATG client simulated harness (Mono, no device)

Runs the **original** `Assembly-CSharp.dll` (Auto Theft Gangsters v1.19, Unity 4.7)
under Mono on x86_64 and drives it against the reconstructed backend. The client
is treated as the **behavioral reference**: every request is generated and every
response/push is decoded by the client's own networking + sproto code, so a
passing run proves the server speaks bytes the real client can handle (and vice
versa). Nothing is reimplemented on the client side.

## What runs original vs what is substituted

Runs the ORIGINAL, unmodified code from the APK (`.../bin/Data/Managed/`):

- `SocketAPI`, `SocketInstance`, `SocketReciveStream`, `SocketSendStream`
- `NetLogic` (frame packing `SprotoPack`/`Package`, send–receive pump,
  `ProcessNet`/`ProcessPack`/`SendInternal`)
- `NetSender` session dispatch, `NetReceiver` handler registry
- `Protocol.Instance.Protocol` — `GenRequest`/`GenResponse` (the real
  `SprotoTypeDecoder` path) and the full per-tag MetaInfo table (406 tags)
- All `SprotoType.*` request/response/overview classes used by the scenario

Substituted only because there is no Android/Unity runtime here:

- `UnityEngine.dll` — minimal shim (`src/UnityShim.cs` + auto-generated
  `UnityGen.cs` type skeletons from the real UnityEngine typedef table).
  Only `Debug.Log*` and `Time.deltaTime` are actually invoked by the
  networking path; the rest resolve so class-load succeeds.
- `System.dll` — functional `System.Net.Sockets` facade (`AtgSystemFacade.cs`)
  wrapping libc `socket/connect/send/recv/poll(BLOCKING peek)/shutdown/close`
  + `IPAddress/IPEndPoint/EndPoint/Dns/IPHostEntry`. It masquerades as
  the Unity `System, Version=2.0.5.0` assembly (identity patched into the
  metadata) so the original `SocketAPI` can dial out. This is pure I/O
  plumbing — the game protocol logic above it stays original.

The harness's own `SimClient.exe` references only mscorlib + Assembly-CSharp,
so the facade never shadows the modern BCL for the driver.

## Build & run

    bash tools/sim_client/build.sh          # requires mono + mcs (mono-complete)
    python3 tools/sim_client/run_sim_client.py --scenario play

`run_sim_client.py` starts a fresh server (`ATG_FRESH_DB=1`) on an ephemeral
port, runs the Mono client, and asserts the summary line; nonzero exit on any
`[FAIL]` or decoder crash.

Scenarios (`mono SimClient.exe <host> <port> [timeout] [scenario]`):

- `login` — visitor → verfiy → login → character_list → request_random_name →
  character_create (no pick)
- `spawn` (default) — requires a login first; adds character_pick and drains the
  world-entry push burst (540/550/503/504/510/614/592/604/616/611), asserting
  the critical spawn pushes (`enter_map 503`, `main_player_create 504`,
  `sync_skill_info 540`, `aoi_update_attribute 510`) decode cleanly
- `play` — spawn + fire-and-forget gameplay requests through the ORIGINAL
  request classes: `unlock_function_complete`(268), `move`(101), `chat`(120),
  `download_finish`(270, claims the one-shot reward) — then a
  `character_list` probe proving the session survived server-side decoding
- `capture` — after spawn, dumps the raw TX frames the ORIGINAL client emits
  (`[TX] <hex>` lines) so the exact client wire bytes can be pinned as golden
  regression fixtures and cross-checked against the server decoder

## Generic scenario runner — test ANY server feature

`ScenarioRunner.cs` executes a **data-driven scenario file** through the
original client code, so testing a feature the agent implements on the server
requires only a small JSON file — no C#. Steps are run with the client's own
`SprotoType.*` request classes, `NetSender`, `Protocol GenResponse/GenRequest`
decoders and the `NetLogic` pump. A step can:

- send an RPC with `"request"` fields (nested objects like `character`/`pos`,
  `$var` substitution, `$now` timestamps, list fields)
- `"expect"` values on the decoded response (or `"mode":"fb"` for
  fire-and-forget where the server never replies)
- `"save"` response fields to variables for later steps
- `"wait_pushes"` until specific server pushes arrive and assert/`save` fields
  on them (e.g. `enter_map.mapInfoId == 11`)

Examples: `scenarios/login_and_spawn.json` (full login + create + pick +
world-entry burst, asserts enter_map/mapInfoId==11 and line_index==0),
`scenarios/play.json` (adds fire-and-forget unlock_function_complete/move/
chat/download_finish), `scenarios/retrieve.json` (the daily-retrieve 找回
flow: `request_retrieve_info` → the 658 `retrieve_info` map assertion → a
perfect-buy `request_retrieve` → the 658 + `show_reward_items_tips` pushes
decoding through the original client), `scenarios/equip_flow.json` (buy a
body armor, `equip_item` it: the update_item container-1 / indexId=10001 worn
add and the aoi_update_attribute 510 refresh decode through the client's own
SprotoType classes), `scenarios/appraise_flow.json` (equip_appraise 303:
the appraised gameitem.random_attri map decodes) and `scenarios/
skill_up_flow.json` (skill_level_up 130 -> sync_skill_info 540 skill_dict map
+ change_skill_position 192), `scenarios/tower_flow.json`
(request_tower_copy_info 202 -> the 606 tower_info push, then
continue_tower_copy 205 -> the npc_create spawn), `scenarios/badge_flow.json`
(buy badge -> equip_badge 197 -> sync_badgepack 604 -> unequip 198),
`scenarios/shop_real_flow.json` (the real APK Tool/Equip shops listed through
the ORIGINAL client), `scenarios/rank_list.json` (the leaderboard:
PlayerRankInfoRootLogic fire-and-forgets `request_top_rank_list` 191 and the
server's `ret_top_rank_list` 598 push decodes through the client's own
`sort_items`/`sortType` request class) and `scenarios/mount_flow.json` (the
car shop: `buy_car_shop` 323 carries the REAL mount id `PlayerCarRootLogic`
sends — `request.mountId = MountData.ID`, e.g. "1001" — the 691
`ret_buy_car_shop`/630 `ret_mount_info`/632 `ret_mount_use_color` pushes all
decode, the default color is owned free, `change_mount_state` 267 flips the
mount to riding, and `use_mount`/`unuse_mount` (238/239, session-less) get on
and off with ret_mount_info state 2 → 1), `scenarios/pk_flow.json` (PK mode:
the session-less `request_change_pk_mode` 226 toggles 0/1/3 and the server's
aoi_update_attribute 510 repaint decodes with `character.attribute_other.pkMode`),
`scenarios/line_state.json` (map lines: the session-less empty
`request_line_state` 219 is answered with an `update_line_state` 568 push
`{mapInfoId, line_count, line_states}` — the old tag-0 counts blob desynced
mapInfoId and the line switcher never refreshed; `change_scene_line` 155 then
moves the player), `scenarios/first_buy.json` (welfare first-buy: state
0 → IAP `check_purchase` 266 of `new_user_pack_999` → state 1 → the one-shot
`require_first_buy_reward` 264 pays `ret_commercail_reward` 650 type 2
FIRSTBUY parm2=id → state 2), and `scenarios/enemy_revenge.json` (enemy
revenge: `update_player_map_info` 324 decodes {state, mapid, pos} — state 0
for the type-10 town so Trace/Warp stay locked — then `gather_other_player`
321 fires session-less). Run:
`run_sim_client.py --scenario-file <file.json>`. The embedded JSON parser is
dependency-free so the SAME file also runs inside Unity batchmode.

One extra step type: `{"drain": true}` drops every push buffered so far
without asserting on it. The world-entry burst replays ~50 pushes including
repeated update_item(525)/aoi_update_attribute(510), so a scenario that must
assert per-push state on one of those tags places `drain` after the burst to
keep stale pushes from satisfying its `wait_pushes`.

## Tests

    python3 -m pytest tests/test_sim_client.py -v

36 tests wrap the scenarios, the golden-wire capture and the generic runner
(skipped if mono is absent). The broader suite: `python3 -m pytest tests/ -q`.

## Extending protocol coverage

Every push tag with a client Request type is auto-logged through the ORIGINAL
decoder (no per-tag work needed). For request-side coverage of a new feature,
prefer writing a scenario JSON (`scenarios/…`) — it runs through the original
client's request/response classes without rebuilding the harness. If a new
requirement needs bespoke logic, add branches to `PlayRequests()` constructing
the real `SprotoType.<name>.request` and calling `SendFB<Protocol.<name>>(...)`;
the liveness probe + `[FAIL]` lines surface any server decode error.

## Unity Editor batchmode (extension path)

The SAME `ScenarioRunner` is the body of the Unity `-batchmode` entry point
(`unity/AtgUnityDriver.cs`, Editor menu item + `-executeMethod
Atg.UnityDriver.RunScenario`). When a Unity Editor is available it lifts the
WHOLE game — GameManager/ObjManager/scene loading/data tables — onto the same
scenario driver, so anything the server implements can be exercised from the
real client runtime, not just the protocol layer. No editor is installed in
this environment, so the Mono path is the working vehicle today; see
`unity/README.md` for the project layout + invocation.
