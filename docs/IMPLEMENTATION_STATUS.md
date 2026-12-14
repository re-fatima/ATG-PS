# Implementation Status

## Milestone tracker

| Milestone | Status | Notes |
|-----------|--------|-------|
| 1 — Inventory & environment | ✔ done | Client APK + decompiled `analysis/`, extraction tools, pytest baseline |
| 2 — Protocol tag extraction | ✔ done | 409 tags documented from `analysis/SprotoType/*.cs` → `server/protocol.py` |
| 3 — Asset & metadata catalog | ✔ done | `server/data/game_tables.json` + `equip_tables.json`, extraction script |
| 4 — Protocol→handler mapping | ✔ done | `docs/CLIENT_SERVER_MAPPING.md`, `docs/PROTOCOL_COVERAGE.md` |
| 5 — Incremental server implementation | ✔ done | 140 handlers, each with tests |
| 6 — Integration testing & bug fixes | ✔ done | Full sessions verified live; regression suite green |
| 7 — Repository completion & docs | ✔ done | README rewrite, cleanup, changelog (`CHANGELOG.md`) |
| 8 — Reconstruction, systems audit & asset integration | ✔ done | This milestone: real ItemData/BadgeData/RefineData integration, equip_appraise/refine/inhert, badge_merge, facebook/skill acks, audit docs |
| 9 — Guild activity panes | ✔ done | Guild city map (`319→689`), city domination (`310→684`), guild activity panel (`195→599`), city damage ranking (`318→688`), city reward claim (`320→690`); verified against the original client via the Mono sim |
| 10 — Guild active interactions | ✔ done | Guild notice/edit/apply handling against the original client |
| 11 — Guild economy | ✔ done | Guild shop (`171`/`172` + generic type-3), donate, contribution currency, guild logs |
| 12 — Guild star chart + skills | ✔ done | `guild_skill(212)→609`, `guild_skill_level(151)→564`, `req_guild_star(293)→671`, `update_guild_star(294)→672`, `guild_invite(247)→639` |
| 13 — Consign / auction house | ✔ done | `consign_sale_item(186)`/`cancel(187)`/`ask_my_items(188)`/`ask_items_info(189)`/`buy_item(190)` → ret pushes 593–597; commission, paging, filters, expiry, offline proceeds |
| 14 — Team / multi-co-op | ✔ done | Team lifecycle (create/invite/join/apply/search/kick/leave, goal reconfig) + matchmaking-state pushes + auto-match forming: a leader's pool team drains queued solo players, two queued solo players get paired into a verified team (leader = earlier queuer); see `handlers_team.py`. |
| — — Friends | ✔ done | Friends + enemy list (apply/approve/refuse/del/search/random/useinfo); `test_friends.py` |
| 15 — Mount customization | ✔ done | `MountData`/`ColorData` extraction; car list (235→630 push), equip (236→631), color buy/select (241→632), `change_mount_state` (267); colors persist in `characters.car_colors`; car UI wait boxes close on the ret pushes |
| — — Enemy-revenge warp | ✔ done | `gather_other_player(321)` consumes `EnemyWarpToolItem` (5025), resolves the target's map/pos (online world, else DB), teleports the caller via a fresh `enter_map`+`main_player_create` push; `test_gather_other_player.py` |
| 16 — Mission dialogs / surveys | ✔ done | `update_misison_parm(178)`/`update_misison_complete(182)`: dialog OK advances one sub-step until the `MissionData` count is met (state flips to complete), complete pays the reward + auto-accepts the chain mission; string mission ids; `test_mission_dialog.py` |
| — — Team protocol audit | ✔ done | `gather_team(177)` registered but **never sent** by the client (metadata only, no call site) — closed as dead protocol with an empty request spec so a stray frame decodes and is logged |

## Latest (battle-info damage board, 2026-12-10)

- **`request_battle_info(231)` / `start_battle(220)` / `ret_battle_info(627)`
  implemented** for the polled fight scenes. BarFight/GuildBoss/WildBoss
  `SceneManager`s send 231 (empty) every ~2 s while the fight UI is up and
  render 627 `{battle_info{battle_info{damage_list, my_rank, my_damage,
  all_damage, lastKill, end_time}}, type}` in `MultiRankSmallRootLogic`.
  The server keeps a per-activity in-memory damage board
  (`server/battle_board.py`, `GameServer.battle`): bar-fight kills confirmed
  via `single_copy_scene_npc_die` credit the killer with the killed NPC's
  real HP, and wild/guild-boss `enter_*` seed participants. `start_battle`
  is a one-way marker with no client response class (echoing desyncs).
  Both new requests were previously UNREGISTERED — a real client polling 231
  in those scenes would have crashed the session loop. Wire shapes from
  `analysis/SprotoType/{ret_battle_info,battle_info,damage_list}.cs`.

## Earlier (tower wipe-out + copy-scene reward frames, 2026-12-10)

- **Tower (终极挑战) implemented end-to-end** on the real `TowerData` table
  (`server/economy.py` `_load_tower`): 80 floors, every-5th special floor,
  per-floor `ShowRewardID`/`DropID`/`ExistTime`. The wire flows documented from
  the decompiled client (`TowerUIRootLogic` MAX_FLOOR_NUM, `TowerWipeOutRootLogic`
  wipe_out_state 1=countdown / 2=rewards, `NewActivityInfoRootLogic.UpdateTowerUI`)
  are all handled in `handlers_pvp.py`:
  `request_tower_copy_info(202)`/`enter_tower_copy_info(204)` → push
  `ret_request_tower_copy_info(606)`; `continue_tower_copy(205)` deploys the next
  floor NPC; `tower_wipe_out(208)` free (state 2) or diamond-paid with a countdown
  (state 1, charge = Σ ExistTime/60 matching the client's curNeedDiamond label);
  `grant_tower_reward(203)` type 0 pays the aggregate block
  `[paid_floor..floor)` of real ShowRewardData, type 1 pays the special floor's
  reward; `tower_reset(230)` spends diamonds once/day and rewinds.
- **`copy_scene_result(552)` now pushed** — the frame the client's
  `copy_scene_result_handler` keys its reward page on was never sent, so a real
  daily-copy clear left the wait box open. A manual clear
  (`single_copy_scene_npc_die` final wave) now pushes 552
  {subType, id, win, gradeFlag, grade, items} → StarRewardPage; `copy_swipe_out`
  pushes 552 with the swipe flag + reward items → the equip-dungeon MissionPassShow.
  The 552 RESPONSE_SPEC was also corrected to the client's REQUEST class
  {id string, win bool, items List<item>} (was int/int/int — a wire-type mismatch
  that would have desynced sproto on a real client).
- **`open_multi_tower_reward(283)` is a real handler now** (was an empty ack).
  It claims one multi-tower floor's reward box from the client's own
  `MultiTowerData` table (index 0/1/2 = DropIDBox1/2/3, index 3 = SpecialDropId),
  grants the box's ShowRewardData exactly once (per-floor+box claim state), and
  pushes the box reward via `SHOW_REWARD_ITEMS_TIPS(638)` — no session reply
  (283 has no client response class, mirroring the slot-machine rule).
  `test_multi_tower_reward_claims`.

## What Milestone 8 added

- **Protocol coverage complete for RPCs**: every client RPC tag now has a
  server handler (144 total; the sole remaining flagged tag `ask_confirm(601)`
  is a server→client prompt we never emit).
  - `equip_appraise(303)`, `equip_refine(183)`, `equip_inhert(184)`,
    `equip_enhance(167)`, `badge_merge(199)` implemented with tests.
  - `equip_enhance` costs EXP material 3001 + gold from the real
    `EquipmentUpgradeData` table; `equip_inhert` now follows the v235 EXP
    curve (`GetUpgradeLevelByExp`, source `parm[0]`) instead of a raw level
    transfer.
  - `facebook_link(5)` / `facebook_unlink(6)` ack (documented no-op);
    `sync_skill_info(540)` ack consumed.
- **Real asset integration**: `economy.ITEMS` rebuilt from `ItemData`
  (560 entries; 8 item types map cleanly onto the client's `ITEM_TYPE`
  enum); `#`-separated `Price` lists parsed; `sell_item` uses real vendor
  prices; badge merge uses `BadgeData.UpgradeCount/UpgradeCost`; refine uses
  `RefineData`; `Localization` extracted for notice text.
- **Audit documentation**: `ASSEMBLY_AUDIT.md`, `CLIENT_SERVER_MAPPING.md`,
  `FEATURE_COVERAGE.md`, `ASSET_INTEGRATION.md`, `DATABASE_SCHEMA.md`, this
  file.

## What Milestone 9 added

- **Guild activity panes wired** (previously all `h_info_burst` stubs that
  left the client's wait boxes open):
  - `request_guild_map_info(319) → ret(689)`: one `guild_map_info`
    {id/guildId/guildName/guildIcon/requireState/state} per
    `GuildCaptureData` node (real v1.19 rows 101-105). Node ownership is
    persisted in the new `guild_capture` table; a fresh DB reports every
    node unowned.
  - `request_domin_info(310) → ret(684)`: one `domin_info` per `DominData`
    building (rows 1-6), all `state 0` on a fresh DB; ownership persists in
    the new `dominium` table.
  - `request_guild_boss(195) → ret(599)`: the `guild_boss` map (all 7
    `GuildBossData` rows, `state 1` while the row's daily window is open),
    the player's guild `level` and the guild city map. `guild_battle_info`
    is omitted until a guild enters the weekly war, so the client only adds
    that line when it is meaningful.
  - `request_guild_map_domine_top(318) → ret(688)`: the CityDamageRoot
    ranking (tabs empty until a capture fight produces damage entries).
  - `request_guild_map_reward(320) → ret(690)`: grants the node's
    `ShowRewardID` (ShowRewardData) to a guild member whose guild captured
    the node and flips `requireState 1 → 2`.
  - New DB tables `guild_capture` + `dominium` (global state), new
    `game_data` table accessors, protocol specs + tag names for 318/320/
    688/690, tests in `tests/test_guild_city.py`, and the
    `tools/sim_client/scenarios/guild.json` Mono scenario that drives the
    ORIGINAL `Assembly-CSharp.dll` through all five panes (39 PASS, 0 FAIL).

## What Milestone 10 added

- **Guild active interactions implemented** (follow-up to the activity
  panes of Milestone 9; driven through the ORIGINAL client by the sim):
  - `open_guild_boss(233) → ret_open_guild_boss(628)`: resolves the
    requested `GuildBossData` row and pushes `{ok, guild_boss}` (the same
    `guild_boss` element the activity panel uses); `ok=false` for an
    unknown id.
  - `enter_guild_boss_scene(194)` (`{id}`): spawns the boss row's real
    `BossID` NpcData mob into the world (economy `NPC_KINDS` now carries the
    7 `GuildBossData` boss NPCs, 900101-900107) + the countdown push.
  - `enter_domin_pk_scene(311)` (`{id}`): spawns the corresponding `NpcData`
    guard for the building's `MapID` (reuses the world's `NpcData` lookup,
    so any building row gets its real guard) + the countdown push.
  - `require_domin_rewards(312)` (`{id, index, cost}`): the server owns all
    math. `dominium.res_timeN` drives per-second accrual (`SpeedN`, capped at
    `TotalN`); collecting grants `PriceTypeN` currency for the accrued amount
    (or a `cost` buy-out of the full remaining cap at
    `ceil(remaining*PriceN/10000)`), then resets the timer. Non-owners get
    nothing. The updated `ret_domin_info(684)` is broadcast to the map.
  - `update_guild_dance_time(315)` acked (the client's dance timer is
    client-local; the request validates/rejects negative values).
  - **`enter_guild_city_scene(322)` now runs the city-capture fight**
    (was an acked no-op): unowned nodes list as capturable (`guild_map_info`
    state 1 — `GuildCityItemLogic.UpdateInfo` keys the ENTER button on it),
    and entering spawns the node's real defending `GuildCaptureData.NpcID`
    NpcData guard (level/HP from `npc_kind_for_row`) + countdown on the
    current map. Killing the guard grants the node to the killer's guild
    (`guild_capture` row, require_state 1) and broadcasts the refreshed
    `ret_request_guild_map_info(689)`; members then claim `ShowRewardID` via
    `request_guild_map_reward(320)→690`. The original event window
    (`Week/StartTime/DurationTime`) and end-of-window top-5 `Rank1..5` drops
    are not replicated (no forced switch to the streamed city scene).
  - New tests `tests/test_guild_city.py` (node semantics),
    `tests/test_guild_city_capture*` in `tests/test_guild_battle.py`
    (capture → claim, guildless guard respawn) and the
    `tools/sim_client/scenarios/guild.json` / `guild_city_capture.json`
    Mono scenarios against the original `Assembly-CSharp.dll`.

## What Milestone 13 added

- **Consign / auction house fully wired and original-client verified**
  (`consign_sale_item(186)`/`cancel(187)`/`ask_my_items(188)`/
  `ask_items_info(189)`/`buy_item(190)` → ret pushes 593–597):
  - `consign_item` = `{id, characterId, itemId STRING, quality, stack,
    price, time, startTime}`, pushed as a `map<long, consign_item>`.
  - Selling deducts the stack + charges the flat CASH commission
    (`commisions` = [1000, 1500, 2000] by 12h/24h/48h slot); the ret
    `gameitem` rides the remaining element so the client's
    `GetItemByIndexId(...).UpdateItem` keeps the bag in sync.
  - Buying costs DIAMOND * count, delivers `SYNC_BACKPACK_ITEM`, credits
    the seller (a live seller is refreshed with a fresh
    `ret_consign_ask_my_items`); missing/expired → success==2, poor →
    success==1.
  - Filters (type/subType/quality/levelRange/profession) + paging of 10
    (the client's `PageCount`); expired listings auto-cancel at
    `ask_my_items`; `consign` table persists listings.
  - Verified end-to-end against the ORIGINAL Assembly-CSharp.dll: the Mono
    sim decodes populated `consign_items.<id>.*` and buys with success==0
    (`tests/test_sim_client.py`, scenario `consign.json`).
  - Caveat: the shipped `Data.bundle` has `ItemData.ConsignPrice` empty, so
    the vanilla sell-tab price buttons divide by zero on click; buy/ask/
    cancel need no client data.

## What the PvP / rank continuation session added

- **In-world PvP**: `local_character_attack(128)` — client reports hits on
  other players (`{characterId i, damage i, effinfoId s}`); server gates by
  `CampTool.ISPlayerCanAttack` (pk_mode 1 attacks anyone, 2 attacks any
  non-guild-mate), applies damage, pushes authoritative `aoi_update_attribute`
  HP/pkMode, broadcasts the damage board and `notice_relife_player` on death.
- **PK mode**: `request_change_pk_mode(226)` persists `characters.pk_mode`
  (0 peace / 1 all / 2 guild / 3 team, ALTER migration) and repaints the
  `attribute_other.pkMode` flag.
- **Leaderboard**: `request_top_rank_list(191)` → `ret_top_rank_list(598)`
  with `sort_item` = {id, score, name, profession, sortType(string)};
  FIGHT / LEVEL / GUILD boards computed from real DB state.
- **Quick-use potion**: `change_potion(185)` persists the selection into
  `characters.potion_index` and rides the spawn blob as
  `character.potionIndex` (tag 12). `h_enter_map` now re-reads the character
  row from DB at spawn so pk_mode/potion_index/pos are never stale.

## Rank-PvP ladder wire rework (M17)

The rank-PvP ladder now matches the decompiled v235 client exactly:

- **`request_random_rank_pvp_opponent(133)`** no longer replies on the
  session: it PUSHES `ret_request_random_rank_pvp_opponent(542)` =
  `{opponentNum(0), characters(1)=List<character_look>,
  rankPos(2)=List<int>}` — the "Change Person" picker cards
  (`RankPVPUIRootLogic.ResetOtherPlayer`). Opponents are the real ladder
  peers closest to the player's score (padded to 3 with synthetic fillers);
  each card is a `character_look` built by the new
  `world.encode_character_look` (general/attribute/attribute_other/visual +
  zero-length equip/fashion/badge/enhance/skills maps).
- **`select_pk_character(135)` is now SERVED** (`{characterId}`). The Fight
  button (wait box 135) picks a card; the server opens the battle vs that
  opponent and pushes the EMPTY `rank_pvp_start(547)` which is what the
  client's `rank_pvp_start_handler` switches on (ignores the body).
- **`syn_rank_pvp_data(541)`** is pushed from `request_rank_pvp_data(210)`
  with the real 8-field schema: `{combValue(0), times(1), rankPos(2),
  bestRankPos(3), rewards(4), preRankPos(5), winCount(6), winRewards(7)}`.
  `times` = `<max_times> - battles today` (PlayerRankPVPData.MaxRankTimes=10,
  reset by `pvp_day`/`pvp_day_battles` progress keys).
- **`tiantti_result(551)`** now rides `{win(0) b, items(1) oa,
  rankPos1(2), rankPos2(3), bestRankPos(4)}`; the client reads the reward
  list from `items` and refreshes rank/best-rank labels from rankPos1/2/4.
  Ladder ranks come from the new `db.pvp_rank` and `pvp_best_rank`/`pvp_prev_rank`
  are persisted per battle; `tianti_req_win_count_rewards(157)` got its own
  free-form ack spec (no response class in the client).
- **Tests**: `test_rank_pvp_ladder_flow` rewritten to drive the real path:
  133 → ret 542 cards → 135 → rank_pvp_start push → attack loop →
  tiantti_result/rank_pvp_reward pushes → 210 → syn_rank_pvp_data push.

## Current coverage numbers

Generated by `tools/audit_protocol_coverage.py`:

- Client tags: **409** (SprotoType classes present)
- Server handlers: **230**
- Request specs: **198** / Response specs: **175**
- Client RPC tags (`SetResponse`): **19**, `ask_confirm` (a server→client
  prompt we never emit) is the only one without a server handler
- Client→server requests (<500) without a handler: **0** — every tag in the
  v235 protocol table is either fully implemented or (for the five
  registered-but-never-sent endpoints: `real_pvp_register` 138,
  `request_guild_reward` 196, `enter_single_exp_scene` 276,
  `equip_inlay` 304, `use_dance_sound_box` 314)
  bound to a safe empty ack so a stray send can never drop the session

## Test suite

```
python3 -m pytest tests/ -q        # 368 passed, 0 skipped (~9.4 min)
                                   # = 299 python/e2e (account/world/economy/
                                   #   welfare galleys, equipment math, refine,
                                   #   badge merge, inhert, guild city/star,
                                   #   pvp dungeons, wild survive, consign,
                                   #   item integrity, max-account e2e)
                                   # + 69 test_sim_client scenarios run
                                   #   through the ORIGINAL Assembly-CSharp.dll
                                   #   under Mono against the live server
                                   #   (incl. diamond_shop_flow.json: the
                                   #   type-4 "Buy Diamond" tab returns an
                                   #   empty shop_list — the stripped APK has
                                   #   no PurchaseData table, so any product
                                   #   row would crash BuyDiamondItem.Reset)
                                   # Requires mono; sim harness pins
                                   # ATG_START_LEVEL=80 (scenario fidelity).
```

## Client-side verification tool (`tools/sim_client`, ported from ATG-TT)

The original `Assembly-CSharp.dll` runs under Mono against the live server —
the real client's encode/decode/networking path is the harness, so a green
run proves the server's bytes are what the shipped client can decode.

- `tools/sim_client/run_sim_client.py --scenario spawn` — boot server + run
  the original client through login/create/pick/world-entry.
- `--scenario-file tools/sim_client/scenarios/retrieve.json` — the daily
  retrieve (找回) feature, exercised by the original client, asserts the
  658 info push (states) + 638 reward toast decode through the original code.
- `tools/sim_client/scenarios/play.json` — generic gameplay requests.
- Requires `mono` + the original Managed assemblies (extracted from the APK,
  point `MAN` at them). See `tools/sim_client/README.md`.

## Remaining gaps (honest, documented)

1. **Consignment sell UI price input** — the server side is fully wired
   (M13, 186–190 → 593–597, `tests/test_consign.py`), but the shipped
   `Data.bundle` has `ItemData.ConsignPrice` empty for all 683 items, so the
   vanilla client's sell-tab price buttons (`ConsignSellLogic.ClickAddPrice`
   divides by `ConsignPrice`) cannot produce a non-zero price and would even
   `DivideByZero` on a click. Real 235-resource data may hydrate that column
   (`ConsignSellLogic` derives `singelPrice = ConsignPrice * pricePerfent`);
   the buy/ask/cancel flows need no client data and work regardless.
2. **Inlay (`equip_inlay`) / `use_dance_sound_box` / `request_guild_reward` /
   `enter_single_exp_scene`** — registered in the v235 protocol table but the
   decompiled client has no call site; the server ack is empty (see the
   coverage section). `real_pvp_register(138)` was in this list but is now a
   real FIFO queue+pair implementation (see the team/PVP matching sweep).
   `weapon_inhert(305)` has a real server model (`tests/test_inhert_attrs.py`);
   `open_multi_tower_reward(283)` now claims the real `MultiTowerData`
   per-floor drop boxes (`test_multi_tower_reward_claims`).
2b. **Investigated and closed (not gaps)** — `ask_confirm(601)`'s client
   handler body is EMPTY and the server never needs to emit it; the
   `play_social_dance`(275)→`aoi_social_dance`(657) relay was verified: both
   request classes are flat `{id(long), danceId(string)}`, so the server's
   flat-tag relay is the correct wire (no object-wrap class).
3. **Damage-board popup verified end-to-end** — the 511 object-array wire is
   now exercised by the ORIGINAL client (`tools/sim_client/scenarios/
   damage_board.json` + `test_damage_board_scenario`): NPC server ids are
   9001+, and the client attacks by that id (field 0), so `damge` must carry
   the npc_create server id, not the NpcData row id.
4. **Facebook** — ack-only social integration.
5. **~29 slow-to-wire tables** (SignIn, Ladder, MonthlyCard, …) are parsed
   but not yet driving active server flows (`LevelReward`/`LevelPackage`/
   `RetriveData`/`AdaptData` now power the welfare flows in
   `h_request_level_reward`/`h_receive_level_reward`/`h_request_level_pack`/
   `h_request_retrieve_info`/`h_request_retrieve`).
6. **Live device flow** requires a public tunnel + Frida redirect + device
   hosts-file bind (see `AGENTS.md` · "On-device redirect"); not re-verified
   in this milestone.