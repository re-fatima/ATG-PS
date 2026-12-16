# AGENTS.md

Repo knowledge for the Auto Theft Gangsters (`com.doodlemobile.vicecity` v1.19)
revival backend + on-device runtime redirect.

## Latest changes (2026-12-10, login re-entry fix)

- **`character_pick` reply is `{0:1}`** (captured dev frame), NOT errno=0.
  `NetManager.PickResponse` does not act on errno==1, so the client stays on
  the connection and consumes the world-entry pushes; `errno=0` would make
  `PickResponse` call `LeaveGame()` at once and DROP the pipelined pushes
  (during create/pick the client is still on the Login scene, so the
  `LoadScene(0)` in PickResponse never runs — the menu "ConnectSuccess"
  re-entry then sends `logintype=1` → role-select → the user is trapped in a
  create/pick loop and never world-enters).
- **`login.response.type` drives auto re-entry.** `NetManager.LoginResponse`
  branches: `type>=2` → character list / role-select (client on Login scene);
  `type==1` → SAME role-select on the Login scene but AUTO `character_pick` +
  `StartReconnecting` when the client is NOT on the Login scene —
  `NetManager.ReConnectSuccess` (reconnect/gate→game handoff) sends `login`
  with `logintype=0` and expects this value; `type==0` → connection-lost.
  Auto-pick uses `PlayerData.MainPlayerServerId`, which is only set in-memory
  by create/play and is -1 on a fresh app restart — so type=1 must NEVER be
  returned for a first login. `h_login` answers `type=1` iff `logintype==0`
  AND the account has a `current_character` (auto-pick), else `type=2`. This
  makes the gate handoff re-entry auto-pick instead of bouncing to the
  role-select screen.
- **Fresh-account start level (user bug #3)** is `config.START_LEVEL` default 1,
  threaded through `h_character_create` → `create_character(level=…)`, with
  real `BaseLvData` exp curve (`db.add_exp`) and HP reset on level-up. Original
 -client sims `mission_flow` + `kill_npc_flow` pass at `ATG_START_LEVEL=1`
  (33/33, 26/26), so a level-1 character can fight, kill, gain XP and complete
  the starter chain.

## Latest changes (2026-12-10, vehicle/mount visuals + reward-token routing)

- **Vehicle/mount wiring complete.** `WorldPlayer.mount_id`/`mount_color`
  ride `encode_main_player_create`/`aoi_add`/`aoi_update_attribute` (via
  `_visual_blob`/`_template_my_player`); all four mount handlers
  (`h_mount_equip`, `change_mount_state`, `use_mount`, `unuse_mount`) update
  DB + rebroadcast `aoi_add` so observers see the rider mount up/disappear.
  Default color persisted at purchase (`MountData.DefaultColorId` in
  `h_buy_car`); `h_mount_use_color` persists recolors. `_mounted_state` uses
  `row["using_car"]` (sqlite3.Row has no `.get`). Tests:
  `tests/test_mount_visual.py`.
- **Reward tokens NEVER reach the backpack.** Real reward tables encode
  progress payouts as non-bag ItemData rows (2001=EXP, 2002=honor,
  1001/1002/1003=currencies). `_grant_reward_items` is the canonical router;
  `_grant_copy_reward` (ShowRewardData copy rewards carry 2001 EXP lines),
  `_grant_pack_items`, `_grant_reward_list` all route through it.
  `GD.box_reward` returns exp/honor under their dedicated keys (never in
  `items`), and the `h_use_item` box-grant loop normalizes string/int ids and
  drops ids with no ItemData row. Tests: `tests/test_reward_token_routing.py`.

## Latest changes (2026-12-10, Class-8 time-limit mission payouts)

- **Class-8 (TimeLimit) chain missions 46001-46060 now pay REAL rewards.**
  They carry no reward columns; client ShowRewardManager (REWARD_TYPE.MISSION)
  resolves `MissionData.TimeLimitId -> TimeLimitMissionData.ShowRewardId`.
  `economy._mission_show_reward_id` falls back to that row (70001 exp+cash),
  and `h_complete_mission` stacks the TimeLimitMissionData Reward1/2/3 bundles
  per `complete_mission.parm` = earned star (GetTimeLimitMissionStar uses rest
  vs Reward3/2/1Time). Parm-less completes default star 0 (base only).
- **`show_reward_items` defaults missing ItemCount to 1** (matching
  `economy._show_reward`) — 183 drop-style SRD item slots had empty counts and
  previously paid nothing. audit: copy(68), slot(31), tower(80), escort(10),
  box(63), curated `contents`, guild-battle reward ids, first-buy/big-pack all
  resolve to VALID_ITEM_IDS only.

## Latest changes (2026-12-10, real daily board + reward-id invariant pinned)

- **The daily-mission board is now the REAL 144-row DailyMissionData.**
  `DAILY_MISSION_IDS` was the legacy 2001 register: `daily_mission_ids_for_level`
  returns the DailyMissionData daily ids whose `LevelMin..LevelMax` contain the
  character's level (band 1 = 20001..20020 + 29001/29101..29103; band 80 =
  20101..20120 + 29006/29116..29118). `daily_reward_items(level)` resolves the
  per-level `_show_rhdh`/`_show_rhqh` AdaptData `DorpKeyDic` keys → real
  ShowRewardData rows → real ItemData ids. `_claim_daily_mission` pays BOTH
  tiers through `grant_daily_mission_reward(612)` (field 0 = rhdh value, 1 =
  rhqh value as `encode_reward_item_list` object arrays).
- **Daily objectives are actually completable in-world.** `_mission_npc_spawns`
  registers + spawns the real NpcData rows that band-1 "Defeat the Enemy"
  (LogicIDs 2001/2008 -> npc 602/605) and "Visit local residents" targets name,
  on their `TargetMapId` maps; `_bump_kill_missions` advances the level-band
  dailies (same set_mission_param(524)/set_mission_state(523) pushes as side
  missions). Confirmed by an end-to-end kill→complete→claim test
  (`test_game_systems.py: test_daily_kill_claim_pays_adapt_rewards`).
- **Reward-id invariant verified across the WHOLE export, pinned by tests.**
  `tests/test_item_integrity.py` now asserts (a) every `Item1..8` in every one
  of the 1987 ShowRewardData rows is a real ItemData id, and (b) every
  `ItemID*`/`ItemN` grant column in EVERY table is a real ItemData id. The only
  offender in the whole export is the CopySceneRewardData dev-leftover row
  (ID "1", Item1="1") — enumerated in `_UNUSED_TABLE_ARTIFACTS`; the server
  never reads that table. SurviveBattle 323xx / WildBoss 503xx / ActivityBoss
  49001 / LadderReward 33301+33001/33101 are server-side-computed drop-table
  pointers in the original game (per Audited tables, not ItemData rows) — the
  server never emits them as rewards (survive/wild pay scaled gold/exp;
  `_grant_reward_items` drops+logs anything unresolvable and now EXCLUDES it
  from the toast blobs so a future emitter can't crash RewardItem.UpdateItem).
- **kill-mission pacing note**: the daily loop pushes a set_mission_param per
  daily target too, so `test_kill_mission_progress_and_complete` polls the DB
  for progress==4 instead of reading one param per kill.

## Verified (do not re-audit)

- All 1987 ShowRewardData rows' items are real ItemData; MultiTower boxes
  (34001) chain through real SRD; 49001/503xx/323xx/333xx are drop-table
  pointers that resolve to nothing in the bundle and are server-computed.
- `RankPVPLineReward.ShowRewardInfo` reads `LadderRewardData.ShowRewardID`
  — **all ten 33201..33210 `ShowRewardData` rows EXIST** (arena rank daily
  settlement "竞技场排名_日结": 1002 ingots×10-50 + 2002 honor×30-300); the
  rank panel is client-local (`RankPVPRewardRootLogic` reads the tables, no
  RPC). `ReputationWin/Lose` (33001/33101) and `DropID` (33301) reference NO
  exported table (33001/33101 unused by the panel; 33301 a drop-table
  pointer) — the server's per-win cash/diamond reward is a documented
  reconstruction, not table-derived. `LadderDailyReward` (100 rows,
  RankPos 1..100, all `Rewards:'1'`) is a server-side daily-settlement table
  with no client-visible claim/receipt push identifiable → documented gap.

## Latest changes (2026-12-10, escort convoy 620/621 + level-seal fix)

- **Escort/robbery runs are now server-visible.** Accepting a Class-4/5
  mission spawns the real convoy NPC (NpcData 99999 "护送NPC/EscortNPC", map
  = EscortData.MapId) and pushes `send_escort_info(621)` `{npcid, lineIndex,
  mapInfoId}`; `complete_mission` pays the per-level payout AND pushes
  `grant_activity_reward(620)` `{type = EscortData.Type (1/2), state 1, win
  true, items}` so the real client's `grant_activity_reward_handler` shows
  MissionPass/CopyFail with real ItemData blobs. The 620 item blobs are
  asserted real-ItemData in `test_escort_convoy_spawn_and_activity_result`.
- **Level seal reported inactive.** `sync_common_data(614)` now sends
  `server_level = config.MAX_LEVEL` + a future `start_time` (next-seal
  countdown). Without the tags the client's `ServerLevelSealRatio()` assumed
  server level 0 → past level ~4 it INHIBITED displayed exp via
  `LevelSealData[(level)]` (inhibit <1.0); with a future start_time it returns
  1.0 across the whole level range (`test_sync_common_data_carries_seal_state`).
- Rank-pvp `RANK_PVP` per-win values remain a documented reconstruction (no
  per-win table exists; `LadderRewardData`/`LadderDailyReward` are the only
  rank reward data).

## Latest changes (2026-12-10, full MissionData coverage + item-id guardrails)

- **All mission ids are now real MissionData rows.** `economy.MISSIONS` is
  rebuilt from `mission_rows()` (numeric keys only) + `escort_rows()`, so
  ~615 defs resolve though `economy.mission_def()` (curated override →
  table row fallback → None). `mission_row()` clamps to real rows; dangling
  `NextID` chains that point at a non-row are returned as `None` by
  `mission_def()` so the chain simply stops. `accept_mission(112)` accepts ANY
  real row (side missions like 50001, escorts still draw the day-scoped pool),
  `complete_mission(113)` pays the row's ShowRewardData payout.
- **Kill-type missions progress in-world.** `_pay_npc_kill` →
  `_bump_kill_missions` matches the killed NpcData row against every active
  mission's MissionRequireData target: pushes `set_mission_param(524)` per
  kill and `set_mission_state(523)` at the target; `complete_mission` then
  pays real ShowRewardData (which feeds `_grant_reward_items`). Scuffle
  online-missions are excluded so one kill = one tick (they advance through
  `_bump_online_mission`). Unmatched kills never bump progress.
- **The client's mission dictionary is populated ONLY from pushes**, so the
  world-entry paths (`h_map_ready`, `_begin_world_entry`) `_sync_missions`
  every entry, and `h_character_create` seeds main mission 1001 ACCEPTED
  (the dev world-entry sync carried it) so a fresh character has a HUD quest.
- **Reward-item invariant enforced at the grant boundary.**
  `_grant_reward_items` routes 2001 exp / 2002 honor (→ title exp) /
  currencies 1001-1004 to balances and only real ItemData rows to the bag;
  anything else is dropped + logged. Guild-battle rank medals
  (37001-37003, NOT ItemData rows) are recorded in a per-character progress
  ledger `gb_medal_<id>` instead of the bag (handlers_guild_battle.py).
  Audited every reward source (ShowRewardData 1987 rows,
  OnlineMissionData, FirstBuyData, SlotData, BigPackageData,
  MissionData `_items`, escorts, shops): ALL ids are real ItemData or a
  currency/exp/honor token — zero bad ids. `_sync_backpack` still hides
  legacy fixture stacks from the wire as defense-in-depth.

## Latest changes (2026-12-10, item-id reconciliation + box rewards)

- **`economy.ITEMS` is 100% real ItemData rows.** The 13 legacy synthetic
  fixture ids (1..40) are REMOVED; the `SYNTHETIC` whitelist in
  `tests/test_item_integrity.py` is an empty frozenset (a hard guard against
  re-adding fabricated ids). `VALID_ITEM_IDS` guards every encode path. The
  DB may still hold stale fixture stacks (tests create them); `_sync_backpack`
  hides them from the wire while keeping counts.
- **Every box reward resolves to real rows**: assortment weapon packs
  9101-9105 (fn 95401..95405) grant a random real weapon of the pack's tier;
  badge x10 packs 9700-9708 (fn 80019..80027) grant 10x the family's Lv.1
  BadgeData row; LOCK1 boxes (9403 badge case) need their FunLock key (9404)
  via `open_item_package` indexId2. `test_open_unresolved_box_kept` uses 9800
  (圣诞赌博箱, fn 95300 — genuinely unterivable).
- **Fire-and-forget pvp RPCs handled**: `rank_pvp_reward(545)`,
  `rank_pvp_start(547)`, `real_pvp_state(548)`, `real_pvp_start(549)` → `h_noop`
  (their client handlers return null; rank/real start only call
  SceneManager.StartGame locally). Coverage audit unhandled drops 8 → 4.
- **`notify_confirm_state` (603) now emitted** by the team-copy confirm relay
  (`h_ret_ask_confirm_multi_copy_scene` pushes `{characterId, state}` to every
  member per ack so each prep page flips the ready/refuse pic). This closes the
  last reachable gap in the client-push audit; the remaining un-emitted pushes
  (514/532/575/601/613/620/621/653/659/683) are documented decisions.
- **Protocol coverage is complete**: `ask_confirm(601)` now has `h_ask_confirm`
  (client handler is an empty stub; the server never pushes a prompt). The
  audit reports 19/19 RPC tags handled, 0 client->server requests without a
  handler, and the only remaining "no body/no handler" tags are the 4
  legitimate fire-and-forget RPCs (gather_team, request_bar_fight,
  login_max_count, guild_battle_start).
- **LOCK1 box flow sim-verified**: `tools/sim_client/scenarios/lock_box_flow.json`
  buys 9403+9404, opens with indexId2, decodes through Assembly-CSharp.dll.

## Latest changes (2026-12-10, mono verification + Buy Diamond shop)

- **`mono` (6.12) is installed in this sandbox; the FULL original-client
  matrix runs every suite**: 368 tests pass (299 python/e2e + 69
  `tests/test_sim_client.py` scenarios through real `Assembly-CSharp.dll`
  under Mono). `tools/sim_client/run_sim_client.py` pins `ATG_START_LEVEL=80`
  — the scenario JSONs were authored against the old level-80 default and
  e.g. `equip_flow` buys a LVL1 chest expecting it to swap the WORN starter
  chest into the bag, which only differs when starting > level 10. The
  standalone server default stays `ATG_START_LEVEL=1` for real gameplay.
- **Shop type 4 = the "Buy Diamond" recharge tab and MUST stay empty.**
  `ShopUIRootLogic.OnClickBuyDiamondBtn → ask_shop_list{type=4}`
  → `ret_ask_shop_list_handler` routes type==4 into
  `BuyDiamondRootLogic.Reset`, which maps each `shop_list[].ID` through
  `DataManager.GetPurchaseDataBuyId` and `BuyDiamondItem.Reset` dereferences
  the `PurchaseData` UNGUARDED. The stripped APK ships NO PurchaseData table,
  so a non-empty list hands the client a null and CRASHES the panel. The
  handler answers `ret_ask_shop_list` WITHOUT the shop_list field (absent =
  `HasShop_list=false`; `encode_object` raises SprotoError on literal None —
  never pass `None` in a push body). Verified by
  `tools/sim_client/scenarios/diamond_shop_flow.json` + `test_diamond_shop_scenario`.
- **`_ITEM_TYPE_OF` maps ItemData `8`(ADD_GOLD)→`"gold"`.** Type-8 rows are
  the currency 1002 (excluded) AND the usable ingot packs 5004/5005/5006
  (金条*10/50/100, `use_effect` 100/500/1000 → `_apply_item_use` grants
  INGOT). `_bag_container` routes any non gear/badge/fashion type to
  ITEM_BACKPACK, matching the client's ITEM tab (ItemContainerTool keeps
  everything non-EQUIP there).
- `analysis/PurchaseData.cs` / `analysis/BuyDiamondRootLogic.cs` /
  `analysis/ret_ask_shop_list_handler.cs` are the source of the type-4 rule.

## Latest changes (2026-12-10, account-progress sweep)

- **`economy.ITEMS` defines EVERY real ItemData row** (669). Invariant to keep:
  any id the server puts in a gameitem blob must exist in the APK `ItemData`
  table (the client calls `DataManager.GetItemDataByID` and null-crashes
  otherwise) AND in `economy.ITEMS` (for `type`/container/use routing).
  `_ITEM_TYPE_OF` mirrors `GameDefine.ITEM_TYPE`; the currency/exp pseudo-rows
  (1001-1004, 2001-2004) are deliberately excluded — they route via
  `currency_item_currency` / `add_exp`, never `add_item`. The only non-ItemData
  ids in ITEMS are the 13 legacy synthetic test items (1-40), never reachable
  by a real client flow. `tests/test_item_integrity.py` pins all of this.
- **Mounts = a garage, not one car.** The client stores `ret_mount_info` as a
  `Dictionary<string, mount>` keyed by mount ID (`PlayerCarRootLogic.Reset`),
  so the server must list EVERY owned car in the push. Ownership = union of the
  per-mount `car_colors` map + legacy `characters.car_id`
  (`_owned_car_ids`, `_mount_blobs`). `MOUNT_EQUIP` id is a STRING.
- **Level-gated handlers read the live row.** `_require_char` re-fetches the
  character by id instead of trusting the stale pick snapshot (level rewards,
  retrieve, shop windows, big packs).
- `tests/test_account_max.py` drives a fresh level-1 account to maxed across
  every subsystem and back through a re-login; `START_LEVEL` config overrides
  the creation level. **Full suite 367 pass in-environment (Mono 6.12
  installed): 299 python/e2e + 68 original-client sim scenarios.** The sim
  harness pins `ATG_START_LEVEL=80` (`run_sim_client.py`); the standalone
  server default stays `1`. `tools/check_protocol_specs.py` 0 issues.

## Latest changes (2026-12-10, slot odds now from the real table + shop wire Mono-verified)

- **Slot machine outcomes are weighted by the REAL `SlotData` columns** —
  `Prob` for a paid spin and `Prob_Free` for a free spin (`SlotData.cs`
  declares both). `_roll_slot_row(free)` (handlers_pvp.py) reads them instead
  of the old guessed `row_weights`/`rank4_weight`/`rank5_weight`; a 0/empty
  weight excludes the row and row 9999 (no RewardMap) can never be returned
  (client Substring-crashes on an empty pattern). `h_spin_slot` passes the
  free flag so free spins roll against `Prob_Free`. Test
  `test_slot_roll_uses_real_slotdata_prob` pins the weight vector to the
  table; Mono `slot.json` (53 asserts) still passes. Committed `79402d9`.
- **Shop wire format Mono-verified against the ORIGINAL client** (committed
  `ee21d2f`, sim suite now 68 scenarios): `shop_item` rides wire tags
  0=ID(string), 1=ItemID(string), 2=Quality, 3=PriceType, 4=Price, 5=Limit,
  **6=unused**, 7=curNum, 8=Discount, 9=Class; `P.encode_shop_item` matches
  the decompiled `shop_item.cs` decode (no crash). New data-driven
  `tools/sim_client/scenarios/shop_wire_flow.json` (visitor → verfiy → login
  → ask_shop_list paging → buy_shop_item) asserts the decode through
  `Assembly-CSharp.dll`.
- **Noop endpoints re-confirmed as registered-but-NEVER-SENT** (no `Send<>`
  call site in the dump): `request_guild_reward`(196), `enter_single_exp_scene`
  (276), `use_dance_sound_box`(314), `equip_inlay`(304), `gather_team`(177),
  `ask_pickup_item`(119), plus empty-body RPCs 545-549/578/670. Each carries a
  valid REQUEST_SPEC so a stray frame decodes and is logged; `h_noop` acks
  (pinned by `test_unused_endpoints_ack_without_error`). `equip_inlay` is a
  real protocol (gameitem has an `inlay` field-10 map) with no UI driver in
  the dump — not guessed.
- Removed dead `Handlers._roll_quality()` (superseded by attr-score-derived
  quality via `GD._appraised_quality`).

## Latest changes (2026-12-10, sim suite green + real-ItemData copy rewards)

- **All 67 `tests/test_sim_client.py` scenarios pass** (was 63 pass / 4 fail;
  the four were stale seed/scenario data, not server bugs):
  `shop.json` ENTER_SHOP maxPage is 3 now (prof-1 EQUIP_SHOP = 47 rows after
  the class filter, not the old 97-row / 5-page count); `trip_flow` /
  `character_info_flow` had to hop BACK to map 11 so the `npc_create` (509)
  re-spawn push fires (map 1 has no NPCs — see NPC_SPAWNS below);
  `test_consign_populated_market_original_client` now seeds a REAL ItemData
  listing (50001 badge) because `h_consign_sale_item` refuses non-ItemData ids
  (the auction id rides into every buyer's bag -> Bag NullReference).
- **Server-wide real-ItemData grant audit:** every `add_item(...)` call site,
  every shop goods table, ShowRewardData slot, NPC loot and legacy copy
  fallback now references a real ItemData row. Fixed `_copy_default_reward`
  (base used legacy item 1 -> now real potion 9001) and the two legacy copy
  fixtures (1, 2) that granted items 1 / 20.
- **Batfighter starter crate** (`open_item_package`, ItemData Function 74000)
  grants a random real LVL1-8 fists weapon (20001 + tier*100).
- Full suite: 285 python + 67 Mono; spec audit 0 issues.

## Latest changes (2026-12-14, batch 9 — survive run completion + Mono-verified)

- **`enter_teleport_point` (251) is an IN-MAP respawn, not a warp home.**
  `SurvivalBattleSceneManager.OnArriveTelePortPoint` sends it when the player
  reaches a transport tower mid-run; the old handler `world.leave()`d the
  player to the main city and never pushed `enter_map`, so the run kept
  playing client-side against a relocated WorldPlayer. It now picks a random
  `MapInfoData.RelifePos` slot of the CURRENT map (survive maps 1101/1102
  encode `(x,y,z,o)` quadruples, plain maps 3-tuples), persists it, broadcasts
  the new spot, and never switches scenes. Verified by
  `tests/test_wild_survive.py::test_teleport_tower_respawns_in_survive_map` and
  the Mono harness scenario `tools/sim_client/scenarios/survive_scene_flow.json`
  (enter_survive_batttle -> tower respawn -> leave_copy_scene -> enter_map back
  to the city, 23 checks / 0 failures through the real dll).
- **`leave_copy_scene` re-registers the player after scene-switch entries.**
  Scuffle/survive/shop interiors `world.leave()` the origin roster and join the
  copy map; the old leave handler only rewrote `wp.map_id` and pushed
  `enter_map`, leaving the player orphaned (absent from the city roster, no AOI
  broadcast). Now it leaves the current roster and re-joins the origin with an
  AOI broadcast.
- **Survive battles hand off the scene.** Daily bar-fight button (type 7) only
  sends `enter_survive_batttle`; the server ports the player using
  `SurviveBattleData.MapID` (1101/1102) because `SurvivalBattleSceneManager`
  reads `CurrentMapInofData.Param1` on Init.
- **`mono-runtime` now installed in the sandbox** — the full original-client
  sim suite (`tests/test_sim_client.py`, ~70 scenarios) RUNS here instead of
  skipping (they auto-skip when `mono`/`tools/sim_client/bin` are missing).

## Latest changes (2026-12-10, batch 8c — auto-match queue ranks + escort research)

- **`update_queue_rank` (577) now emitted** (`server/handlers_team.py`): when a
  teamless player queues solo via `random_select_team` (214), the server pushes
  `{rank, remain_time}` (rank = 1-based position in the goal's solo pool, time
  always 0 — the client's `update_queue_rank_handler` only renders `rank`
  (`#{100158}`); field 1 is not displayed). Ranks are re-pushed to the remaining
  queued players when a solo player is paired or drained into a team. The Mono
  sim decodes it as `{rank=1 HasRank=True remain_time=0 HasRemain_time=True}`;
  misc_flow PUSHES 61→62, tests updated (`test_solo_match_pairs_two_queued_players`
  asserts the 577 body).
- **`apply_join_state` (576) now emitted on the leader's verdict**
  (`h_apply_join_result`): both approve and reject push `{teamid, isAgree}` to
  the applicant — `apply_join_state_handler` clears the applicant's pending
  "requested" badge via `RemoveApplyTeam` on isAgree=0 (before, a rejected
  applicant's UI stayed stuck until a relogin; the reject already pushed
  `cancel_apply_join_team` 573 to the leader). `test_team_verify_apply_flow`
  asserts both directions.
- **`notice_guild_battle_rank` (676) now broadcast after a round settle**
  (`_settle_guild_battle_round`): `broadcast_all {guildId}` to every online
  player — the client handler sets `PlayerCommonData.ChampionGuildId` and
  refreshes the champion guild crest on player frames (`RefreshPlayerGuildPic`).
  Only pushed when a winner exists (a round with no participants leaves the
  standing champion). `test_guild_battle_round_resolution` asserts both online
  players receive it with the winner's guild id.
- **Rank-PvP ladder now spawns the opponent zombie (`rank_pvp_create_zombie_user`
  544).** `select_pk_character` (135) was pushing only the empty
  `rank_pvp_start` (547) — the client's `rank_pvp_create_zombie_user_handler`
  does `ObjInitPlayerData.InitData(request.character)` + `CreateZombiePlayer`
  and shows the `PVPBeforeStartRoot` pre-battle page (opponent name/pic/
  combValue), so without a 544 push the real client never spawned an opponent.
  The server now pushes 544 with a FULL `SprotoType.character` blob (reuses
  `W.encode_character_blob`, which gained a `comb_value` param so the
  pre-battle page shows the opponent's ladder combat value) BEFORE the 547
  start push. Candidate cards now also carry `profession`/`level`. The Mono
  sim `rank_pvp.json` scenario asserts `HasCharacter: true` on the 544 push
  (decoded by the REAL Mono `character` decoder) then the start push;
  `test_rank_pvp_ladder_flow` asserts the zombie blob fields.
- **Escort/robbery activity researched — implementable except the convoy spawn
  trigger.** `send_escort_info` (621) `{npcid(i), lineIndex(i), mapInfoId(s)}` +
  `grant_activity_reward` (620) `{type(i,0), state, win(b), items}` (type 1
  escort / 2 robbery, both pushed to owner+robber). `CurMission` escort/robbery
  missions carry Params 1=npcid 2=line 3=map 4/5=x/z*100 (`GetEscortNpcPos`,
  `FunctionBtnRootLogic.OnClickEscortFollowBtn`). The v235 EscortData (id
  30001-30010, MapId 109-111, Type 1/2, StartTime 73800, DurationTime 3540,
  MaxPlayNum 1-2, ActivityMapId 84/85/131-138) and the activity window come from
  `ret_request_activity_info` (619). **BLOCKER**: no client→server RPC starts a
  convoy (no `Send<escort>` site anywhere; the convoy is fully server-timed) and
  no captured frame pins the convoy npcdataid/spawn/travel-time, so a faithful
  spawn is impossible without a live multi-client capture. Documented in
  docs/FEATURE_COVERAGE; the two RPC endpoints (620/621) stay emit-only-not-used.
## Latest changes (2026-12-13, misc single-player sweep through the Mono client)

- **`misc_flow.json` sim scenario (PASSED=45/0 vs the original client)** — the
  remaining no-response-class / string-field-0 single-player RPCs are all
  wire-safe: `refresh_online_misison` (309, empty-ack, ingot-gated re-roll),
  `update_guild_dance_time` (315, request field 0 is `index` not `time`),
  `use_dance_sound_box` (314, cosmetic placement), `ask_pickup_item` (119,
  server grants kills directly), `equip_inlay` (304, noop empty-ack on the
  4-int request — gem-socket economy not reconstructed, no decompiled caller),
  fashion equip/unequip (221/222, `{0:2}` replies decode via the response
  class), `mount_unequip` (237, request field 0 is STRING `ID`), `buy_invest_pack`
  (271) + `buy_big_pack` (272, string status acks), `request_big_pack` (260 →
  `ret_request_big_pack` 648 push) + `request_special_big_pack` (274 →
  `ret_special_big_pack` 656 push), `syn_friend_info` (538, friend list push).
  Batch 2 (55/0): `start_battle` (220, never replied — an echoed session frame
  WOULD desync), `title_req_level_up` (156, gated `{}` ack flushes NO ret push
  — wait box times out), `require_daily_active_reward` (265, string status
  ack), `open_multi_tower_reward` (283, real one-shot claim → 638 toast),
  `copy_swipe_out` (232, string status ack via the response class).
  Batch 3 (63/0): team-info RPCs — `get_team_list` (165) answered by the
  `ret_get_team_list` (574) PUSH (empty teams object-array for a fresh char);
  `leave_team` (166)/`update_team_setting` (163)/`urge_team_leader` (450) return
  silently for a no-team char. Batch 4 (74/0): `leave_copy_scene` (108),
  `request_bar_fight` (206, NO handler -> no echo at all),
  `sign_bar_fight`/`enter_bar_fight` (282/207, string status acks),
  `require_invest_reward` (263, string status), and `leave_game` (234) LAST
  because it **closes the connection** (`await s.close()` after the ack) —
  nothing may follow it in a scenario. Batch 5 (80/0): `weapon_inhert` (305,
  lowercase field names), `equip_inhert` (184, sent EMPTY — the harness's
  `GetProperty` misses the camelCase `indexId1` names even though they exist in
  the DLL; the full inherit wire is pinned by `test_equip_inhert.py`) and
  `tianti_req_win_count_rewards` (157, `{index}`) all refuse cleanly.
  `misc_flow.json` now PASSED=108/0 PUSHES=61 after batch 8, and
  `tools/check_protocol_specs.py` stays at 0 issues / 0 uncovered client
  types. Batch 8 (108/0): `enter_survive_batttle` (246 — the client typo with
  THREE t's; `FindType("Protocol+enter_survive_battle")` returns null) — the
  server ECHOES `{id(s,0),floor(i,1),type(i,2)}` and spawns the wave
  (npc_create) + COUNT_DOWN; no response class so the reply decodes via the
  all-string-at-0 request class, then `leave_copy_scene` aborts the 90 s run;
  `enter_scuffle_batttle` (273, also triple-t) — a fresh level-1 char hits the
  CopySceneData-1201 MinLevel-19 gate and is refused `{ID,floor}` cleanly.
  Earlier batch 7 (102/0): `facebook_link` (5) / `facebook_unlink` (6) — the
  only two `ret_`-less profile RPCs WITH response classes; server no-op acks
  decode `decoded=response` in the ORIGINAL client; `guild_req_list` (152,
  empty world -> ret_guild_req_list(562) with an empty guild_info
  object-array), `guild_req_info` (153, not-in-guild -> ret_guild_req_info(563)
  `{3:false}`), `search_guild` (176, no match -> ret_search_guild(586)
  `{1:0}`) — all three fire-and-forget with the ret push decoded via the
  `request` class; `request_guild_reward` (196, h_noop SILENT, session
  survives). Earlier batch 6 (90/0): `attribute_inhert` (302, all-int request,
  NO response class — the `{0:2}` refusal decodes via the request class);
  `gather_team` (177) has NO server handler — the session tolerates the
  unhandled tag; `mount_equip` (236) pushes `ret_mount_equip` (631) decoded as
  a map<string,mount> (empty own-mount list = zero-length stream — must not
  desync); auto-match `random_select_team` (214) / `stop_random_select_team`
  (216) both ack `{}` cleanly. Wired to `test_misc_flow_scenario`. Key
  takeaway: fire-and-forget tags
  whose request field 0 is a STRING must have their status ack mirrored into a
  string (`_ack` already does this) — an int there makes the request-class
  decode read_string throw.

## Latest changes (2026-12-13, social/side-channel sweep through the Mono client)

- **`use_skill_buff` (209) ack desynced the client — FIXED.** It has NO
  response class and its request field 0 is `List<buff>`; the old `{0:0}`
  ack was decoded as that array slot and threw `invalid array value` in
  `SprotoTypeDeserialize.read_array_size` (the sim CATCHES this class of bug;
  the Python tests alone cannot, since the server-side session decode is more
  lenient). `h_use_skill_buff` now acks an EMPTY body (`{}`), `RESPONSE_SPECS`
  is `{}`, and malformed buff entries are skipped so the ack is never dropped.
  Regression: `tests/test_pvp_dungeons.py::test_use_skill_buff_empty_ack`
  plus the `social_flow.json` sim scenario (wired to `test_social_flow_scenario`).
- **`social_flow.json` sim scenario (PASSED=39/0 vs the ORIGINAL client)**:
  `use_skill_buff` (209, empty ack → `{HasBuffs=False}`), `update_sex_mini_score`
  (277, `{0:0}` ack decodes as request id=0), `play_social_dance` (275,
  broadcast-only), `car_chase_result` (193, `{state:false}` reply decodes from
  the request class), `ask_copyscenes_info` (145 → answered via the
  `sync_copyscenes_info` (555) RESPONSE_ALIAS push carrying the 60-entry
  copyscene_info[] array), `enter_empty_scene` (451), `del_friend` (125 →
  `ret_del_friend` (535)), `retrieve_account` (660, `{0:1}` refusal decodes as
  request id), `add_friend` (124, request decode only — the sim is single-player,
  so the self-friendship is refused silently; the 2-player push decode stays in
  the Python `test_friends_flow`). Note: `h_character_create` REUSES the
  account's existing character, so a scenario cannot mint a second char for a
  friend target.

## Latest changes (2026-12-13, combat/panel sweep + change_skill_index data-loss fix)

- **`change_skill_index` (316) wiped the char's stored data**: it called
  `set_char_data(char_id, {"skill_index": ...})` and `set_char_data` REPLACES
  the whole JSON blob — every plan toggle deleted title/refine/equip_quality/
  welfare. Now merges into existing data first; regression test in
  `tests/test_skills.py`. Watch out for this call pattern elsewhere — partial
  `set_char_data` writers are a data-loss bug class.
- **2 new sim scenarios, PASSED vs the original Mono client** (covered
  handled tags 150 → 162):
  - `combat_flow.json`: `accept_damge` (111, `List<acceptdamge>`
    {id,damage,skillId,effinfoId,cri}) → server rebroadcasts as
    `show_damage_board` (511); `impact_npc` (298) is sent with an EMPTY body
    (its single `type` field is never set by ObjRagdollNPC); `tutorial_finish`
    (306), `change_show_type` (223) `{0:0}` acks decode from the request
    classes (no response class).
  - `panel_flow.json`: `update_game_server` (7, sync server list);
    `change_skill_index` request field is `index`; `request_level_pack` (256)
    → `ret_request_level_pack` (644); `require_level_reward`/`receive_level_reward`
    (262/297) are SILENT until their gates are met; `heart_beat` (218) echo
    decodes as its response class; `update_client_state` (280), `game_check`
    (308), `refresh_online_state` (281), `start_download` (269) `{}` acks
    decode as request pushes.
- **`test_map_and_line_helpers` updated**: `enter_new_map` (106) replies an
  EMPTY body (the removed {0:0} ack decodes as the STRING mapInfoId field and
  desyncs the client); test map is `"1"` (real MapInfoData id), not `"2"`.
- **`enter_new_map` (106) wire desync FIXED**: the client sends it
  FIRE-AND-FORGET (`Send<T>` — TeleportPoint/TeleportPointNew/
  ActivityTipsRootLogic/TutorialCarSceneManager, no response class). The
  server used to reply `{0:0}` pushed on tag 106, which the client decodes as
  `enter_new_map.request` whose field 0 is the STRING `mapInfoId` — sproto
  threw `invalid pos.` on every teleport (caught by the sim's "pump decode
  exception"). `h_enter_new_map` now replies EMPTY (the world change is
  delivered purely by aoi_add/npc_create pushes) and refuses unknown maps
  silently. Same pattern review: 155/251 reply `{0:int}` which decodes
  cleanly as the request's int field 0; a reply frame is harmful only when
  the ack's field-0 kind mismatches the request's field-0 kind.
- **Buy/sell update_item container routing** (`_bag_container`,
  handlers.py): `update_item_handler` looks an index up in EXACTLY the
  container named by `containertype`, and the client keeps four separate
  backpacks (equip 0 / item 2 / badge 3 / fashion 5). Shop buys/sells were
  pushing every non-equipment item as ITEM_BACKPACK (2), silently dropping
  the fresh badge/fashion update (only the full SYNC_* rescue hid it).
- **New sims (all vs the ORIGINAL Mono client):** `potion_flow.json`
  (change_potion 185 fb; consumables land ITEM_BACKPACK=2),
  `rename_flow.json` (re_name 301 fb → ret_re_name 680 {name,state=1}),
  `badge_merge_flow.json` (badge_merge 199 — session-with-callback; fresh
  char can't afford the 4x+100k merge so the wire is validated via state=2),
  `trip_flow.json` (enter_new_map 106 map hops + change_scene_line 155 +
  invalid map refusal). Committed 0b97716 + 5d (see git log).
- **`ask_character_info` (142) wire bug FIXED**: its response field 0 must be
  a FULL `SprotoType.character_look` (the client's RetAskCharacterinfo reads
  character.general.profession; OtherPlayerInfoUILogic reads the equip map).
  The old friend_info blob desynced the client's `read_obj<general>` →
  sproto "invalid decode header" → request silently unanswered. Fixed via
  `W.encode_character_look` (now also fills equip/skills maps when the
  target's gear is supplied). The general/attribute/attribute_other/visual/
  equip/skills wire tags mirror rank-PvP opponent cards reuse the helper.
- **More sweeps (all PASSED vs Mono):** `skill_use_flow.json` (102 sends
  `List<attack_list>{id,value}`; ret_skill_use 508 broadcast),
  `abandon_mission_flow.json` (114 → ret_abandon_mission 522 {missionId s,
  ret}; ret 0 success, 2 not-accepted), `character_info_flow.json`
  (request_daily_mission 121 EMPTY-body fb → send_daily_mission 530 pushes,
  ask_character_info 142 sync full character_look, enter_teleport_point 251
  fb returning to main-city spawn), plus the earlier trip_flow (enter_new_map
  106). Tests: test_skill_use_flow_scenario, test_abandon_mission_flow_scenario,
  test_character_info_flow_scenario, test_trip_flow_scenario.
- **Sweep inventory so far:** kill_npc, attribute_inhert, consign_sale,
  potion, rename, badge_merge, trip, skill_use, abandon_mission,
  character_info/daily/teleport. ~62 handlers remaining of the ~93 originally
  unswept (AGENTS.md start-of-pass list).
## Latest changes (2026-12-13, kill/copy/enhance/download sweeps through the Mono client)

- **Open-world kill swept.** `tools/sim_client/scenarios/kill_npc_flow.json`
  (`PASSED=26 FAILURES=0`): `attack_local_npc`(317, `damge`=the pushed
  `npc_attribute.id`, `effinfoId`=skillId STRING) -> `show_damage_board`(511);
  the lethal hit broadcasts `local_npc_die`(307, `npcid`(0)=NpcData row
  STRING) + `drop_item_info`(527 — body must stay FLAT: serverId/pos_x/
  pos_z/type/item/ownServerId; the client's drop handler dereferences
  `itemDataByID.Type` and a body-wrap kills the packet pump) +
  `aoi_update_attribute`(510, exp/gold/level). e2e
  `test_open_world_kill_flow` forces the loot roll (real `kill_npc` path)
  to pin the drop wire + payout.
- `download_reward_flow.json` + e2e: `download_finish`(270) is fire-and-
  forget (`Send<download_finish>()`, no rsp handler) — the ack AND the
  whole claim (show_reward_items_tips 638 + backpack burst + start_enter_game
  654) ride pushes; one-shot + persisted via `db.get_progress`.
- `copy_complete_flow.json` (full wave clear, PASSED=30 PUSHES=62) and
  `enhance_flow.json` (story gear -> copy material -> `equip_enhance` ->
  update_item, PASSED=47 PUSHES=109); ScenarioRunner `$var+N` offsets.
- **`single_copy_scene_npc_die`(127)** keyed on field 0 = the NPC ServerId
  (`request.characterId = objNPC.ServerId`), NOT field 1 (npcdataid String).
  The old keying froze copies at wave 1. Tests updated (`tests/test_
  pvp_dungeons.py`, welfare, wild_survive).
- **download reward:** `h_download_finish` responds first (client opens a
  10 s wait box) then grants via pushes; `db.get_progress("download_done")`
  guards the one-shot. Rewards are the real `DownloadRewardData` "1" row.

## Latest changes (2026-12-13, guild-battle wire sweep + 8-tag disposition)

- **Guild-battle flow swept through the ORIGINAL client**
  (`tools/sim_client/scenarios/guild_battle.json`): a real `guild_create`
  (146→567) then the whole weekly-war UI — `req_guild_battle_info`(285→662),
  `set_guild_battle_member`(289→666), `req_guild_battle_member`(288→665),
  `guild_battle_guess`(290→669), `req_guild_battle_rank`(287→663),
  `req_guild_score_info`(291→667), `req_guild_battle_state`(295→673),
  `enter_guild_battle`(286→677) — all decode with zero failures through the
  Mono client (`PASSED=43 FAILURES=0 PUSHES=27`; `test_guild_battle_scenario`).
- **Error-wire bug fixed (same class as the request-only int/string acks).**
  The no-guild/no-permission failure paths replied `{0:<int>}` on the
  request tag, which `RESPONSE_ALIASES` deferred **onto the ret_* push** —
  but `ret_guild_battle_info`/`_state`/`_score_info` field 0 is an OBJECT
  and `ret_guild_battle_member`/`_rank` is an obj-LIST, so the real client
  read the error int as a length-prefixed blob and desynced. Now the failure
  paths push real objects / empty obj-lists:
  - `RET_GUILD_BATTLE_INFO`/`_STATE`: `{0: encode_guild_battle_info(errno,…)}` (helper `_err_battle_info`)
  - `RET_GUILD_SCORE_INFO`: `{0: encode_guild_battle_score_info([])}`
  - `RET_GUILD_BATTLE_MEMBER`/`_RANK`: `{0: encode_object_array([])}`
  Regression: `test_guild_battle_errors_are_wire_safe`.
- **The 8 no-response-spec tags are DISPOSED (all correct, no spec needed).**
  `gather_team`(177), `request_bar_fight`(206): client registers the request
  class but never sends it (protocol.py comments). `rank_pvp_reward`(545),
  `rank_pvp_start`(547), `real_pvp_state`(548), `real_pvp_start`(549),
  `login_max_count`(578), `guild_battle_start`(670): server → client PUSHES
  decoded with the client's *request* class (no reply ever comes back). All
  eight have only a `request` class (no `response`), so `RESP=None` is the
  correct spec; the sim harness already drives 545/547 (`rank_pvp.json`) and
  670 (idle push only when a round is live).
- **Inner-guild panels verified through the ORIGINAL client**
  (`tools/sim_client/scenarios/guild_inner.json`,
  `test_guild_inner_scenario`): after `guild_create` the notice (169),
  member info (170→581 dict map), log (174→584 string list), donate
  (175→585), skill list (212→609 dict map of 7), skill level (151→564),
  star chart (293→671 dict map of 102), star update (294→672 empty map when
  unaffordable), shop open (171→582 type+12-row dict), shop buy
  (172→583 itemId/buyCount/cost/leftNum) all decode with zero failures. This
  also confirmed: `ret_guild_req_info`(563) rides `_push_guild_info` after
  every member-visible mutation; `ret_open_guild_shop` is the only way the
  client gets the catalog (`req_open_guild_shop`/`req_buy_guild_goods` have
  NO call sites in the decompiled client — they're registered but never
  sent, so field-0 semantics of `req_buy_guild_goods` can't be confirmed
  from a caller; the server keys it by goods_id and the ret echoes the shop
  item id).
- **Mailbox flow verified through the ORIGINAL client**
  (`tools/sim_client/scenarios/mail_flow.json`,
  `test_mail_flow_scenario`): self-`send_mail`(122) surfaces as a
  `mail_update`(531) push that the client decodes flat (mailId/context/
  receiveId), `mail_operation`(123) read/delete fire-and-forget,
  `req_offline_chat`(168) re-delivers persisted mail as more 531 pushes
  (the inbox's only init path — there is NO mailbox-fetch RPC), and the GM
  report form `send_mail_box`(284) is sent string-shaped. Mail persists
  across the offline re-delivery (readTime/mailState mirror the read flag).
- **FIXED (wire bug): `aoi_relife_player` push nulled movement on the
  client.** `h_relife_player` shipped the revive blob as a *`character`*
  (`{id(0), movement(7)}`) but `aoi_relife_player.request` decodes the
  nested object as **`character_relife`** — a DIFFERENT sproto type where
  `movement` rides **tag 2** (id 0, attribute_other 1, movement 2). Field 7
  read as unknown data → `request.character.movement` was null → the
  handling code dereferenced `movement.pos` and the revival silently failed
  on every client. Blob now ships `{id(0), movement(2)}`. Verified through
  the ORIGINAL Mono client (`tools/sim_client/scenarios/relife_flow.json`,
  `test_relife_flow_scenario`: `character.id == charId` AND
  `character.movement.HasPos == true`), plus
  `test_world_entry::test_relife_player_broadcasts_aoi_character` decodes
  the blob at tag 2. Lesson: PUSH NESTED OBJECTS WITH THE SPROTO TYPE THE
  CLIENT HANDLER DECLARES — push/request class ≠ the `character` type by
  default.
- **Tower ecosystem swept through the ORIGINAL client** (extended
  `tools/sim_client/scenarios/tower_flow.json`, `test_tower_flow_scenario`):
  the ret pushes use the client's DEDICATED `ret_*` classes (NOT the
  request classes): `ret_request_tower_copy_info`(606) and
  `ret_tower_wipe_out`(607) wrap a `tower_info` object, `ret_grant_tower_reward`
  (625) carries type/id/items/tower_info/specials, `ret_tower_reset`(626) is
  a bare `state` bool. All decode through the Mono client after
  `enter_tower_copy_info`(204) re-fetch, a free `tower_wipe_out`(208),
  `grant_tower_reward`(203) and `tower_reset`(230). `stop_leave_copy`(250)
  is empty + reply-free.
- **Mission dialog + skill bar swept through the ORIGINAL client.**
  `mission_flow.json` now drives the multi-delivery mission (1001, count=2)
  exactly like StoryDialogRootLogic/DialogUILogic: one
  `update_misison_parm`(178, {missionId STRING, paramType, paramValue}) per
  sub-step → `sync_mission`(519) push with the map<string,ownmission>; the
  last step is finished by `update_misison_complete`(182) which pays the
  reward and auto-accepts the next mission. `skill_flow.json` drives
  `skill_level_up`(130, skillId as a STRING, ack is string field0) →
  `sync_skill_info`(540) and `change_skill_position`(192) slot drag →
  another 540 push; both decode through the client.

## Previous: (2026-12-13, full-flow wire sweep; request-only acks are STRINGS)

- **Every flow now verified through the original Mono client.** All 36
  `tools/sim_client/scenarios/*.json` (appraise/badge/chat/consign/copy/
  damage_board/dance/enemy_revenge/equip/first_buy/friends/guild/inventory/
  item/mission/mount/pack_open/pk/play/rank_list/rank_pvp/refine/retrieve/
  shop/shop_real/signin/skill_up/slot/storage/team/tower/welfare/welfare_flow/
  wild_survive + login/play) run with `FAILURES=0 PUSHES=N` through the
  ORIGINAL Assembly-CSharp.dll. `tests/test_sim_client.py` 40 passed; full
  pytest 302 passed; `tools/check_protocol_specs.py` 0 issues.
- **Rule of thumb (wire bug class #1): a tag that registers ONLY a request
  class has NO response class, so EVERY frame on that tag — the server's
  reply AND any push — is decoded by NetReceiver with the REQUEST class.**
  When that class's field 0 is a string/bool (most singletons), replying
  `{0: <int>}` makes the client's `read_string()` throw and desync the
  session. Fixed across the board:
  `skill_level_up(130)`, `change_skill_position(192)`,
  `copy_swipe_out(232)`, `enter_scuffle_battle(273)`,
  `enter_survive_batttle(246)`, `enter_wild_boss(201)`,
  `sign_bar_fight(282)`, `enter_bar_fight(207)`, `use_dance(229)`,
  `buy_big_pack(272)`, `enter_empty_scene(451)`,
  `require_daily_active_reward(265)`, `buy_invest_pack(271)`,
  `require_invest_reward(263)`, `req_guild_notice(169)`,
  `mount_equip(236)`, `mount_unequip(237)`,
  `enter_multi_copy_scene_confirm(222)`, `car_chase_result(193)`
  (bool). Helper: `Handlers._ack(s, msg, status)` replies
  `{0: str(status)}`.
  `REQUEST_SPECS`-style replies that echo a real field (survive id / boss id)
  keep the field's own string value. `RET_REQUEST_WILD_BOSS_INFO`/`RET_...`
  error paths send EMPTY native streams (`encode_object_array([])` /
  `{0: ""}`), never ints.
- **`RESPONSE_SPECS` now mirrors the request classes for request-only tags**
  (`CHANGE_SKILL_POSITION {0:'s',1:'i'}`, `COPY_SWIPE_OUT {0:'s',1:'b'}`,
  `BUY_BIG_PACK {0:'s'}`, `SIGN/ENTER_BAR_FIGHT {0:'s'}`,
  `USE_DANCE {0:'s'}`, `CAR_CHASE_RESULT {0:'b',1:'i',2:'s'}`,
  `SEND_MAIL_BOX {0:'s'}`): the harness decode with those specs now matches
  what the real client will decode.
- `send_mail_box(284)` is the GM feedback form, NOT the mailbox fetch:
  reply is `{0:""}` (fire-and-forget); incoming mail always rides
  `mail_update(531)` pushes. Regression updated in `test_game_systems.py`.
- ScenarioRunner now counts a frame the ORIGINAL client cannot decode as a
  `FAIL` (previously just logged) — a desynced sproto reader is exactly the
  class of bug the sweep hunts.

## Latest changes (2026-12-10, damage board SIM-verified via the original client)

- `tools/sim_client/scenarios/damage_board.json` (+ `test_damage_board_scenario`)
  drives the 511 damage popup through the ORIGINAL Assembly-CSharp.dll: after
  map_ready the Mono client decodes the `npc_create` burst to learn the
  NPC's *server id* (WorldNpc ids are 9001+, NOT the NpcData kind row id —
  `damge/effinfoId` field 0 must be that server id or `get_npc` returns
  None), sends `attack_local_npc`(317), and decodes the returned
  `show_damage_board` object array (`HasDamges=True`). Sim: 20 passed.
- **Sim gotcha**: the scenario must send `map_ready`(100) first — with
  `ATG_GATE_HANDOFF=0` the harness never triggers the scene load, so
  `s.world_player` is only set by `h_map_ready` (the real client fires
  map_ready after OnLoadingOver). Without it `h_attack_local_npc` returns
  silently (wp None) and no board is broadcast.

## Latest changes (2026-12-10, damage-board wire fixes)

- **Damage popups now ride `show_damage_board`(511), the ONLY damage-board
  push NetReceiver wires a handler for.** `accept_damge`(111) is a pure
  client→server batch report (SkillLogic sends it every hit loop; NetReceiver
  has NO accept_damge handler), but the server was *broadcasting* its own
  counter-hit / PvP-hit popups at tag 111 — the client decoded then silently
  dropped every one, so no damage numbers ever rendered on a real client.
  Now: `h_attack_local_npc`'s NPC counter, `h_local_character_attack`'s PvP
  popup, and the `h_accept_damage` 111-batch rebroadcast all go out at 511 as
  an object-array of `acceptdamge` (`{0: encode_damage_board([...])}` — the
  only shape the wire accepts; bare ints at tag 0 decode as garbage objects
  and crash the board loop). Tests: pvp-board + batch-rebroadcast in
  test_world_entry, NPC-counter in test_game_systems.

## Latest changes (2026-12-10, team random/PVP matching sweep)

- **`real_pvp_register` (138) implemented** (was `h_noop`). `{state}` toggles
  the live 1v1 queue (`server.real_pvp_queue`, FIFO); state=0 leaves, state=1
  joins. When a 2nd player joins, both are paired immediately and each
  receives the empty `real_pvp_state`(548) + empty `real_pvp_start`(549)
  pushes — the only client-side entry to a live-pvp fight
  (`real_pvp_start_handler` → `SceneManager.StartGame`; the NetReceiver wires
  both as pushes). Dropped connections are purged from the queue.
- **`random_select_ok` (610) now emitted on every auto-match landing.**
  `h_random_select_team` already formed/joined teams, but never pushed 610,
  so on the real client a matched solo stayed in "searching" forever
  (`random_select_ok_handler` is what closes the wait and opens TeamRootNew).
  Now a teamless player dropped into a matching team, both partners of a solo
  pair, and every solo drained by a leader's active match all get
  `random_select_ok {id(goal str), type1(int)}`.
- Tests: `test_real_pvp_register_matches_pair` (queue/FS/leave + 548/549
  empty-body pushes to both), `random_select_ok` assertions added to
  `test_solo_match_pairs_two_queued_players` and
  `test_leader_match_drains_queued_solo`. Suite green.

## Latest changes (2026-12-10, AOI in-world broadcast wire fixes)

- **AOI_ADD (505), AOI_UPDATE_MOVE (507), AOI_STOP_MOVE (513), AOI_REMOVE
  (506) were all double-wrapped.** `W.encode_aoi_add`/`encode_aoi_update_move`
  return the FULL push body (`{0: object}`), but every call site re-wrapped
  them as `{0: <full body>}`; `World.leave` wrapped `_encode_aoi_remove`
  (which returns `{0: char_id}`) the same way. The real client reads
  `aoi_add.request.character` via `read_obj<character_aoi>`, so field 0 had
  to BE the character_aoi object; the nested envelope made it read the blob's
  length as `id` and drop the frame — **no observer ever saw another player
  spawn, move, or disappear.** Fixed with `world.broadcast_raw` + `push_raw`
  (all 11 AOI_ADD sites, h_move 507/513 relay, leave→506).
- **stop-move relay:** a `move` frame with `moving=false` now broadcasts
  `aoi_stop_move(513)` instead of 507 — `aoi_update_move_handler` only
  AddMovePoint-s a ghost (it never stops), so a standing mover would keep
  drifting otherwise (513's handler InterruptMove-s the object).
- Tests: `test_aoi_add_uses_character_aoi_blob` rewritten to decode field 0
  as character_aoi DIRECTLY (the old test decoded the broken double wrap and
  passed "for the wrong reason"); new `test_aoi_update_move_body_is_single_wrapped`,
  `test_move_relays_stop_as_aoi_stop_move`, `test_aoi_remove_field0_is_bare_integer`.
  Full suite 270 passed.

## Latest changes (2026-12-10, copy-scene entry wire fix)

- **`enter_copy_scene` (107) is a PURE ONE-WAY request on the v235 client** —
  no `response` class, no NetReceiver handler (`Send<T>(req)` opens
  `WaitResponseUIRootLogic.OpenWaitBox(107, …)`, which closes on the SCENE
  change driven by the push burst, not on a reply). The old server ack
  `s.respond(msg, {0: 0})` emitted a tag-107 frame whose body was decoded by
  the sim's request-class generic handler as `enter_copy_scene.request` and
  blew up ("invalid pos": field 0 `mapInfoId` is a STRING, the ack carried an
  INT). The real client drops an echoed-session frame but the wire shape was
  still wrong. **Fix: the server never sends a tag-107 frame.** `h_enter_copy_scene`
  rejects silently (log only) and answers the one-way request with the
  session-less push burst it already emitted (`npc_create` 509 + `count_down`
  553 + `notice_money_copy_reward` 615). `RESPONSE_SPECS[ENTER_COPY_SCENE] =
  None` marks "no reply ever"; `check_protocol_specs.py` prints it as
  `NO-REPLY`. General rule: a protocol with no client `response` class and no
  NetReceiver handler must NOT be given a session echo or a same-tag ack —
  answer with ret_*/sync_* pushes only.
- Full 15/15 sim-scenario sweep green (PASSED~530, FAILURES=0, PUSHES~424,
  zero "pump decode exception"), incl. new `copy_flow.json` (enter 107 ->
  npc_create/count_down pushes, original-client decode). Full pytest suite:
  **265 passed**. `tools/sim_client/src/ScenarioRunner.cs` keeps a tiny
  `DumpLastFrame` (raw last-buffer hex) + full exception stack on pump catches
  for the next wire hunt; server `send_raw` trace was removed after the bisect.
- **Auto-match now forms teams** (handlers_team.py, "random/pvp matching
  still stubbed" is gone): a leader putting an open team in the matching pool
  drains queued solo players (skipping offline / already-in-team chars, since
  `add_team_member` is INSERT OR REPLACE), and a teamless `random_select_team`
  first joins an open matching team, else pairs with another queued solo
  player into a fresh VERIFIED team (leader = the earlier queuer,
  `is_verify=0` so the client's Match button flips to "stop matching"; the
  team stays in the pool to absorb more up to TEAM_MAX_MEMBERS=4), else queues
  solo. Covered by `test_team.py::test_solo_match_pairs_two_queued_players` +
  `test_leader_match_drains_queued_solo` (9 team tests pass; team sim green).

## Latest changes (2026-12-10, use_item effects from real ItemData.Function)

- **`use_item` now grants real-world effects** (`_apply_item_use` in
  server/handlers.py, driven by `economy.ITEMS` entries). The enrichment loop
  in `server/economy.py` stores each real item's raw `ItemData.ItemType`
  (`item_type`) and its `Function` amount (`use_effect`), and `h_use_item`
  applies: POTION(3)/POTION_2(27) → restore Function HP capped at max_hp;
  ADD_COIN(7) → money1; ADD_GOLD(8) → gold bars (ingot); ADD_DIAMOND(9) →
  diamond; DKP(12) → guild contribution; ADD_EXP(11) → exp;
  ADD_HONOR(10) → title exp. Each grant pushes the fresh balances through
  `_refresh_attr_push` (which now also carries the CURRENT exp and title
  level/exp instead of 0 — the client's ExpLine reads real progress after any
  equip/appraise refresh).
- **`use_item` REFUSES gear** (`equipment`/`badge`/`fashion`) — success 0 and
  no stack change — so a stray/malicious request can't destroy equipment that
  the client only manages through `equip_item`.
- **Boxes are NOT consumed via use_item** — the client opens type-15 packages
  through the separate `open_item_package(224)` → `ret_open_item_package(617)`
  flow (`h_open_item_package`, already implemented), so `_apply_item_use`
  leaves their Function alone.
- Verified by `tests/test_economy.py::test_use_item_grants_currency_and_heals`
  and the original-client Mono sim (`item_flow.json` now ends with a `use_item`
  on the unequipped armour that the ORIGINAL `Assembly-CSharp` encoder sends;
  server replies ret_use_item success=0 and the client decodes it — 20 PASS).

## Latest changes (2026-12-10, welfare-flow sim — level reward + sign panels)

- **New `tools/sim_client/scenarios/welfare_flow.json`** — runs WITHOUT world
  entry (welfare routes only need `_require_char`, so every pushed reply is
  freshly provoked by the request, no stale world-burst matches): after
  create, `req_level_reward(674)` → `ret_level_reward` (674) with a 7-level
  `level_reward` map; `request_sign_week_info` → `ret_request_sign_week_info`
  (641) `{cur_sign:1, cur_sign_state:True}`; `sign_week` (255) empty body →
  `ret_sign_week` (643) `{cur_sign:1, cur_sign_state:False}`; `sign_30_day`
  (254) empty body → `ret_sign_30_day` (642) `{cur_sign:1,..,count:31}`
  (count = live month-day count). 17 PASS / 0 FAIL.
- **Sign requests ride empty bodies.** `SignWeekRootLogic`/`SignMonthRootLogic`
  build `sign_week.request{day}` / `sign_30_day.request{day}` but call
  `Send<>()` with NO argument, so the wire body is empty (`day` stays local).
  Server ignores field 0 — correct — and the ret pushes close the wait boxes
  (255/254). `request_sign_week_info` has an empty request class.

## Latest changes (2026-12-10, mission-flow sim — sim can now send body-less rpcs)

- **`map_ready` (100) is a body-less frame** — `Protocol.map_ready` exists but
  there is NO `SprotoType.map_ready` class (`SetProtocol` without `SetRequest`),
  so the client sends tag 100 with a null request body.
- **Sim runner fix**: `ScenarioRunner.DoRpc` no longer requires a
  `SprotoType.<name>` class — body-less protocols (character_list, map_ready)
  send a null request through the original `NetSender`. `FindType` now tolerates
  partial type loads (`ReflectionTypeLoadException` → `e.Types`).
- **`world_player` is only assigned in `h_map_ready`** — so world-driven server
  behavior (move → visit-mission progress, aoi broadcasts to self, adds) is
  inert until the client sends tag 100. The mission_flow scenario sends
  `map_ready` right after the world-entry burst.
- **New `tools/sim_client/scenarios/mission_flow.json`** — full
  login/create/pick/spawn + map_ready → accept_mission(112) → move(101) →
  complete_mission(113) through the ORIGINAL client: ret_accept_mission (520)
  `ret=0`, `set_mission_state` (523) pushes `missionstate=2` after the move,
  and ret_complete_mission (521) `ret=0`. 20 PASS / 0 FAIL.

## Latest changes (2026-12-10, spawn/visuals + original-client sim validation)

- **Spawn position canonicalized to the main city.** `W.entry_spawn(row)`
  (server/world.py) resolves a saved DB row to a valid `(map_id, pos)`; when
  the row has no valid position it returns the dev birth
  `MAIN_CITY_MAP ("11", 7007, 100, 5033)` — it NEVER defaults to map "1"
  (`Data.bundle` names map 1 "LoadingScene", so a spawn there means the
  loading window never finishes). The reconnect / `h_enter_map` / pvp-warp
  call sites all route through it. `test_spawn_resolves_to_main_city` guards
  the all-zero / map-"1" DB rows.
- **character.movement sits at DECODE tag 7, property at 5** (client
  `character.cs` decode switch: 5=property, 6=visual, 7=movement).
  `encode_character_blob` matches; established by `test_character_equip_wire`
  / new `test_character_blob_movement_at_wire_tag_7`.
- **characterVisual wire policy (RE-verified): the DECODE switch wins.** The
  decompiled `characterVisual.cs` `set_` properties claim tag 14 = WeaponItemId,
  but the property's `decode()` switch reads 14 as `mount_color` and 15 as
  `WeaponItemId` (`ItemInfo` route). The captured `my_player_template.bin`
  agrees (tag 15 = "30001"). So `_visual_blob` writes WeaponItemId at 15.
- **Pick screen + in-world models now show the equipped gear.**
  `encode_character_overview` gained an `equip` param wiring the worn
  `EquipData.ModelId` parts (tag map {head→2, body→3, leg→4, weapon→5}) so
  `FakeObjLogic.InitFakeObject` renders the real outfit; `WorldPlayer.equip`
  is threaded through `encode_aoi_add` / `encode_character_aoi_blob` and
  refreshed on equip/unequip via `_refresh_attr_push`. `h_character_list` /
  `h_character_create` pass `list_equipped_quality`.
- **Original-client Mono sim now validates login→spawn AND the item flow.**
  `tools/sim_client` runs the shipping `Assembly-CSharp.dll` on Mono with a
  Unity shim (build.sh; needs `mono-runtime mono-devel mono-utils`):
  - `scenarios/spawn.json`: full login/create/pick → every world-entry push
    (503/504/510/614/592/616/604/611/540/550) decodes with ZERO failures —
    the strongest end-to-end wire proof available in-sandbox.
  - `scenarios/item_flow.json` (new): `unequip_item` (117) → `update_item`
    (525) remove worn pack slot + bag insert, aoi refresh, `sync_backpack_item`
    (592) with the item — all decoded by the original client, 19 PASS / 0 FAIL.
  - `run_sim_client.py --scenario-file tools/sim_client/scenarios/item_flow.json`.
- **Bag Tab freeze — verdict: NOT a wire bug.** The client bag UI
  (`BackPackRootLogic`) reads its LOCAL containers; population is pure-push
  (`sync_backpack_item`/`sync_badgepack_item`/`sync_fashion_backpack_item`
  handlers insert into the first empty slot via `GetItemByIndexId` →
  `GetFirstEmptyItemIndex`). All three pushes decode cleanly in the sim with
  real item payloads. A ~30-40s freeze when opening the bag during world entry
  is consistent with the map-scene load still blocking the main thread
  (client-side asset/scene issue), not a mis-encoded server frame.

## Latest changes (2026-12-10, offline mailbox delivery + wire-tag sweep)

- **The mailbox is PURELY push-driven, so offline mail is now re-delivered at
  login.** `FriendInfo.UserMailList` is filled ONLY by `mail_update(531)`
  pushes — there is NO client request that fetches the mailbox list
  (`SendMailBox` is the GM report form; `MailUIRootLogic` only sends
  `mail_operation(123)`). `req_offline_chat(168)` is the client's one-and-only
  init call, so `h_req_offline_chat` now pushes EVERY persisted mail as a
  `mail_update` (`_push_mail_updates`), so a player who got mail while away
  still sees it in the box after relogin. `mail_operation` op 0 (read) now
  persists via a new `mails.read` column (schema migration added), and the
  re-delivery emits `readTime`/`mailState` accordingly so the client shows it
  marked read. New regression test `test_offline_mail_delivered_on_req_offline_chat`.

## Latest changes (2026-12-10, wire-tag drift sweep — 3 encoders fixed)

- **A systematic sweep found THREE hand-written encoders using property-index
  tags instead of the client's DECODE-switch wire tags** (the same class of
  bug, in SprotoType classes where every wire layout was never contiguous):
  1. **`encode_mail_update`** — the decompiled `mail_update.request` uses
     *field indices* in its property setters (`set_field(2)` for title) but
     its `encode()`/`decode()` agree the WIRE TAGS skip 2: title(3)
     senderTime(4) receiveId(5) readTime(6) context(7) mailState(8)
     sortTime(9) items(10 MAP<string,item>) expireday(11). The old encoder
     wrote title at 2 (client reads unknown data → "no title!!!" / silent
     lose) and expireday at 10 as an INT while tag 10 is a MAP —
     `read_map` on an int desyncs sproto. The mailbox
     (FriendInfo.UpdateMailData) is populated ONLY by this push, so it's the
     one true mailbox path.
  2. **`encode_guild_info`** — client tags 0..14 then 16..22 (wire 15 unused);
     the encoder wrote guildBoss/guildBattle at 15/16 and shifted
     viceNum/elderNum/playerJob/icon/disactiveState down by one, so the guild
     panel showed wrong officer counts/flags on the REAL client.
  3. **`encode_shop_item`** — client tags 0..5 then 7..9 (wire 6 unused); the
     encoder wrote curNum/Discount/Class at 6/7/8, so the shop tab read the
     discount as the purchase count.
  Lesson: **trust the generated class's `encode()`/`decode()` tag switch,
  NOT the property `set_field(N)` indices** — in SprotoType classes where a
  wire tag was skipped they differ. `tools/check_protocol_specs.py` parses
  the decode switch (correct) so RESPONSE/REQUEST_SPECS are right; only the
  hand-written `encode_*` payload builders can drift. The remaining encoders
  (position/random_attri/ownmission/acceptdamge/activity_info/guild_member/
  friend_entry/character_aoi/aoi_update_attribute/... ALL decode cleanly
  against their client spec — empirically verified via `tests/test_sproto.py`).

## Latest changes (2026-12-10, leaderboards + combat-value tip + push specs)

- **Every leaderboard tab is live.** `request_top_rank_list(191)`→598 now
  serves all 7 boards the client's `RANK_TYPE` enum exposes: FIGHT (combat
  value), LEVEL (character level), GUILD (member count), LADDER (rank-pvp
  `pvp_score`, desc), TOWER (cleared `tower_floor`, desc), CAR (best
  `car_chase_best` chase time, ASC), SEX (sex-mini score via
  `update_sex_mini_score(277)`). Only record-holders appear. Tests:
  `tests/test_rank_list.py`.
- **`comb_value_up_tip(651)` wired.** The push was registered client-side
  (`comb_value_up_tip_handler` → `FightingValUpgradeRootLogic.Reset(pre,
  next)`, the count-up overlay) but never emitted by the server. It now fires
  from the gear-progression flows that actually move the combat value —
  `equip_enhance(167)` (the blast of the source is its `K*itemLevel` term),
  `equip_item`, `equip_appraise` on worn gear, `equip_inhert` —
  whenever `power > old_power`, with `{current: old_power, next: power}`.
  NOTE: `equip_refine` does NOT change `combValue` (refine attrs feed only
  the displayed stats, not per-item combat values), so it never tips.
- **Protocol spec audit**: the 5 server pushes missing RESPONSE_SPECS
  (AOI_ADD, NOTIFY_COPY_START_INFO, NPC_CREATE, START_ENTER_GAME,
  UPDATE_COPYSCENE_INFO) got shapes; `REQUEST_DANCE_STATE_INFO` gained
  `{detail}`; 27 more TAG_NAMES added. `tools/check_protocol_specs.py`:
  uncovered 115, issues 0. Push shapes the test harness decodes land in
  RESPONSE_SPECS (`decode_response` reads it), though the client itself
  decodes pushes with the REQUEST class.

## Latest changes (battle-info damage board — bar fight / wild boss / guild boss)

- **`request_battle_info(231)` / `start_battle(220)` / `ret_battle_info(627)`
  registered + implemented.** BarFight/GuildBoss/WildBoss **scene managers
  poll 231 every ~2 s** while the fight UI is up; the server pushes
  `ret_battle_info(627)` {`battle_info`{`damage_list(0) List<damage_list
  {name,dmg,id}>`, `my_rank(1)`, `my_damage(2)`, `all_damage(3)`,
  `lastKill(4) STRING`, `end_time(5)`}, `type(1)`}. Both requests are `{}`;
  231 is answered by the 627 push, and **220 is a one-way marker with NO
  client response class** (echoing desyncs — same rule as 283/slot). Wire
  shapes confirmed from `analysis/SprotoType/ret_battle_info.cs` +
  `battle_info.cs` + `damage_list.cs`.
- **Client render (MultiRankSmallRootLogic):** for `type==4` (BAR_FIGHT) the
  client sorts the list by damage desc, truncates to top 6 and computes the
  player's rank by `id == MainPlayerServerId`; other types use the server's
  `my_rank`/`my_damage` directly and show the full list. So 627's damage_list
  can be unsorted for bar fights but must be rank-ordered otherwise.
- **`server/battle_board.py` (`GameServer.battle`):** per-activity in-memory
  damage ledger. Bar-fight kills confirmed via `single_copy_scene_npc_die`
  (copy_id -2) credit the killer with the killed NPC's real `NpcData` HP;
  wild/guild boss scenes seed participants on `enter_wild_boss` /
  `enter_guild_boss_scene` (which set `s.battle_key = ("wild"/"guildboss",
  id)` and `s.battle_targets` = the spawned boss/guard npc id). Killing the
  boss/guard in-world (`attack_local_npc` kill path) credits the board with
  the NPC's real `NpcData` HP (`BattleBoard.add_damage`+`set_last_kill`).
  The client never reports PvE damage against NPCs on the wire (only
  `local_character_attack` vs players), so per-kill scoring is a documented
  reconstruction — the transport itself is faithful.
- Tests: `tests/test_welfare.py::test_bar_fight_battle_info_board` +
  `tests/test_wild_survive.py::test_wild_boss_info_and_enter` (extended).
  `check_protocol_specs.py` 0 issues; 220/231/627 present in
  `docs/PROTOCOL_COVERAGE.md`.

## Latest changes (online missions — scuffle pane Class-7 kill missions)

- **Online missions implemented end-to-end** (the scuffle/dayly pane in
  `NewActivityInfoRootLogic.UpdateScuffleInfo`). The scuffle copy scene 1201
  (CopySceneData SubType 20, MinLevel 19, MaxLevel 80, MaxPlayNum 10) carries
  ONE daily mission in its `copyscene_info` blob: field 4 `str` = the rolled
  **OnlineMissionData id**, field 6 `state` = 0 idle / 1 accepted /
  2 complete. `economy.ONLINE_MISSIONS` (74 real rows from the APK's
  OnlineMissionData) maps each online id -> its Class-7 `MissionData`
  (e.g. 1001 -> 30501, LogicID 30001, kills 41011 `NpcData` 100x, star 1,
  ShowReward 38001) with `MISSION_REQUIRE` (MissionRequireData.RequireNum by
  LogicID) and a weighted `roll_online_mission(level)` pick.
- **Accepting the online mission is `accept_mission{missionId(str),
  onlineId(str)}`** (field 1 = the OnlineMissionData id). The accept handler
  routes onlineId to `_accept_online_mission`: it accepts the Class-7 mission,
  flips the copy state to 1 and pushes `ret_accept_mission(520)` WITH field 3
  = ownmission {missionId, state, quality, parm} — the v235
  `ret_accept_mission_handler` calls `AcceptMissionSuccess(request.mission)`
  and copies `parm` into the mission, so `parm[1]` MUST be the numeric
  OnlineMissionData id (`CompleteMissionSuccess` reads it back for the
  MissionPass reward popup). The normal accept path got the same field-3
  ownmission (without it the client NRE-d on accept).
- **Kill progression**: `_bump_online_mission` fires from
  `h_attack_local_npc` when the dead NPC's NpcData row id matches the
  mission Target. It re-pushes `set_mission_param(524)` progress and, at
  RequireNum, `set_mission_state(523)`=2 (MISSION_STATE.COMPLETE) + copy
  state 2. Class-7 missions auto-claim (MissionManager sends `complete_mission
  (113)` on COMPLETE); `h_complete_mission` pays the ShowRewardData
  reward (granted via `_grant_reward_items`) and finishes the row.
  NOTE (bug fixed 2026-12-10): `_bump_online_mission` used to bail while
  `mrow["state"] != 1`, but in-progress mission rows carry state **0** (state
  1 = COMPLETE) — so in-world kills NEVER advanced the count. It now skips
  only `state == 1`. `test_online_mission_kill_advances_in_world` drives the
  full loop (accept → enter scuffle → kill the spawned 41xxx/42xxx target →
  progress push); `test_online_mission_kill_bump_then_claim` seeds state 0.
- **`refresh_online_misison(309)`** rerolls the mission (fire-and-forget, no
  response class) for `HangupMissionCost` GOLD = **ingots** (item 1001 is
  cash; MONEY_TYPE.GOLD=1 maps to CURRENCY_INGOT per `CURRENCY_BY_PRICE_TYPE`).
  It drops the accepted mission, re-rolls deterministically and pushes a fresh
  `sync_copyscenes_info(555)` list. State-2 (complete) missions can be
  re-accepted (they are Repeat=1) to restart the kill count.
- **The scuffle map spawns the mission target.** `h_enter_scuffle_batttle` (273)
  calls `_spawn_online_target`: when the accepted mission's MissionData
  TargetMapId matches the map being entered (1201 floor 0 / 1202 floor 1), the
  server spawns the real NpcData row via `economy.npc_kind_for_row(target)`
  (lazily registers a WorldNpc kind from the APK NpcData table — 41011 Jorro
  Lv.15 Hp 16432 on 1201, 42031 Lord Blake on 1202). The map otherwise has no
  static spawns, so the NPC_CREATE push is the target; dead corpses lazily
  respawn on the next `attack_local_npc`, so a 100-kill RequireNum stays
  grindable in one scene.
- Specs: `REFRESH_ONLINE_MISISON=309` added to protocol constants + request
  spec `{}`; `RET_ACCEPT_MISSION` response spec extended with `3:"o"`.
  `MissionRequireData` extracted into `game_tables.json`. 9 scuffle/online
  tests added; full suite 223 passed.

## Latest changes (2026-12-10, daily-mission progression + full suite 232)

- **Daily mission flow implemented end-to-end** (mission id 2001 "Courier Run",
  visit map 11). Ground truth: the client's `MissionManager` learns a daily
  mission ONLY from the `send_daily_mission(530)` push
  (AcceptMissionSucess reads ownmission {missionId str, missionstate,
  missionquality, parm int-list}); progress updates ride the
  `set_mission_param(524)` push (`SetMissionParam(missionId, paramindex-1,
  param)` — paramindex is **1-based**, so the server sends `{0:id, 1:1, 2:n}`
  for slot 0); completion flips via `set_mission_state(523)` to
  MISSION_STATE.COMPLETE=2. **Rewards are NOT paid at completion**: because a
  Class-0 mission flips to COMPLETE, `MissionManager.SetMissionState`
  auto-sends `complete_mission(113)`; the server pays only then, through
  `ret_complete_mission(521)` (`CompleteMissionSuccess`) +
  `grant_daily_mission_reward(612)` (`ResetDailyMissionReward` MissionPass UI).
- **Progress keys are day-scoped** (`daily_mission_<id>_<day_key>` / `_prog`,
  `economy.day_key()`), so missions reset on the daily roll. Wire state = 1
  (ACCEPTED) while active, 2 (COMPLETE) when finished, 3 = claimed-today
  (skipped by the send_daily_mission push so the panel clears).
- **Trigger**: `h_request_daily_mission(121)`, `h_map_ready`, `h_enter_map`,
  `h_enter_new_map`, `h_enter_empty_scene` and `_progress_visit_missions`
  (move) all re-kick `_check_daily_mission_map`, so entering the main city (or
  moving inside it) completes the visit daily; the client's auto-claim then
  pays. `h_complete_mission` routes id 2001 to the daily claim path **only**
  when the char has NOT accepted it into the regular mission table (tests
  reuse the id as a generic visit mission).
- New REQUEST_SPECS for the push classes (decode/coverage): SET_MISSION_STATE
  {0:"s",1:"i"}, SET_MISSION_PARAM {0:"s",1:"i",2:"i"},
  GRANT_DAILY_MISSION_REWARD {0:"oa"}, SHOW_REWARD_ITEMS_TIPS {0:"oa"}.
  `show_reward_items_tips` is now spec-decoded by the harness (field 0 =
  object array), so `tests/test_retrieve.py::_tip_items` and
  `tests/test_pvp_dungeons.py::_tip_items` handle both raw-byte and
  list-decoded bodies.

## Latest changes (2026-12-12, gate→game handoff restored w/ boot-stuck guard)

- **Gate→game handoff is BACK (config-gated).** The v235 client does NOT
  finish the scene load on the gate connection — it opens a fresh game
  connection only after the gate closes. The code had dropped the
  `_close_after(s, 1.5)` close from `h_character_pick`, so a device boot stuck
  on the first screen (loading bar parked ~90-98%). `h_character_pick` now
  arms `asyncio.create_task(_close_after(s, 1.5))` behind
  `config.GATE_HANDOFF_CLOSE` (env `ATG_GATE_HANDOFF`, default ON). The close
  is SKIPPED when the client already entered the world on that connection
  (`Session.world_entered` set by `h_map_ready`/`h_enter_map`) so an in-world
  session is never torn down. On the fresh game connection the client
  re-logins and sends `map_ready` unconditionally; `h_map_ready`'s `from_db`
  path re-kicks the world entry (enter_map + main_player_create + skill sync)
  there — this is the boot-stuck fix surface the prior session flagged.
- The pytest `server` fixture and `tools/sim_client/run_sim_client.py` set
  `ATG_GATE_HANDOFF=0` (single-connection harnesses never enter the world, so
  an armed close would kill their sessions mid-scenario). Tests:
  `test_gate_handoff_closes_connection_when_world_not_entered` and
  `test_gate_handoff_keeps_world_entered_connection` toggle it back on and
  prove both sides of the guard. Full suite 217 passed (sim tests skip when
  mono missing — Debian 13 ships no mono package).

## Latest changes (2026-12-12, respond-vs-push audit batch)

- **One-way RPC answers fixed (commit c72b1db, full suite 231 passed).**
  Cross-checked every wait-box request tag (client `OpenWaitBox` call sites in
  `analysis/*.cs`) and every `s.respond` on a tag whose client registration
  has NO `SetResponse` class. The v235 client DROPS an echoed session frame
  on a one-way tag, so the state/UI the handler meant to deliver never
  arrived. Fixes:
  - `guild_req_info(153)`: now PUSHES `ret_guild_req_info(563)` on every path
    (success via `_push_guild_info`, guild-less via `{3: False}` — closes the
    panel wait box and opens the guild list). Added
    `GUILD_REQ_INFO: RET_GUILD_REQ_INFO` to `RESPONSE_ALIASES`.
  - `mail_operation(123)`: **op codes were swapped vs the client**.
    MailUIRootLogic: 0=read, 1=delete, 2=collect, 3=collect-all, 4=delete-all
    (server previously treated 1=collect, 2=delete). Now persists the
    client-faithful effect.
  - `send_mail(122)`: online recipient now gets `mail_update(531)` in the
    REAL `request` layout (FriendInfo.UpdateMailData: mailId0 sendertype1
    title2 senderTime3 receiveId4 readTime5 context6 mailState7 sortTime8,
    expireday10; senderType 5=USER; tag 9 items map MUST be omitted or the
    client misdecodes an int as a map) via new `encode_mail_update`.
  - `request_daily_mission(121)`: now PUSHES `send_daily_mission(530)`
    ownmission objects (MissionManager.AcceptMissionSucess) per
    `economy.DAILY_MISSION_IDS`; `RESPONSE_SPECS` `{0:"oa"}`->`{0:"o"}`
    (single object). state/progress read from progress keys
    `daily_mission_<id>_state/_progress`.
  - `relife_player(132)`: `aoi_relife_player(512)` now carries a CHARACTER
    blob (id0 + movement7 = `sproto.encode_object({0: char_id, 7:
    wp.movement_blob()})`), which is how the client's ObjMainPlayer
    /ObjOtherPlayer OnRelife revives. Death push `notice_relife_player(618)`
    (type1 cost2 itemId3 characterid4 name) was already correct.
  - `accept_damge(111)`: dropped the dead echo (fire-and-forget broadcast).
  - `send_mail_box(284)`: GM feedback form now persisted to new `feedback`
    table; keeps echoing the mail list only as a harness convenience.
  - Audit method: grep client `OpenWaitBox(\d+)` + `Protocol.SetResponse`
    (`analysis/Protocol.cs`) vs handler `s.push*/s.respond`; every wait-box
    tag is answered by a push (direct, `_push_*` helper inside the handler, or
    the aliased deferred-respond flush). All remaining `respond` on one-way
    tags are harmless drops (e.g. equip_item/change_item_state/refresh).
- **Live server relaunched on the new code** (same `ATG_DB_PATH=/tmp/atg_live.db`,
  tunnel still `194.213.18.204:35325`); visitor->verfiy smoke passes.

## Latest changes (2026-12-12, slot machine faithful + live-server relaunch)

- **Slot machine is now v235-faithful.** Spins cost DIAMONDS (`SlotAutoData`
  ID 1 = 100 diamonds, auto tiers 2/3/4 buy RollNum rolls; `MONEY_TYPE`
  0=CASH,1=INGOT,2=DIAMOND). Each roll lands on a `SlotData` row whose
  `ShowRewardID` resolves to real `ShowRewardData` items, granted immediately
  and replayed via `ret_spin_slot(634)` `slot_items` map (uuid -> {uuid, ID,
  items}). Free spins bank in `slot_free_spins` (cover tier-1 rolls).
  `ret_slot_sum_reward(635)` pays the pity bonus every `SumMaxLimit` (10)
  spins. `request_slot_info`/`spin_slot`/`request_slot_sum_reward`/
  `request_slot_reward(249)` are answered by PUSH ONLY — the client's
  NetReceiver registers ret classes for 633/634/635 only, so echoing the
  request tag is dropped/undecodable (249 is fire-and-forget, never reply).
  `tools/extract_data_tables.py` now extracts `SlotData` + `WildBossData`.
- **`request_update_storagepack(139)` -> `ret_request_update_storagepack(550)`
  push** (gameitems map keyed by indexId; storage rows keyed by item_id). The
  client has no response class at 139, so the old echo left the storage panel
  empty. Dead `s.respond` echoes removed from the push-answered
  `h_req_level_reward` / `h_request_retrieve_info` / `h_request_sign_*`.
- **Live server relaunched (isolated DB + fresh tunnel).** The old free-pinggy
  tunnel had expired AND the ingress ssh process was stopped -> the phone froze
  on the first screen. Re-ran `tools/publish_server.sh` (probes reachable
  pinggy ingress IPs, patches `tools/frida/atg_redirect.js`). Current endpoint:
  `194.213.18.204:35325` (verify from the phone; sandbox egress can refuse
  some ingress IPs). The live server runs with `ATG_DB_PATH=/tmp/atg_live.db`
  and the current code; visitor->verfiy->login->create->pick->enter_map->
  map_ready all verified through the public tunnel.
- Full suite: 228 passed. Mono sim slot scenario: 37 steps, PASSED=53 FAILURES=0.

## Latest changes (2026-12-10 evening, one-way ret_* reply model — full suite green 210 passed)

- **One-way request tags (in `protocol.py` `RESPONSE_ALIASES`) are answered
  ONLY by their `ret_*/sync_*` PUSH, never an echoed session frame** — the v235
  client has no `response` class for them and drops echoes. `Session.respond`
  on an aliased msg DEFERS the body: `session.run` flushes it after dispatch
  only if (a) the handler didn't push that ret this cycle (no double-send —
  `RET_BUY_GUILD_GOODS` was emitting a blank ret ahead of the real one), (b)
  field 0 of the deferred body is type-compatible with the ret's field-0 spec
  (int errno is never templated onto an object/array-first ret — that would
  desync sproto), and (c) the body is non-empty. Empty acks emit nothing.
- **Handlers must reply via `s.push(RET_..., ...)`** on both success AND error
  paths; `s.respond(msg, ...)` on aliased tags is only an error-state fall-back.
  Guild create/join/donate/shop/skill/star, guild battle/city/map, pvp
  tower/slot/spin, wild, title/daily-active/activity/vip/dance/invest/retrieve/
  sign, shop, line-state handlers now emit schema-exact ret frames.
- **Test harness** `tests/test_e2e.py` `Client.rpc()` race-resolves aliases
  (`next_push(P.RESPONSE_ALIASES[tag])`) so one-way request tests drive the
  real reply. Full suite: `python3 -m pytest tests/` → 210 passed, 9 skipped.

## Latest changes (2026-12-10, M19 time-activity bar fight)

- **Bar-fight time activity wired end-to-end.** `activity_info` (type 4)
  now includes the `TimerActivityData` row "1" ("Battle Event", EventType 1).
  The window maps to the 20:30 UTC slot; per player the row renders
  State 0 (countdown) → 1 (sign-up open) → 2 (fight open). `sign_bar_fight
  (282)` enrolls (persisted via `progress` key `bf_sign_1` = day, daily),
  `enter_bar_fight (207)` starts the bar brawl reusing the survive wave
  machinery (`NPC_CREATE` + `COUNT_DOWN`, kills via
  `single_copy_scene_npc_die`, run ends client-side via `leave_copy_scene` —
  there is NO `bar_fight_finish` tag in the protocol). The client sends
  enter only while State==2; the server gates the same way. `request_bar_fight
  (206)` is registered-but-never-sent and `bar_fight_notify (659)` is a
  server push (pop tip) the server never emits.
- New specs in `protocol.py` (206/207/282/659), dispatch + handlers in
  `handlers_welfare.py` (`h_sign_bar_fight`, `h_enter_bar_fight`),
  `economy.BAR_FIGHT` config. Tests: `test_sign_and_enter_bar_fight`
  (deterministic window via monkeypatch), `test_activity_info_panel` now
  expects 5 rows. Coverage: handlers **210**, req specs **173**, resp specs
  **163**, unhandled (<500) **15**. Full suite **193 passed, 9 skipped**.

## Latest changes (2026-12-10, M18 welfare/minigame handlers)

- **Wired 5 more unhandled client->server tags (22 -> 17).**
  - `copy_swipe_out(232)`: daily-copy wipe button — rejects uncleared copies
    (`{0:3}`), grants the same payout as a manual clear, then PUSHES
    `sync_copyscenes_info(555)` (regenerated per-copy list) so the client
    closes its 232 wait box; no response class exists, the grant rides
    `SHOW_REWARD_ITEMS_TIPS` + backpack sync.
  - `use_skill_buff(209)`: parses `{0: List<buff>}` where each element is
    `{id(serverId), effinfoId}` and records the application. Buffs are
    rendered client-side; there is no relay push tag, so no broadcast.
  - `car_chase_result(193)`: persists `car_chase_best` (best time) from
    `{state, param1=time, param2=text}`; losses never override.
  - `watch_video_info(452)`: credits 5 diamonds/ad up to a 20/day cap via
    `progress` keys `ad_day`/`ad_watched` (no VideoData table ships in the
    APK; payout is a documented server assumption).
  - `buy_big_pack(272)`: purchases a REAL `DailyBuyData` row (`economy.big_pack`)
    for `Value` diamonds, once per calendar-day key `big_pack_<id>_day`;
    ItemID 1001/1002 map to cash/ingot currency, the rest to bag items.
- New constants/specs in `server/protocol.py` (tags 193/209/232/272/452),
  dispatch entries in `handlers.py`, handlers in `handlers_pvp.py`.
  `tools/audit_protocol_coverage.py`: handlers **208**, request specs **170**,
  response specs **159**, unhandled (<500) **17**. `check_protocol_specs.py`
  still 0 issues. Full suite **192 passed, 9 skipped**.

## Latest changes (2026-12-10, mission-dialog session)

- **Mission dialogs / surveys DONE & committed (M16).**
  `update_misison_parm(178)` + `update_misison_complete(182)` are
  **fire-and-forget** (no response class in the decompiled client;
  `DialogMissionUIRoot.DialogUILogic.OnClickOkBtn`/`OnClickCompleteBtn` +
  `SurveyItemManager.FinishSurveyItem` + `StoryDialogRootLogic` call sites).
  `h_update_misison_parm` bumps `missions.progress` by one sub-step per OK
  (paramValue), flipping state to 1 only once the `MissionData` count is
  met, then pushes `sync_mission`; `h_update_misison_complete` completes a
  mission ONLY when state 1 & progress >= count, then reuses
  `_grant_mission_rewards` (gold/diamond/items + `show_reward_items_tips`
  push + backpack sync) and auto-accepts the chain's `next` mission.
  Unknown/incomplete missions are logged + ignored (server authoritative).
- **Mission ids are STRINGS on the wire.** Both new request specs
  (`UPDATE_MISISON_PARM: {0:"s",1:"i",2:"i"}`, `UPDATE_MISISON_COMPLETE:
  {0:"s"}`) plus the existing `ACCEPT/COMPLETE/ABANDON_MISSION`
  (`{0:"s",...}`) read the mission id as a string; handlers coerce with
  `_int`. Tests in `tests/test_mission_dialog.py` (5).
- **`gather_team(177)` closed as DEAD protocol.** `Protocol.cs` registers
  the tag + an EMPTY `SprotoType.gather_team.request` but **no call site
  anywhere** (`strings Assembly-CSharp.dll` finds it only as metadata). The
  server registers `GATHER_TEAM: {}` so a stray frame decodes and is logged;
  no behavior is guessed. Documented in FEATURE_COVERAGE.md.
- **`ask_pickup_item(119)` also closed as DEAD.** Same evidence: request
  class `{serverId long}`, only occurrences = Protocol.cs + SprotoType file,
  no `Send<Protocol.ask_pickup_item>` call site. Loot is fully client-side
  (server pushes `drop_item_info(527)` on NPC death and grants the item to
  the bag; `ObjDropItem` auto-picks it up). Spec `ASK_PICKUP_ITEM: {0:"i"}`
  registered so a stray frame decodes; documented in FEATURE_COVERAGE.md.
- **Spec placement gotcha:** fire-and-forget request tags (178/182/119) have
  NO client response class — their FIELD layouts belong in `REQUEST_SPECS`
  (server decode), never in `RESPONSE_SPECS` (server replies). They were
  initially dropped into RESPONSE_SPECS by mistake; moved to REQUEST_SPECS.
- Coverage: unhandled client→server request tags now **23**
  (`tools/audit_protocol_coverage.py`). Full suite **187 passed, 9 skipped**.

## Latest changes (2026-12-10, mount customization session)

- **Mount colors / car UI rewired (M15).** The car UI (`PlayerCarRootLogic`)
  treats `request_mount_info(235)`, `mount_equip(236)` and
  `mount_use_color(241)` as **wait-box + ret-PUSH** flows — it NEVER waits on a
  session reply. Tag keys (from `analysis/Protocol.cs`): 235/236/241 + ret
  pushes `ret_mount_info(630)`, `ret_mount_equip(631)` (body `{mount_info,
  ID}`), `ret_mount_use_color(632)` (body `{mount_info, mountId, colorId}`);
  `change_mount_state(267)` (body `{ID}`) is fire-and-forget. So
  `h_request_mount_info`/`h_mount_equip`/`h_mount_use_color` push instead of
  respond; the wait box closes on the push (`WaitResponseUIRootLogic`).
- **`mount` object matches `SprotoType.mount`**: `{ID(0) s, state(1) i,
  colors(2) map<string,color>, select(3) s}`, where state 0 unowned /
  1 owned / 2 riding; `color` = `{ID(0) s, state(1) i}`. The colors map and
  the mount_info map use the total-prefixed object-array stream the client's
  `read_map` consumes. `encode_mount`/`encode_color` in `server/protocol.py`.
- **Persistence**: new `characters.car_colors` TEXT column
  (`{"<car_id>": {"owned": [...], "select": "..."}}`); `db.get_car_colors`/
  `set_car_colors`. `MountData.DefaultColorId` is always owned. Buying an
  unowned color charges `ColorData.PriceType/PriceCost`:
  `CURRENCY_BY_PRICE_TYPE` = {1: INGOT (db gold2), 2: DIAMOND (db diamond)}
  — verify with the table, some types map to cash. Handler must re-read the
  character row (`db.get_character`) because `_require_char` returns the
  cached pick-time snapshot without `car_id`.
- MountData (28 cars, ColorStr `#`-list, DefColor, PriceType/Price), ColorData
  (28 rows, PriceType 1=CASH, costs 499/1299/4999/9999) added to the
  `GAME_TABLES` whitelist in `tools/extract_data_tables.py`; helpers
  `economy.mount_data`/`mount_color_ids`/`color_data`, `CURRENCY_BY_PRICE_TYPE`.
  `request_mount_info` now serves the live `car_id`/`using_car` (the old
  `encode_mount_info` three-int shape is GONE).

## Latest changes (2026-12-10, PvP / rank continuation session)

- **In-world PvP (tag 128 `local_character_attack`) DONE & committed**
  (`483df08`..`823fc90`). The client reports hits on other players from
  `SkillLogic`/`ObjPlayerCar`/`SustainedRangeObj` as `{characterId(0) i,
  damage(1) i, effinfoId(2) s}`. Server gates by
  `CampTool.ISPlayerCanAttack`: pk_mode 1 attacks anyone, pk_mode 2 any
  non-guild-mate, peace/team never pass. On a valid hit the server applies
  the damage to the target's HP, pushes the authoritative
  `aoi_update_attribute` (hp + pkMode) to the target + onlookers, broadcasts
  the `accept_damge` board, and on lethal damage fires
  `notice_relife_player` (hp floors at 0; the DB clamps via `set_hp`).
- **PK mode (tag 226 `request_change_pk_mode`) DONE & committed.** Persists
  `characters.pk_mode` (0 peace / 1 all / 2 guild / 3 team, clamped via ALTER
  migration) and repaints with `aoi_update_attribute.attribute_other.pkMode`
  (tag 16). All three spawn paths (character_pick / map_ready reconnect /
  enter_map) seed `pk_mode` from DB.
- **Leaderboard (tag 191 `request_top_rank_list` -> 598
  `ret_top_rank_list`) DONE & committed.** `sort_item` =
  {id,score,name,profession,sortType(string)}; ranks FIGHT (combat value),
  LEVEL (level) and GUILD (member count) from real DB state; boards without
  server-side metrics (ladder/car/sex/cash/tower) return an empty obj-array
  and the client renders no rows.
- **Quick-use potion (tag 185 `change_potion`) DONE & committed.** The
  selection persists into `characters.potion_index` and rides the spawn blob
  as `character.potionIndex` (tag 12) so it survives reconnects.
  `h_enter_map` now re-reads the character row from DB at spawn instead of
  using the login-time `picked_character` snapshot (that staleness silently
  dropped fresh pk_mode/potion_index/pos).
- **Session wiring conventions:** PvP hits and the leaderboard reply are
  decoded by the client via the `request` class where tagged as pushes; the
  rank reply is a same-tag `SetResponse` RPC (`ret_top_rank_list.request`).
  `change_potion` is fire-and-forget (no response class).
- **Coverage numbers regenerated** (`python3 tools/audit_protocol_coverage.py`):
  client=409 tags, server handlers=195, request specs=156, response
  specs=150; unhandled request tags (<500) dropped from 50 to 30 (the audit
  only flags tags that a visible request class defines). Full suite: **173
  passed, 9 skipped** (sim_client needs mono). `pytest.ini` pins
  `asyncio_default_fixture_loop_scope = fixture-scope` to silence the
  pytest-asyncio 1.x deprecation.

**Milestone 7 (2026-12-09) is DONE**: protocol specs audited against the
decompiled SprotoType classes (`tools/check_protocol_specs.py`, 0 issues),
wire-type mismatches fixed, dead code removed, README + CHANGELOG rewritten.
See [`CHANGELOG.md`](CHANGELOG.md) for the audit summary.

**2026-12-10 (latest): inherit system + FULL client-tag handler coverage.**
Every client→server request tag in the v235 protocol table now has a handler:
- `attribute_inhert`(302)/`weapon_inhert`(305) implemented (the inherit
  attribute-transplant system; `equip_inhert`(184) was pre-existing).
  `game_data.inherit_price()` replicates `GameItem.GetInhertPrice` (QualityData
  EquipInherit/WeaponInherit); attr-slot check runs BEFORE the gold check
  (state 2 = bad slot, 3 = no gold). Tests: `tests/test_inhert_attrs.py`.
- `enter_empty_scene`(451) implemented (`h_enter_empty_scene`, map switch like
  `enter_new_map`, validated against the real `MapInfoData` id set via
  `game_data.map_ids()`). Source: `ActivityPoint.cs` SHOP_GATE interiors.
- The other leftovers (`real_pvp_register`138, `open_multi_tower_reward`283,
  `request_guild_reward`196, `equip_inlay`304, `enter_single_exp_scene`276,
  `use_dance_sound_box`314) have a protocol table entry but NO decompiled call
  site in v235 — bound to `h_noop` (empty ack) + REQUEST_SPECS so an errant
  send can never drop the session. `ask_confirm`(601) stays unhandled: it is a
  server→client push we never emit.
- `tools/audit_protocol_coverage.py` also prints the no-body/no-handler tag
  list (12, all server→client pushes). Audit: 0 missing, suite 208 passed.

**New agent? Start with [`SETUP.md`](SETUP.md)** for the run + device-connect
quickstart, then read this file for the full protocol/RE notes.

## Latest changes (2026-12-11, M14 verified via ORIGINAL client)

- **ROOT-CAUSE FIX**: the M14 session-registry edit to `server/main.py`
  accidentally nested the `advertise_ip`/`_session_counter` init lines
  **inside `unregister_session`** instead of `__init__` (they were at 8-space
  indent under the method def, so `__init__` ended at `Handlers(self)`).
  Result: `next_session()` raised AttributeError on EVERY `verfiy`, the
  handler died, the client saw "no response" — this was the *real* cause of
  the intermittent sim-harness verfiy timeouts, not an env race. Fixed
  (init lines dedented back into `__init__`); full suite **170 passed**,
  sim scenarios all green (team 34/0, consign 36/0, guild 49/0, signin 36/0,
  dance 39/0) against the ORIGINAL client, `check_protocol_specs` 0 issues.
- **Lesson**: when editing `server/main.py`, verify `GameServer.__init__` is
  not silently truncated by a nested `def` swallowing the tail of the method
  (the file_editor insert put the two new methods mid-init). A quick
  `GameServer(...)._session_counter` probe catches it.

## Latest changes (2026-12-10, M14 team/multi-copy WIP — see README "Next steps")

- **Team system handlers live in `server/handlers_team.py`** (TeamHandlersMixin,
  wired into `Handlers` in `server/handlers.py`; tags in `server/protocol.py`).
  `server/db.py` gained the `teams`, `team_members` (capacity 4),
  `team_applies`, `team_copy_sessions`, `team_copy_acks` tables + queries.
  Ephemeral registries (team_invites, team_pool, solo_pool,
  team_copy_sessions) + a **live-session registry** (`self.sessions`,
  `register_session`/`unregister_session`) were added to `GameServer` in
  `server/main.py`.
- **Session registry matters**: team pushes must reach a member who picked a
  character but is still loading (no `WorldPlayer` in `world.maps` yet);
  `_push_to_char` falls back to `server.sessions`. Without it the Mono
  harness (which never sends `map_ready`) silently dropped every team push.
- **Team flow semantics (client `Team.cs`/`CreateTeamRootLogic`/
  `TeamUIRootNewLogic.cs`)**: all team RPCs are fire-and-forget `Send<T>`
  (no response expected — the harness scenarios use `"mode":"fb"`);
  `isVerfiy==0` means "requires leader approval", so a direct join
  (`req_join_team{isapply:false}`) becomes an APPLICATION when the team is
  verification-locked. `update_team` push with NO `team` field clears the
  client's team (leave/kick/disband).
- **`tests/test_team.py`** e2e: create/reconfig/join, verify-apply flow,
  invite, kick/leave/disband, search + req_other_team, multi-copy confirm
  (every member gets `ask_confirm_multi_copy_scene` → on all-ready,
  `_start_team_copy` reuses the solo wave-spawn machinery and pushes
  `count_down`), matchmaking pushes. All 7 pass; full suite ~170 pass.
- **`tools/sim_client/scenarios/team.json`** drives the ORIGINAL client
  through create/reconfig/search/leave; the 574 search decodes as
  `{teams=<dict 0>}` because the leader searching excludes their OWN team
  (correct). The harness now prints a decoded-push dump at scenario end.
- **OPEN (next session)**: after reinstalling `mono-complete` in the sandbox
  (provides `mcs`+`monodis` for `tools/sim_client/build.sh`), every sim
  scenario intermittently fails the `verfiy` RPC ("no response within 10s") —
  likely a startup race in `run_sim_client.py`, NOT a payload bug. See README
  "Next steps".

## Milestone 12 (2026-12-10) — guild star chart + guild skills done

- **GuildSkillData was extracted but EMPTY.** The raw `Data.bundle` text asset
  has 70 real rows across 7 skill types (0-6) × 10 levels; the generic parser
  dropped them because the table carries a Chinese-label header + type row
  above the English header (row index 2), has NO `ID` column, and is keyed by
  `GuildSkillType`/`SkillLevel`. `tools/extract_data_tables.py` now routes it
  through `_build_named_rows(..., require_id=False)` via `_build_guild_skill`.
- **`guild_star(293)` / `guild_skill(212)` / `guild_skill_level(151)` /
  `update_guild_star(294)` implemented.** `req_guild_skill` pushes
  `ret_req_guild_skill(609)` {0: map<guild_skill>{skillType,level}} for all 7
  types; `guild_skill_level` spends `SkillCost` CASH + CONTRIBUTION and pushes
  `ret_guild_skill_level(564)` {state,guildSkillType,contribute,level}, capped
  at the guild level (`LevelLimit` row + the client's guild-level block).
  `req_guild_star` pushes `ret_guild_star(671)` with the full 102-star chart;
  `update_guild_star` validates the star is the FIRST inactive one (the client
  only offers that), the guild level is `>= UnlockLevel`, spends the row's
  Cost1/Cost2 (contribute 1004 + gold 1001), and pushes `ret_update_guild_star`
  (672). **`ret_update_guild_star` has NO state field** — tag 0 is the whole
  star map, so failure pushes are EMPTY (an int would be read as a map length
  → client desync); the response session carries the state int instead.
- **DB:** `guild_skill(guild_id, skill_type, level)` +
  `guild_star(guild_id, star_id, state)` tables; db helpers
  `get_guild_skill/set_guild_skill`, `get_guild_star_states/set_guild_star_state`.
- **Latent bug fixed:** `_push_guild_info` crashed (`row["id"]` IndexError)
  when passed a `guild_members` row (has `char_id`, not `id`) — this happens
  every time the guild-info broadcast to other online members fires (donate,
  star unlock). It now accepts either row shape.
- **`guild_invite(247)` implemented** — the "invite" option on another
  player's popup menu now works: any guild member can invite a guildless
  online player; the server pushes `guild_invite_accept(639)` `{name,
  guildId, guildName}` to the target, who accepts via the normal
  `guild_join`. Already-guilded / unknown targets get a state ack.
- Tests: `tests/test_guild_economy.py` +3 (skill list/level, star chart/
  upgrade, invite); full suite 154 passed (~83 s).

## Milestone 11 (2026-12-10) — guild economy done: shop, donate, contribution, logs

- **Guild shop via dedicated RPCs (client-real push pattern).**
  `req_open_guild_shop(171)` → **push** `ret_open_guild_shop(582)`
  `{0:3, 1: oa shop_item list}` and `req_buy_guild_goods(172)` → push
  `ret_buy_guild_goods(583)` `{0:itemId s, 1:buyCount, 2:cost, 3:leftNum}`.
  KEY PROTOCOL FACT: the client binds the request classes 171/172 to THEIR OWN
  response class only; the shop catalog and buy result reach the UI through the
  NetReceiver handlers registered for ret 582/583. So `h_req_open_guild_shop`
  must `s.push(P.RET_OPEN_GUILD_SHOP, ...)` (+ empty `s.respond`), the same
  push+empty-respond pattern as `h_req_guild_member_info`; a plain session
  response only ever delivered a body no client class could decode.
- **`encode_shop_item` = REAL `SprotoType.shop_item`**: ID(0 s) ItemID(1 s)
  Quality(2) PriceType(3) Price(4) Limit(5) curNum(6) Discount(7) Class(8).
  `GUILD_SHOP` is rebuilt from the real `ShopData` rows (`Shop == 3`, 12
  goods): 40002-40008 = diamond exp-packs (PriceType 2, `MinLevel`-gated),
  40001/40015-40018 = contribution goods (PriceType 3, ItemData 1004).
  `CURRENCY_BY_PRICE_TYPE` maps client MONEY_TYPE ids (0 cash, 2 diamond,
  3 contribute); `ask_shop_list(143)`/`buy_shop_item` with type 3 serves the
  same catalog (SHOPS[3]).
- **`guild_donate(175)` → push `ret_guild_donate(585)`**
  `{0:state,1:id,2:contribute,3:all_contribute,4:level,5:exp}`. Options from
  `GuildDonateData` (ID 1 = 200k cash +60 contrib +600 exp; 2 = 200 gold;
  3 = 50 diamond; `DonateCount`=10/day each). State codes: 0 ok / 1 no guild
  or candidate job / 2 unknown option / 3 daily cap / 4 insufficient currency.
  Daily usage tracked in the new `guild_donate (guild_id, day YYYYMMDD,
  donate_id, count)` table. `characters.contribute` = spendable contribution
  (ItemData 1004); also per-member `guild_members.contribute`/`all_contribute`
  and `guilds.exp`/`all_contribute` (guild level thresholds =
  `GuildLevelData`, cumulative `GuildExp`).
- **`guild_log(174)` → push `ret_guild_log(584)`** `{0: sa}` — the guild's
  entry list (create/join/leave/kick/approve/donate), newest last,
  `db.list_guild_log` limit 20.
- **`req_guild_member_info(170)` → push 581** full rows: guildId(0)
  characterId(1) name(2) vip(3) profession(4) level(5) contribute(6)
  lastLogout(7) state(8) job(9) combValue(10) all_contribute(11) battle(12).
- `_guild_blob(g, job)` fixed for `sqlite3.Row` (index/`g["notice"]` access —
  rows have no `.get`). `RESPONSE_ALIASES` gained 171→582, 172→583 so the test
  client decodes the ret bodies. Tests: `tests/test_guild_economy.py` (4)
  + guild-economy section in `tests/test_game_systems.py`; full suite 151 pass
  (~80 s). Guild-shop buy also deducts `guild_members.contribute` (contribution
  currency) and syncs the backpack.

## Latest changes (2026-12-10, guild active interactions live on the REAL client)

- **Guild active interactions (Milestone 10) done/committed.** The guild
  activity panes (M9) opened, but the *active* buttons behind them were
  `h_info_burst` stubs: `open_guild_boss(233)`, `enter_guild_boss_scene(194)`,
  `enter_domin_pk_scene(311)`, `require_domin_rewards(312)`,
  `update_guild_dance_time(315)`, `enter_guild_city_scene(322)`. All now have
  real handlers in `server/handlers_guild_battle.py`:
  - `open_guild_boss(233)→ret_open_guild_boss(628)`: `{ok, guild_boss}` from
    `GuildBossData` by id (`ok=false` for unknown).
  - `enter_guild_boss_scene(194)`: spawns the boss's real `BossID` NpcData
    mob (economy `NPC_KINDS` now carries bosses 900101-900107) + countdown.
  - `enter_domin_pk_scene(311)`: spawns the building's `NpcData` guard +
    countdown.
  - `require_domin_rewards(312)` `{id,index,cost}`: the SERVER owns the
    dominium resource math — `dominium.res_timeN` accrues `SpeedN`/s capped at
    `TotalN`; collecting grants `PriceTypeN` currency (or a `cost` buy-out of
    the remaining cap at `ceil(remaining*PriceN/10000)`), resets the timer,
    broadcasts `ret_domin_info(684)`. Currency ids: **1001=cash(gold),
    1002=ingot, 1003=diamond** (`game_data.currency_item_currency`; economy
    `CURRENCY_CASH/GOLD=1, INGOT=3, DIAMOND=2`). On a fresh DB no building is
    owned, so 312 is a quiet no-op.
  - `update_guild_dance_time(315)` acked (client-local dance timer).
  - `enter_guild_city_scene(322)` now runs the **city-capture fight** (was an
    acked no-op, and nothing ever GRANTED a `guild_capture` node so the
    320/690 claim loop was unreachable). Unowned nodes list state 1 (the
    `GuildCityItemLogic.UpdateInfo` ENTER-button key; owned = state 2);
    entering spawns the node's real `GuildCaptureData.NpcID` guard
    (`economy.npc_kind_for_row` registers the kind) + `DurationTime`
    countdown + battle board; killing the guard gives the node to the
    killer's guild (require_state 1) and broadcasts the refreshed 689.
    Original event-window gating + end-of-window `Rank1..5` drops are not
    replicated. Tests: `test_guild_city_capture_*` in
    `tests/test_guild_battle.py`, node-state asserts in
    `tests/test_guild_city.py`, Mono scenario
    `tools/sim_client/scenarios/guild_city_capture.json`.
  - **Sim-verified**: `tools/sim_client/scenarios/guild.json` now drives the
    ORIGINAL `Assembly-CSharp.dll` through 233/194/311/312 — **49 PASS, 0
    FAIL**. Full suite 147 passed (~76 s). Protocol spec audit: 0 issues.
    New tests: `tests/test_guild_actions.py`.
  - Boss NPC criticals: `NPC_KINDS` keys **have no gameplay layer** (the world
    never spawns them) but the npcdataid must be a real `NpcData` row or the
    client null-crashes. Guard-spawn reuses the world's NpcData lookup so any
    building maps to its real guard. `_spawn_guard_npc` reuses the existing
    `world.create_npc` path (counter/guid). NOTE: `npcs` cleanup on disconnect
    is not yet wired (see TODO in handlers).

- **Weekly + monthly sign-in implemented against the REAL tables and verified
  in the sim harness (original Assembly-CSharp.dll under Mono).** The sign
  panels were second-class: `request_sign_week_info(253)` /
  `request_sign_30_day_info(252)` went to `h_info_burst` (empty reply, no
  push), so the wait box the client opens (`WaitResponseUIRootLogic.OpenWaitBox
  (255/254)`) never closed and the panels never refreshed. Now:
  - `tools/extract_data_tables.py` parses `SignInWeekData` (7 rows: per-day
    XD/QJ/NQS profession columns + ItemID2..5) and `SignInMonthData` (31 rows:
    ItemID/ItemCount/PriceType/PriceCost — the replenish price). Header
    detection now scores candidate rows on unicode-char density (those CSVs
    have a `*,Day,...` header).
  - `server/game_data.py`: `week_sign_rewards(profession, day)` (day = XD/QJ/NQS
    ItemID1 + ItemID2..5, mirroring `SignWeekRootLogic.CalshowDayList`),
    `month_sign_rewards(day)`, `month_replenish_price(day)`.
  - `server/handlers.py`: `h_request_sign_week_info` pushes
    `ret_request_sign_week_info(641)` `{cur_sign, cur_sign_state, complete}`
    and ACKs; sign RPCs grant the REAL day rewards (currency items via
    balances, else backpack), reply `{0:0, 1:day}`, then push
    `show_reward_items_tips(638)` with the granted items AND
    `ret_sign_week(643)`/`ret_sign_30_day(642)` `{cur_sign, cur_sign_state}`
    (closes the client wait box + refreshes panel + pops the reward UI).
    Same-day/idempotent/complete handled (reply 0/1/2). Week bucket =
    epoch-day//7; month bucket = `year*100+month` with `count` = days in the
    calendar month (replenish fields left at 0/false; SignInMonthData
    PriceType/PriceCost still unused by any RPC — the client never sends a
    replenish request).
  - `server/protocol.py`: `RET_SIGN_WEEK {0:i,1:b}` (client class fields:
    cur_sign int, cur_sign_state BOOL), `RET_SIGN_30_DAY {0:i,1:i,2:i,3:b,4:b,
    5:i,6:s}` (`replenish`/`sys_sign`, `replenish_sign_state`, `count`, `str`),
    and the 641/640 info classes. Signature note: `RESPONSE_ALIASES` no longer
    maps SIGN_WEEK/SIGN_30_DAY -> the ret_sign_* classes — the ack's field-1
    is an INT day while the push's field-1 is a BOOL sign-state; aliasing
    misdecoded the ack in test clients.
  - `tools/sim_client/src/ScenarioRunner.cs` `DoWaitPushes` now CONSUMES a
    matched push (per tag) so a second `show_reward_items_tips` in one scenario
    matches its own push instead of the first of the session.
  - `tools/sim_client/scenarios/signin.json` drives the full original-client
    flow: sign_week -> decode 638 (items.Count 5 = day-1 XD reward set) + 643
    (cur_sign 1, state False); request_sign_week_info -> 641; sign_30_day ->
    638 (items.Count 1 = 1002x20) + 642; request_sign_30_day_info -> 640.
    **All steps PASS under the original client.**
  - `tests/test_game_systems.py::test_sign_in_rewards` now asserts the real
    tables (gold +10000, backpack 9011/3001, ingot +20), tip pushes decode,
    second-same-day refusal, and the 641/640 state pushes. Full suite: **135
    passed** (~66 s); `tools/check_protocol_specs.py` 0 issues.

## Latest changes (2026-12-10, level-reward welfare flow)

- **Welfare "earn at level" implemented end-to-end.** The panel is driven by
  the `ret_level_reward(674)` push: an array of `level_reward` blobs
  `{ID(string), state(int)}` (wire = `0:oa`). Bits 0..2 = the three line
  rewards (TargetLevel1..3), bit 3 = the big reward.
  `h_receive_level_reward(297)` grants from the REAL `LevelRewardData` /
  `ShowRewardData` rows: per-line reward 700001/2/3 maps to XD/QJ/NQS ShowReward
  (e.g. XD line0 = 1001 cash x20000 + 3001 mat x20 + 10003 chest x1); a paid
  line (GetType3, PriceType3=2) deducts diamonds; the big reward requires
  `state&7==7` + level>=TargetLevel and grants `RewardItem`(1003 diamonds) x
  `RewardNum`. It then re-pushes `get_level_reward(675)`
  (`{0: state map, 1: granted items}`). **The client has NO rpc response
  handler for 297** — the server intentionally sends none; the 675 push closes
  the wait box (`get_level_reward_handler.CloseBox()` +
  `welfareData.SyncLevelReward` + `AddRewards`). State persists per character
  in `progress.level_reward_<id>`.
- **Obsolete `LevelPackageData` still honored.** v1.19 marks it 废弃了的数据表 but
  the client still reads it: `request_level_pack(256)` →
  `ret_request_level_pack(644)` (`level_pack` `{ID, state}` 0 locked / 1 at
  target / 2 claimed, persisted in `progress`); `require_level_reward(262)`
  claims it. Paid tiers recorded but not billed (obsolete table).
- Protocol additions: `REQUEST_LEVEL_PACK=256`, `REQUIRE_LEVEL_REWARD=262`,
  `REQ_LEVEL_REWARD=296`, `RECEIVE_LEVEL_REWARD=297`,
  `RET_REQUEST_LEVEL_PACK=644`, `RET_LEVEL_REWARD=674`, plus `get_level_reward`
  (675) as a server-initiative push reply shape `{0:oa,1:oa}`.
- **Extraction**: `_build_level_package()` emits the 7 real LevelPackageData
  rows into game_tables.json (ItemID1 = LvTarget reward e.g. 1003 x100,
  PriceType3/PriceNum3 paid line).
- Tests: `tests/test_level_reward.py` (7 tests); full suite **124 passed**.

## Latest changes (2026-12-10, equip enhance/inherit EXP curve)

- **`equip_enhance(167)` implemented.** The reachable upgrade (强化, EnhanceUIRootLogic) flow:
  request `{indexId(0)}` = one level (OnClickUpLevelBtn sends no level) or `{indexId, level}`
  = batch/all (OnClickAllLevelBtn). Costs are `EquipData.GetUpgradeExpValByLevel` (exp item
  **3001** "零散配件", one unit per exp) + `GetUpgradeMoneyByQualityAndLevel` (gold), both read
  from the real `EquipmentUpgradeData` rows now emitted by `tools/extract_data_tables.py`
  (`upgrade` key: 12 K-values + LevelupParameterK/B + MoneyParameterK1/B1 per part/Level).
  `server/game_data.py` adds `_upgrade_k`/`_upgrade_row`/`upgrade_exp_cost`/
  `upgrade_money_cost`/`upgrade_exp_for_levels`/`upgrade_money_for_levels`/
  `upgrade_levels_from_exp`. **v235 indexing quirk**: attribute-K uses
  `mCacheUpgradeDataList[itemLevel-1]` (Level==itemLevel) but EXP/money use
  `list[itemLevel]` (Level==itemLevel+1) — cost helpers look up Level+1.
  Enhance result is delivered via `update_item.gameitem.level` (client's update_item handler
  calls `SetEquipEnhanceLevel(subType, level)`; no response handler is registered for 167, so
  the server also acks `{0:0}` for tests). Level capped at character level. Gameitem `parm[0]`
  accumulates spent EXP. `main_player_create` field 14 (`equip_enhance` enhance_info per slot)
  is now patched from equipped items' levels.
- **`equip_inhert(184)` now uses the real EXP curve** (was a documented level-transfer
  simplification): `InhertUIRootLogic` does `GetUpgradeLevelByExp(levelUpItem.ItemLevel,
  levelDownItem.Parm[0])`; the fee is costCoinsN==1 gold per EXP consumed, target gains the
  curve's levels and inherits the source's EXP. Legacy/pre-EXP items imply EXP from their level.
- **Tests**: `tests/test_equip_enhance.py` (4 cases incl. cap + blocked paths),
  `tests/test_equip_inhert.py` updated for the curve; full suite 117 passed.

## Latest changes (2026-12-10, daily retrieve + client-side test harness)

- **Daily retrieve 找回 flow** (tags 278 `request_retrieve_info` / 279
  `request_retrieve` / 658 `ret_request_retrieve_info`): the server answers the
  empty 278 with the 658 `retrieve_info` map (state 1 = below `UnlockLevel`
  hidden, 2 = collected today, 0 = available) and buys on 279 `{ID:string,
  Type=PriceType2→1 ingot normal | PriceType1→2 diamond perfect}`; prices from
  the real `RetriveData` columns (`PriceCost/AddCost/MaxCost` pair), rewards
  via `AdaptData`/`ShowRewardData` per level (`GD.retrieve_items`). Exp item
  2001 → character exp, currency items → balances, others → backpack; a
  day-scoped ledger in `db.get/set_retrieve_state` gates one claim/day.
  The client CLOSES its wait box on the 658 re-push (there is no 279 reply),
  so `h_request_retrieve` always re-pushes 658 (+ 638 `show_reward_items_tips`
  on grant). Handlers: `h_request_retrieve_info`/`h_request_retrieve`
  (handlers.py ~337/343). Tests: `tests/test_retrieve.py` (5).
- **Three-currency wire**: `economy.CURRENCY_CASH/INGOT/DIAMOND` mirror
  `GameDefine.MONEY_TYPE` (ItemData 1001/1002/1003 → db `gold`/`gold2`/
  `diamond`); `_property_blob`/`encode_aoi_update_attribute` emit
  `{13:cash,14:ingot,15:diamond}`; `GD.currency_item_currency` maps 1002/1003
  to balances so reward items 1002/1003 land on the HUD.
- **Client-side sim harness ported from re-fatima/ATG-TT**
  (`tools/sim_client/`): builds against the ORIGINAL `Assembly-CSharp.dll`
  (run under Mono on x86_64) and drives the real client's own
  SocketAPI/NetLogic/SprotoType encode+decode against this server.
  `run_sim_client.py --scenario file` boots a fresh server and runs a JSON
  scenario through the original code; `scenarios/retrieve.json` tests the
  retrieve feature. Build needs `MAN` pointing at the APK's
  `assets/bin/Data/Managed`; skipped in pytest when `mono`/assemblies absent
  (`tests/test_sim_client.py`).
- **Full suite 129 passed (~43 s)** + 5 sim-client tests (skip without mono).

## Latest changes (2026-12-10, welfare/activity/VIP panels)

- **Activity info 225/619**: `request_activity_info` routed to a dedicated
  handler (`h_request_activity_info` in `server/handlers_welfare.py`);
  `RET_REQUEST_ACTIVITY_INFO` response spec is `{0:"oa"}` (object array, not
  `{0:"i",1:"i"}`). Rows come from `_activity_blobs` (`ACTIVITY_ROWS`) with
  real ids/types (30001/30002/1101/101 etc.) gated by the `_next_reset`
  24h/static-window times.
- **Daily active 261/649, daily buy 258/646, invest 257/645**: handlers +
  real tables (DailyActiveData/DailyActiveRewardData/DailyBuyData/InvestData).
  Task counts bump from real actions (`_bump_daily_active`: equip upgrade 8,
  refine 9, skill upgrade 10, rank PvP 7, tower 5, survive 18) wired into the
  existing handlers in handlers_pvp/wild/handlers.py. Total-condition rows
  (DAILY_ACTIVE_TYPE.TOTAL_* = 21/22/23) are skipped (no server-wide daily
  accumulation yet).
- **VIP / monthly card 299/678 + reward 300/679**: `require_vip_info` → push
  `ret_require_vip_info` carrying a NESTED `vip` object (`{0:"o"}` in
  RESPONSE_SPECS — was an int stub), field layout id/string(0), count(1),
  state(2) from `analysis/vip.cs`. Client decode verified by the ORIGINAL
  assembly sim (`tools/sim_client/scenarios/welfare.json`: `vip.id==1`,
  `vip.state==-1`). Claim (300/679) grants `MonthlyCardData` ItemID1..5 and
  pushes the updated card; purchase is platform-IAP (MonthlyCardData.ProductId)
  so the revival server cannot verify it — cards start unowned (-1) and the
  claim path is dormant until a card is activated.
- Sim welfare scenario now: PASSED=44 FAILURES=0 PUSHES=21 against the real
  Assembly-CSharp.dll. Full suite: 141 pytest pass; protocol audit 0 issues.

## Latest changes (2026-12-10, city dance panel)

- **City dance (227/623, 229, 228, 313/686) implemented + pytest/db-verified.**
  `request_dance_info(227) {type}` → push `ret_request_dance_info(623)`
  `{curUse, map<ID, dance_info{ID,enable,useType,endTime}>, type}` from the
  real `DanceData` table (10001 free / 10002 paid 500 gold). `use_dance(229)
  {id}` charges the paid dance (permanent purchase, `endTime` far-future so
  `IsSpecialDanceDataEnable` stays true) and pushes `start_participate_dance`
  (624) which the client handler turns into `MainPlayer.StartDance`; free
  dance is always `enable`. `pause_participate_dance(228)` clears `curUse`.
  `request_dance_state_info(313) {detail}` → `sync_dance_state_info(686)`
  `{state, open, map<uuid, dance_state_info>}` with the four CityDanceData
  event rows (uuid = row id, duration = DurationTime). Dance ledger is per
  character in `welfare.dance` (`{cur, special}`). Wire notes: 623/686 are
  CONSECUTIVE object streams (`sproto.encode_object_array`), not
  total-prefixed; `use_dance` reply is fire-and-forget ({0:2} when broke) —
  the client has no response class for 229/228.

## Latest changes (2026-12-10, guild activity panes)

- **Guild activity panes wired** (were `h_info_burst` stubs that left the
  client wait boxes open). `request_guild_map_info(319)→689` pushes one
  `guild_map_info` per real `GuildCaptureData` row (IDs 101-105);
  `request_domin_info(310)→684` pushes one `domin_info` per `DominData`
  building (rows 1-6); `request_guild_boss(195)→599` pushes the `guild_boss`
  map (7 `GuildBossData` rows, `state 1` while a row's daily window is open),
  the guild `level` and the city map; `request_guild_map_domine_top(318)→688`
  (CityDamageRoot lists, empty until a capture fight); `request_guild_map_
  reward(320)→690` grants the node's ShowRewardData and flips requireState.
  Node/buildings ownership persists in new `guild_capture` + `dominium`
  tables (handlers_guild_battle.py, db.py). `guild_battle_info` (599 field 1)
  is omitted until a guild enters the weekly war. Verified via the Mono sim
  (`tools/sim_client/scenarios/guild.json`) through the ORIGINAL
  Assembly-CSharp.dll: **39 PASS, 0 FAIL**; regression suite 144 passed.

## Latest changes (2026-12-10, M13 consign/auction house)

- **Consign / auction house (M13) shipped + tested.** Requests 186–190 ->
  ret pushes 593–597 (`CONSIGN_SALE_ITEM`, `CONSIGN_CANCEL_SALE`,
  `CONSIGN_ASK_MY_ITEMS`, `CONSIGN_ASK_ITEMS_INFO`, `CONSIGN_BUY_ITEM`).
  `consign_item` = `{id, characterId, itemId STRING, quality, stack, price,
  time, startTime}` pushed as a `map<long, consign_item>` (consecutive
  `u32 len + object` stream, keyed by each value's `id`). Selling takes the
  stack out of the backpack + charges the CASH `commisions` tier (1000/1500/
  2000 by the 12h/24h/48h slot); buying costs `DIAMOND * stack`, delivers
  `SYNC_BACKPACK_ITEM`, and credits the seller (live sellers get a refreshed
  `RET_CONSIGN_ASK_MY_ITEMS` so their client drops the sold row). Expiry = `(1
  << time_type) * 12h` auto-cancels at `ask_my_items`; filters
  (type/subType/quality/levelRange/profession) + page size 10 (client
  `PageCount`). `tests/test_consign.py` (7 cases), full suite 163 passed
  (incl. two Mono-sim scenarios: `tools/sim_client/scenarios/consign.json`
  for an empty market + all failure pushes, and a populated-market round-trip
  seeded via the Python harness where the ORIGINAL client decodes
  `consign_items.<id>.{itemId,stack,price,time,quality}` and buys with
  success==0 — DB confirms listing removed + stack/diamonds moved).
  Note: `read_map((consign_item v) => v.id)` is the EXACT client-side decode
  path for the ret pushes, keyed by each element's `id` (tag 0).
- **Known client-data caveat (documented):** the shipped `Data.bundle` has
  `ItemData.ConsignPrice` EMPTY for all 683 rows, so the vanilla sell-tab
  price buttons divide by zero on click (`ConsignSellLogic`). The buy/ask/
  cancel wire flows need no client data and work; a 235-resource `Data.bundle`
  may hydrate `ConsignPrice`.

## Latest changes (2026-12-11, friends/social sub-system + M14 fixed/verified)

- **Friends/social sub-system done & verified against the ORIGINAL client.**
  Friend UI works end-to-end: `add_friend`(124)→`ret_add_friend`(533),
  `notice_add_friend`(536), `approve_resverve_friend`(158)→`syn_friend_info`
  (538) both ways on agree / `be_deleted_friend`(537) to requester on refuse,
  `del_friend`(125)→`ret_del_friend`(535)+`be_deleted_friend`(537),
  `search_online_character_by_name`(160)→`ret_search_online_character_by_name`
  (571), `req_random_online_character_list`(159)→
  `ret_random_online_character_list`(570),
  `request_update_friend_useinfo`(126)→`ret_request_update_friend_useinfo`
  (534). **The enemy half uses the SAME tags with `type=1`:**
  `add_friend type=1` (HitOtherPLayerLogic "Add Enemy" / RebirthUIRootLogic
  "Add Foe") → `ret_add_friend` friendType 6; `del_friend type=1` (one-way)
  → `ret_del_friend`; `request_update_friend_useinfo type=1` → enemy list.
  Tests: `tests/test_friends.py` (8 cases incl. enemy add/list/delete + the
  removed-friend-id push), reshaped legacy
  `test_game_systems::test_friends_flow` / `test_world_entry::test_syn_friend_info_single_object`
  to the push model. Sim scenarios: `tools/sim_client/scenarios/friends.json`
  (30 PASS / 0 FAIL); a pre-seeded non-empty enemy list decodes cleanly in
  the genuine client (`friend_list=<dict 1>`, type 1).
- **Key finding — friend replies are PUSHES, not responses.**
  None of add_friend/del_friend/approve_resverve_friend/
  req_random_online_character_list/search_online_character_by_name/
  request_update_friend_useinfo register a client `SetResponse`; the client
  consumes the reply via the `ret_*`/`notice_*` tags registered as NetReceiver
  `AddHandler`s (decoded with the `request` class). So the server must
  `s.push(tag, body)` for those — responding inline (`s.respond`) silently
  drops the reply client-side (no session callback), and the friend list never
  updates. `ask_character_info`(142) IS the exception (real `SetResponse`).
  Check `SetResponse` in `analysis/Protocol.cs` before choosing respond-vs-push.
- **ENEMY entries carry the client's friendId↔timeInfo SWAP** — in
  `FriendInfo.AddFriend`/`FilterEnemy`, friendType 6 entries are stored as
  `friendId ← timeInfo_wire; timeInfo ← friendId_wire`, so on the wire
  `timeInfo` must hold the OTHER player's id and `friendId` the stored
  `time_info` (after the swap the entry is keyed by the enemy's id).
  `encode_friend_entry(..., friend_id=...)` exposes field 1 for this;
  `_friend_entry_from_row(row, 6)` applies the orientation automatically.
- **`del_friend` confirmation carries the REMOVED friend's id** —
  `ret_del_friend.characterId(0)` must be the target's id (the client's
  `ret_del_friend_handler` does `RemoveFriend(characterId)` so the deleted
  entry is dropped locally), while `be_deleted_friend` to the target carries
  the DELETER's id. Sending the deleter's own id would leave the deleted
  friend stuck in the requester's list.
- **`request_update_friend_useinfo` field 0 (`characterId`) is the
  REQUESTER's own id** (TeamInvite sets `PlayerData.MainPlayerServerId`) or 0
  (Social tab enemy list) — never a "which friend to refresh" filter. The
  handler returns the requester's full friend list (type 0) or enemy list
  (type 1).
- **Wire validation for non-empty `friend_info`:** a pre-seeded friendship
  (two `db.create_character` on one account + `db.add_friend` both ways, then
  `verfiy` straight into the seeded account) returns `friend_list=<dict 1>`
  and `syn_friend_info` 538 `friend=<friend_info>` — both decode cleanly in
  the genuine client, confirming the full friend_info blob
  (fields 0-11, `guildId` int / `guildName` string / name string) is right.
- **Fixture teardown hardened:** `tests/test_e2e.py` `server` fixture now
  bounds `wait_closed()` (3 s try/except) so a failing test that strands
  client sockets can't hang teardown and hide the traceback.

## Latest changes (2026-12-10, enemy-revenge warp + runtime ready)

- **`gather_other_player(321)` — enemy-revenge warp implemented.**
  `EnemyRevengeRootLogic.OnClickWarpBtn` requires `EnemyWarpToolItem` (5025)
  in the bag and sends `{characterid}`; `SprotoType.gather_other_player` has
  NO response class (fire-and-forget). `h_gather_other_player`
  (`handlers_pvp.py`) consumes one tool, resolves the target's map/pos
  (online `world.get_player_anywhere` else the DB row), validates the map
  against `MapInfoData` (`economy.map_info`; only maps the client can
  resolve are warpable), then teleports with a fresh `enter_map` +
  `main_player_create` push with `s.pending_world_player` set — the client's
  `map_ready` then re-joins the world at the new position (same pattern as
  `_begin_world_entry`). Note map 11 (`DSJ_GTA`) is `MapInfoData.Type=10`
  (TUTORIAL_CAR per `MAPTYPE`), NOT `BIG_WORLD`(1), so the client's own
  BigWorld gate rejects main-city targets; the real big-world zones are
  101-111. Tests: `tests/test_gather_other_player.py` (online-target warp +
  two denial cases). Coverage: unhandled request tags 30 → 25; suite 182
  passed.
- **`gather_team(177)` is a DEAD protocol — do not implement.** The client
  registers the tag + an empty `SprotoType.gather_team.request` but has NO
  response class and NO call site (the only `gather_team` bytes in
  `Assembly-CSharp.dll` are metadata; no `Send<gather_team>` caller exists).
  It is the team-equivalent of the revenge warp (summon the team), but the
  v235 client never invokes it. Spec registered `{}` so a stray frame
  decodes and logs instead of crashing. Next real feature candidates are
  the 25 unhandled request tags in `docs/PROTOCOL_COVERAGE.md`.

## Latest changes (2026-12-10, M17 rank-PvP ladder wire rework)

- **Rank-PvP ladder now matches the decompiled v235 client wire-for-wire.**
  `request_random_rank_pvp_opponent(133)` no longer replies on the session —
  it PUSHES `ret_request_random_rank_pvp_opponent(542)` = `{opponentNum,
  characters: List<character_look>, rankPos: List<int>}` (the "Change
  Person" picker; `RankPVPUIRootLogic.ResetOtherPlayer`). Opponents are real
  ladder peers by score proximity, padded to 3 with synthetic fillers.
  `W.encode_character_look(...)` builds each card (general/attribute/
  attribute_other/visual + zero-length equip/fashion/badge/enhance/skills
  map streams — do NOT reuse the full character blob; the picker card is thin).
- **`select_pk_character(135) is SERVED now** (`{characterId}`; REQUEST_SPECS
  `{0:"i"}`). The client's Fight button (wait box 135) picks a card; the
  server opens the battle vs that opponent and pushes the EMPTY
  `rank_pvp_start(547)` (`rank_pvp_start_handler` just calls
  `SceneManager.StartGame`, ignores the body).
- **`syn_rank_pvp_data(541)`** is pushed from `request_rank_pvp_data(210)`
  with the real 8-field schema `{combValue(0), times(1), rankPos(2),
  bestRankPos(3), rewards(4), preRankPos(5), winCount(6), winRewards(7)}`.
  `times` = `RANK_PVP["max_times"]` (10) − battles today (`pvp_day` /
  `pvp_day_battles` progress keys); `combValue` = the player's computed
  combat power (`W.compute_power`), NOT the ladder score.
- **`tiantti_result(551)` schéma**: `{win(0) b, items(1) oa, rankPos1(2),
  rankPos2(3), bestRankPos(4)}`. `items` = `encode_reward_item` rows
  (1001/1003); rank positions come from `db.pvp_rank` (COUNT query) with
  `pvp_best_rank`/`pvp_prev_rank` persisted per battle.
  `tianti_req_win_count_rewards(157)` got its own `{0:"i",1:"i"}` ack spec
  (the client registers NO response class for it; do NOT alias it to
  tiantti_result).
- Register flow: 133(no session reply)→542, 135→547, 136(no response class;
  the session reply is ignored by the client), 210→541 push, 551 after the
  fight. Full suite 187 passed; `tools/check_protocol_specs.py` 0 issues.

## Latest changes (2026-12-10, big-pack shop flow — big sale / mystery shop)

- **Big-pack panels fully wired from the client**: `request_big_pack` (260)
  and `request_special_big_pack` (274) — the client opens a 10 s wait box on
  the SEND tag and ONLY closes it from the pushes, so the handlers reply with
  **no response frame** and fire `ret_request_big_pack` (648) +
  `ret_special_big_pack` (656). Each push body is one `special_big_pack` blob
  per eligible `BigPackageData` row (`{0 ID(string), 1 state, 2 remain_times,
  3 end_time}`); the panels filter by their own SellType (0 = BigPackRoot,
  1 = MysteryShop, 2 = ShopBigSale) and `state != 0`
  (`WelfareData.SetBigPack` / `BigPackRootLogic.Reset`).
- **`buy_big_pack` (272) buys a REAL BigPackageData pack**: deducts
  `PriceType/PriceCost` (1 = gold bars → db gold2, 2 = diamond), grants the
  profession-specific XD/QJ/NQ reward columns + ItemID5 via
  `SHOW_REWARD_ITEMS_TIPS` + `SYNC_BACKPACK_ITEM`, marks `bigpack_bought_<id>`
  so re-pushes read state=1, then re-fires 648/656. SellType 0 (IAP, no
  currency price) and recharge-gated rows are rejected (`big_package_eligible`
  in `server/economy.py`). nb. New characters spawn at **level 80**
  (`server/handlers.py h_character_create`), so level-gated packs (e.g. 601
  lv1-20) are NOT buyable on a fresh save — 401-405 (diamond) / 505 (gold)
  are the ones in range.
- **The old `DailyBuyData` interpretation of buy_big_pack was WRONG** — the
  daily-buy shop rides `check_purchase`/IAP, never `buy_big_pack`; the legacy
  test bought `big_pack("1")` which collides with BigPackageData row 1 (IAP
  SellType 0). `tests/test_pvp_dungeons.py test_buy_big_pack` now buys the
  real `BigPackageData` row 401.
- **IAP purchase + first-buy (commercial grants)** — `check_purchase` (266)
  carries `productId#packageName#token#payload` (from
  `GameManager.PurchaseInfoToServerToVerify` after a successful store billing);
  no billing in the sandbox, so the server matches the SKU against
  `BigPackageData.ProductId`, grants the pack once
  (`bigpack_bought_<id>`), and acks via the **`ret_commercail_reward` (650)**
  push — this is the push that CLOSES the client's 266/264 wait boxes (see
  `ret_commercail_reward_handler`, which also `UpdateComsumed`s the token and
  shows the items). CommercailTYPE (GameDefine): 0 LEVEL, 1 INVEST, 2 FIRSTBUY,
  3 BIGSALE, 4 DAILYBUY, 5 DAILYACTIVE, 6 SHOP, 7 VIP. The 650 items field is
  `List<item>` (`{0 itemId(string), 1 count, 2 quality}`), total-prefixed like
  every "oa" body.
- **First-buy gift**: `request_first_buy` (259, no fields) →
  `ret_request_first_buy` (647) `{ID, state}`; state 1 once ANY IAP/diamond
  pack was bought (progress `firstbuy_eligible`). `require_first_buy_reward`
  (264) `{ID}` → 650 with type FIRSTBUY, granting the real `FirstBuyData` row
  1 (XD 46400 / QJ 47400 / NQ 48400 weapon + gold 1001 x88888 + ingot 1002
  x666 + 5012 x3 + 9002 x20), one-shot (`firstbuy_claimed`).
  `FirstBuyRootLogic.OnClickBuyBtn` opens the claim via wait box 264; the sale
  button hides through 650 FIRSTBUY's `parm2`.

## Latest changes (2026-12-10, night: Mono sim harness fully green)

- **The original-client Mono harness runs here.** `mono` is installed and
  `tools/sim_client/bin/` is pre-built, so the 9 `tests/test_sim_client.py`
  tests (real `Assembly-CSharp.dll` networking + sproto under Mono) are no
  longer skipped; full suite = **226 passed, 0 skipped**. Scenario files
  (`tools/sim_client/scenarios/*.json`) cover friends, login_and_spawn,
  signin, team, welfare, guild, dance, retrieve, consign, play and — new —
  **rank_pvp** (133→542/210→541/134→543/135→547/136→545+551 ladder
  round-trip through the real client decoders). Each scenario has a pytest
  in `tests/test_sim_client.py`.
- **Real wire bug fixed: `rank_pvp_player_attack`.** The server read field 0
  as damage, but `SprotoType.rank_pvp_player_attack` is
  `{characterId(0), damage(1)}` — so the real client's attack sent the target
  id as the damage (instant one-shot). Field 1 is now the damage (fallback to
  field 0 keeps legacy test frames working); `test_rank_pvp_ladder_flow`
  sends the client-faithful `{0: target, 1: damage}`.
  Note: characters are seeded at level 80 with real BaseLvData HP (~180-240k),
  so ladder/sim attacks must exceed that or target a synthetic rival
  (`select_pk_character` with a nonexistent id) to finish a battle.

## Latest changes (2026-12-10, tower wipe-out + copy-scene result frames)

- **Tower end-to-end on real TowerData** (economy `_load_tower`, 80 floors,
  every-5th special): 202/204 → push 606; `continue_tower_copy(205)` deploys
  the next floor; `tower_wipe_out(208)` free (state 2) or diamond countdown
  (state 1, Σ ExistTime/60); `grant_tower_reward(203)` pays per-floor
  ShowRewardData (type 0 block aggregate `[paid_floor..floor)`, type 1 special)
  via 625; `tower_reset(230)` once/day. Progress keys: `tower_floor`,
  `tower_paid_floor`, `tower_wipe_state`, `tower_wipe_time`, `tower_special_*`,
  `tower_reset_day`. `test_tower_climb_and_rewards`.
- **`copy_scene_result(552)` pushed now** (was missing → real-client wait box
  hung on daily-copy clears). Manual clear → `{subType,id,win,gradeFlag,grade,
  items}` (StarRewardPage); `copy_swipe_out` → also 552 with swipe=1 + items
  (MissionPassShow). Spec fixed to the client REQUEST class {id string, win
  bool, items List<item>}. `_push_copy_result`/`_copy_reward_item_blobs`
  helpers in handlers_pvp.py.
- **`open_multi_tower_reward(283)` real handler** (was empty ack): claims one
  multi-tower floor's box from the client's `MultiTowerData` (index 0/1/2 =
  DropIDBox1/2/3, 3 = SpecialDropId), grants ShowRewardData once per
  floor+box (`mtower_box_<floor>_<index>` progress), pushes
  SHOW_REWARD_ITEMS_TIPS(638) — never a session reply (no response class).
  `test_multi_tower_reward_claims`.

## Latest changes (2026-12-10, concurrent-login cap)

- **`config.MAX_ONLINE` gates concurrent logins** with the client's
  `login_max_count(578)` push (empty body → `#{200063}` "too many players,
  please wait"). `GameServer.online_count()` counts live TCP connections;
  when `online_count > MAX_ONLINE` at `h_login`, the server pushes
  578 and drops the session without answering the login (login never
  completes). Default `None` = unlimited. Test:
  `test_login_max_count_caps_concurrent_logins` in `tests/test_accounts.py`.
  check_protocol_specs uncovered types 157→156.

## Latest changes (2026-12-10, server announcements)

- **`notice` (529) push implemented.** The client's NetReceiver `notice_handler`
  feeds `{notice(0): string, repeate(1): bool}` into
  `NoticeLogic.AddNotifyData` (the scrolling-announcement UI). Spec lives in
  `server/protocol.py` (`NOTICE = 529`, response `{0:"s",1:"b"}`);
  `world.broadcast_notice(text, repeate)` pushes to all online players.
  Tests: `tests/test_notice.py` (wire round-trip + e2e). check_protocol_specs
  uncovered types 158→157.

## Latest changes (2026-12-10, real EXP curve)

- **Level-ups use the APK `BaseLvData.Exp` curve.** `db.add_exp` was the last
  placeholder (`1000 * level`); it now levels on each row's real `Exp`
  threshold (the client's `ExpLineRootLogic` divides `CurEXP` by
  `GetLevelDataByLevel(Level).Exp`), caps at the table's 80 rows
  (`config.MAX_LEVEL`, `ATG_MAX_LEVEL` override), preserves the gear+refine HP
  surplus across a level-up (`max_hp - base(level).hp`), and full-heals. New
  `tests/test_exp_curve.py`. Test seed note: `tests/test_retrieve.py` reaches
  level 13 with `500_000` exp on the real curve (70_000 only reached 7).

## Latest changes (2026-12-10, PVPLog/guild-log wire shapes)

- **The PVPLog UI was dead: `request_rank_pvp_history` (211) is ONE-WAY.**
  The v235 client has no response class at 211 (coverage table resp `–`);
  it waits for the `rank_pvp_history` (546) PUSH (`rank_pvp_history_handler`
  closes the wait box, feeds `PVPLogUIRootLogic.UpdataLogList(request.logs)`).
  The old handler echoed a session frame whose field 0 was an OBJECT ARRAY —
  the client would read it as a string list. Now: `h_request_rank_pvp_history`
  pushes 546 with `{0: encode_string_array([...])}` of `"<text>^<unix-sec>"`
  lines. `PVPLogUIRootLogic.GetLogs` splits each entry on `^` and parses the
  LAST field as `LongToDateTimeLocal` (unix SECONDS). History is stored as
  plain log lines (`db.append_pvp_history`), suffix appended on read from
  `created_at`. `RESPONSE_SPECS[211]=None` + `RESPONSE_ALIASES[211]=546`
  (same one-way convention as `enter_copy_scene`).
- **Guild log entries were client-invisible for the same reason.**
  `GuildLogUIRootLogic.GetLogs` reads the timestamp from `array[Length-2]`
  after splitting on `^` (text from `array[0]`), so an entry must be
  `"<text>^<sec>^"` (3 parts) — a bare `"Bob founded the guild"` renders
  NOTHING. `h_guild_log` now emits `"<text>^<sec>^"` per row.
- rank_pvp.json sim scenario now asserts `rank_pvp_history` push decodes
  (logs.Count 0 pre-battle, 1 post-battle) via the ORIGINAL Mono client.
  Full pytest 267 passed; `check_protocol_specs` 0 issues.

## VERIFIED: `check_protocol_specs` INFO rows for one-way-push tags are benign

The audit prints `INFO ... [response] spec={...}` for protocols whose server
RESPONSE_SPECS differ from the client's REQUEST shape (BUY_BIG_PACK 272,
SIGN_BAR_FIGHT 282, SEND_MAIL_BOX 284, ENTER_MAP 503...). These are NOT wire
bugs: the client registers NO response class for those tags (they are
fire-and-forget `Send<Protocol.x>` RPCs), so a server session-ack on the same
tag (`s.respond(msg, {0: int|oa})`) is NEVER decoded by the client — NetLogic
routes a `HasSession` frame with no request-handler to NetSender.GetHandler
(session), which is null for a fire-and-forget Send, and drops it silently.
The ONLY frame that must match the client REQUEST shape on these tags is a
TYPE-ONLY PUSH (no session) — e.g. enter_map(503) rides PUSH_SPECS
`{0:"s",1:"i",2:"i"}` == the client request class (mapInfoId/line_index/
line_count). Session-acK replies with `i`/`oa` bodies are safe.

## Latest changes (2026-12-10, leaderboard via the ORIGINAL client)

- **`scenarios/rank_list.json` verifies the leaderboards end-to-end.** The
  client's PlayerRankInfoRootLogic.OnClickRankType uses
  `Send<Protocol.request_top_rank_list>` — FIRE-AND-FORGET, the protocol
  registers NO response (`Protocol.cs: SetProtocol<request_top_rank_list>(191)
  + SetRequest`, no `SetResponse`). So the server's `h_request_top_rank_list`
  replying with a type-only `ret_top_rank_list(598)` push is EXACTLY right;
  a session echo would hang the client. The push decodes through the client's
  own request class (`sort_items` object list + `sortType`); FIGHT/LEVEL
  boards carry the fresh character, LADDER a well-formed empty list.

## Latest changes (2026-12-10, storagepack flow through the ORIGINAL client)

- **Storage round-trip verified via `scenarios/storage_flow.json`.** The client
  `put_item_storagepack(140)`/`take_item_storagepack(141)` request classes have
  ONE field (`indexId`, `max_field_count=1`, confirmed in the decompiled
  `analysis/SprotoType/*.cs`). PUT's indexId = the BACKPACK row index (server
  resolves it to the item id); TAKE's indexId = the storage row indexId, which
  the `ret_request_update_storagepack(550)` push keys by ITEM id (the
  `storagepack` table has no per-row index) — so take treats field 0 as the
  item id directly, never resolving against a coincidental bag row. Handler
  errno/state is `{0:0}` success / `{0:2}` rejected; every mutation pushes the
  4-container sync + a fresh 550. `REQUEST_SPECS` are `{0:"i"}` for both
  (previously `{0:"i",1:"i"}` item-id/count — wrong).
- **Scenario gotcha:** the legacy BIGSALE goods `101` buys **item 1**, not
  item 2 (LEGACY_SHOP_GOODS 101→1, 102→2). storage_flow buys 101 and moves
  that stack, so put AND take both use `indexId: 1`; a take of item 2 was
  legitimately rejected (storage item 1 → have 0).
- **run_sim_client.py** now dumps the last 8 KB of server stderr when a
  scenario fails (server is terminated first so the blocked pipe drains), and
  `tests/test_sim_client.py::test_storage_flow_scenario` pins the round trip.

## Latest changes (2026-12-10, real ShopData reconstruction + original-client sweep)

- **Shops are now the REAL APK `ShopData` table.** Previously SHOPS[1]/[2] were
  v200-era placeholders and `SHOPS[3]` ("Badge & Fashion") was silently
  overwritten by the guild shop so badge goods were unbuyable. Now
  `_build_real_shop(shop_id)` serves: type 0 TOOL_SHOP (Shop=0 rows, 23
  goods: potions/tools), type 1 EQUIP_SHOP (Shop=1 rows, 97 goods:
  weapons/armor/fashion), type 3 GUILD_SHOP (real as before). `PriceType`
  maps 0=cash / 1=ingot / 2=diamond / 3=contribute (the server currency
  constants); `MinLevel`/`MaxLevel` windows are enforced by
  `h_buy_shop_item`. The v200 test goods (101-106, 201-203, 301-304) live on
  as the BIGSALE tab (type 2) so tests/missions still buy them via
  `h_buy_shop_item`'s global goods fallback (`economy.goods_by_id`).
- **Original-client sim coverage added**: `scenarios/shop_real_flow.json`
  (real Tool/Equip lists decoded), `scenarios/badge_flow.json` (badge buy →
  equip 197 → sync_badgepack 604 → unequip 198; the equip uses the bag row
  index, works via the legacy goods), `scenarios/tower_flow.json`
  (request_tower_copy_info 202 → 606 tower_info object, continue_tower_copy
  205 → npc_create spawn). `test_shop_scenario` now asserts the REAL equip
  shop (5 pages / 20 per page).
- **HEAD** (2026-12-10): "sim: tower climb flow decoded by the original Mono
  client".

## Latest changes (2026-12-10, car shop + mount flow original-client verified)

- **`buy_car_shop(323)` wire bug fixed.** `h_buy_car_shop` looked the request
  up as a shop GOODS id, but the real client sends the MOUNT id:
  `PlayerCarRootLogic.OnClickBuyBtn` sets `request.mountId = mCurMountData.ID`
  (CarData row ID, e.g. "1001" for North Star). Every real purchase returned
  `ret_buy_car_shop(691) {mountId:"", state:0}`. Handler now resolves by
  `car_id` first (goods-id kept as harness fallback). `mount_flow.json` +
  `test_mount_flow_scenario` run the whole buy→list→color→ride cycle through
  the ORIGINAL Mono client: 691/630/632 all decode; `change_mount_state(267)`
  flips the ret_mount_info mount `state` 1→2. Default color
  (MountData.DefaultColorId) is persisted owned/selected at purchase so the
  first color click selects it free (matches the blob the client already saw).
- Car shop = `economy.SHOPS[9]`, cars 1001-1007 (NeedShow=1 CarData rows);
  currency 1 gold for 1001-1005, diamond for 1006/1007. Colors charge
  ColorData.PriceType/PriceCost (PriceType 1 = ingot).
- **`unuse_mount(239)` get-off bug fixed**: the handler used `set_using_car`,
  which rewrote `car_id = using_car`, so the player could never stop riding
  (and `set_using_car(None)` would even erase ownership). Added
  `db.clear_using_car` — clears `using_car` to 0 while keeping `car_id`.
  `mount_flow.json` now rides (`use_mount(238)`, empty body, fire-and-forget)
  and gets off, asserting ret_mount_info `state` flips 2 → 1 through the
  ORIGINAL client; both RPCs are session-less `Send<Protocol.use_mount>()` in
  `ObjMainPlayer` (no response class → the server's echoed-session `{0:0}`
  frame is silently dropped by `NetSender.GetHandler`, verified no crash).
- Client RPC send path (`analysis/NetSender.cs`): a session is attached ONLY
  when a callback `RpcRspHandler` is registered; one-way sends carry no
  session and the response branch (`ProcessPack`) drops frames with no
  matching open session — responses to fire-and-forget requests are harmless.
- **PK mode original-client verified** (`scenarios/pk_flow.json`): the client
  sends `request_change_pk_mode(226)` session-less (`pk` 0..3 from
  DialogUILogic/TouXiangKuangLogic) and the server replies by pushing an
  `aoi_update_attribute(510)` repaint (`attribute_other` tag 16 = pkMode) to
  the requester + nearby sessions; no echoed-session frame.
- **Map lines / line switch original-client verified** (`scenarios/line_state.json`):
  `request_line_state(219)` is session-less with an EMPTY body; the reply is a
  `update_line_state(568)` PUSH `{mapInfoId(string,0), line_count(int,1),
  line_states(int list,2)}` (update_line_state_handler gates on
  `RunningMapIdStr == mapInfoId`). Putting the counts blob at tag 0 desyncs the
  mapInfoId string and the switcher never refreshes. `change_scene_line(155)`
  (`line_index` int) is session-less; the server moves the world player and
  repopulates AOI on both lines. `enter_map(503)` carries `config.LINE_COUNT`
  so `PlayerData.LineCount` matches.
- **Enemy revenge original-client verified** (`scenarios/enemy_revenge.json`):
  `update_player_map_info(324)` is sent WITH a callback (EnemyItemLogic
  OnClickRevengeBtn → Ret_Ask_Character_info) and the response
  `{state(0), mapid(1 string), pos(2 position)}` unlocks the revenge UI only
  when `state == 1` (EnemyRevengeRootLogic Trace/Warp gate; otherwise
  #{103318}). The server returns state 1 ONLY for `MAPTYPE.BIG_WORLD`
  (MapInfoData Type=1) targets — it used to answer 0 always. `gather_other_player(321)`
  is session-less (no response class): consumes the warp tool (5025) and
  warps the caller to the enemy with a fresh enter_map + main_player_create,
  mirroring the client's BIG_WORLD gate (economy.is_big_world_map). Note: the
  recreate town (map 11) is MapInfoData Type 10 (TUTORIAL_CAR), so revenge to
  the town is locked by the CLIENT itself.
- **First-buy original-client verified** (`scenarios/first_buy.json`):
  `request_first_buy(259)` is session-less → `ret_request_first_buy(647)` PUSH
  `{ID(s,0), state(i,1)}`; state = 0 (not purchased) / 1 (eligible after the
  first-buy `BigPackageData` IAP SKU via `check_purchase(266)`) / 2 (claimed —
  the old handler never reported 2). `require_first_buy_reward(264)` `{ID}`
  pays the `FirstBuyData` set and pushes `ret_commercail_reward(650)` type 2
  (FIRSTBUY) state 0 parm2=id: ret_commercail_reward_handler closes the wait
  box, FirstBuyRootLogic.UpdateInfo, hides the sale button. Claim is one-shot.

## Latest changes (2026-12-13, inhert + consign sweeps)

- **`tools/sim_client/scenarios/inherit_flow.json` (PASSED=31 FAILURES=0).**
  `attribute_inhert` (302) is FIRE-AND-FORGET on the real client:
  `EquipInhertRootLogic.OnClickInhertBtn` sends `Send<attribute_inhert>`
  with NO RpcRspHandler and Protocol.cs registers 302 with `SetRequest` but
  NO `SetResponse` → session-less TYPE frame; the result rides the
  `update_item` (525) pushes for the worn source (containertype 1/EQUIPPACK,
  indexId 10000+slot) and bag target (containertype 0, `gameitem.
  HasRandom_attri`). `weapon_inhert` (305) shares `_handle_inhert_move`
  verbatim (family check via slot==0 + `WeaponInherit` fee). Random-attr
  index semantics: server rolls 0-based `index`; the client's UI shows
  `index-1` and sends `CurSelectIndex+1`, so the wire value equals the
  stored index (both 0-based wire and 1-based wire would work — don't
  "fix" it to 1-based). `s.respond({0:0})` on the session-less frame emits
  an ignored 302 push (validated harmless; client has no 302 handler).
- **`tools/sim_client/scenarios/consign_sale_flow.json` (PASSED=50
  FAILURES=0).** `consign_sale_item` (186) happy path through the ORIGINAL
  client (`ConsignSellLogic.ClickSell`, also fire-and-forget, `itemType =
  ItemData.ItemType` = 2 for equip): list → `ret_consign_sale_item` (593;
  fully-sold stack → NO gameitem) → `ret_consign_ask_my_items` (595, map
  keyed by listing id) → market browse `ret_consign_ask_items_info` (596)
  → `consign_cancel_sale` (187) returns the stack (594). Fresh char: 5000
  cash buys Body Armor (3000) leaving 2000 ≥ 1000 commission (timeType 0).
- **Sim runner quirks (verified):** DoRpc ignores a co-located `see`
  (if/else-if dispatch) — put the follow-up `wait_pushes` in its OWN step;
  DoWaitPushes keys `seen` by tag so two same-tag wants share ONE push —
  split repeat-tag expects across steps; the gameitem wire property is
  `HasRandom_attri` (NOT HasRandomAttri); numeric-key map expects work
  (`consign_items.1.itemId`). Tests: `test_inherit_flow_scenario`,
  `test_consign_sale_flow_scenario` in tests/test_sim_client.py.

## Latest changes (2026-12-10, revival sweep)

- **GAP-26 closed**: all 26 client-flow-gap tags disproposed in
  `docs/FEATURE_COVERAGE.md`. Approval-gated guilds admit joiners as
  Candidate (job 4); `guild_approve_resverve` (154) = the leader's
  Agree/DisagreeJoinGuild verdict (ret 591 `{characterId,isAgree,state}`);
  `guild_job_change` (150) = ChangeMemberJob `{characterId,jobId}` and its
  rpc read-back IS the alias push ret 589 `{characterId,job,state}`.
- **Ladder force-win = `rank_pvp_other_player_die` (137, EMPTY body)**, sent
  by `RankPVPLocalSceneManager.SuccessMission()` when the zombie dies; NOT the
  {characterId, damage} attack shape (136). `guild_leave` (148) is only sent
  by non-chief members (`CanLeaveGuild` false for `JOB_Chief`); `req_seting_guild_appro`
  (173) `{guildId, isNeedAppro}` is leader-only. Mono scenarios:
  `rank_pvp_zombie_die.json`, `guild_social_flow.json`.

## Latest changes (2026-12-10, revival sweep)

- **`local_npc_die` (307) rob-car MISSION EVENT.** `CitySimController` uses
  tag 307 for more than NPC deaths: after stealing a random car it sends
  `{type=2}`, after a TARGET_ROB_CAR theft `{type=6}` (no npcid). Field 0 of
  `local_npc_die.request` is the STRING `npcid`, so the handler acks those
  EMPTY (an int bounce there desyncs read_string). A world-npc-miss ack is
  empty too; only real ids reach the kill/attack path.

## Latest changes (2026-12-10, IAP-pack equipment backfill)

- **IAP-pack equipment rows needed slot/subtype.** `economy.ITEMS` only gets
  slot/subtype for the curated REAL_WEAPONS/REAL_ARMOR sets; ItemData rows
  outside them (e.g. big-pack weapons 10407/20407 granted via
  `check_purchase(266)`) used to lack `slot`/`subtype`, so `h_equip_item`
  KeyError'd on `idef["slot"]` and `h_equip_inhert` rejected same-slot pairs
  (`state 2`) the client offers (InhertUIRootLogic groups by ItemData.SubType
  `"0"`). The enrichment loop now derives slot/subtype/power/job from the real
  EquipData `position`/`basestatus`/`job`, falling back to ItemData.SubType;
  `_ec_int` tolerates int cells. Regression tests added under
  `tests/test_equip_inhert.py` (fail pre-fix).

## Latest changes (2026-12-10, dialog-free login handoff)

- **`character_pick` replies `errno=0` by default** (`config.PICK_RESPONSE_ERRNO`
  = `ATG_PICK_ERRNO`, default 0). The v235 client's `NetManager.PickResponse`
  takes the errno==0 branch on SUCCESS: it closes the wait box, calls
  `LeaveGame()` (client-initiated disconnect — never pops the "network
  unstable / Reconnect" box), loads the Login scene, then the menu auto-login
  re-verfies and auto-re-picks the current character on a fresh game
  connection where world entry + `map_ready` run. THIS is the original,
  dialog-free handoff. The old `{0:1}` reply matched no client branch, so the
  server had to force-close the connection and the user saw the "Reconnect"
  dialog after every account creation/login. The sim harness and pytest
  single-connection paths set `ATG_PICK_ERRNO=1` so world entry completes on
  one socket (scenarios assert errno 1); the shipped default is 0.
- **Main-quest backfill at pick.** `h_character_pick` re-grants chain-start
  mission 1001 for EMPTY mission tables on low-level (<=5) saves only, so
  pre-seed characters show a main quest again. Deliberately NOT in
  `_sync_missions` (that would re-grant a just-completed mission before
  `h_update_misison_complete` accepts its successor 1002).

## Latest changes (2026-12-10, dev-canonical skill bar + runtime ready)

- **Skill bar matches the dev template exactly (bar fixed).** The v235
  captures show `character.skills` field 8 with FIVE entries:
  `301/302/303` combo attacks at `indexPos 0` (they never occupy a bar slot —
  the big button is the combo chain driven by `SkillData.NextSkill`; index 0 is
  also below the skill-book threshold so innate combos never clutter
  Chara/Skills), `304` dodge at `indexPos 3`/`indexPos2 1` (the "S" button),
  and `30001` weapon signature at `indexPos 4`/`indexPos2 5` (bar slot 1).
  `GD.build_skill_positions(ids, persisted_pos)` replicates that layout and
  `handlers._sync_skills`/spawn-blob use it, so the bar is populated and no
  combo entries leak into the book.
- **DB `pos` sentinel is `-1`, not `10`.** v0 stored DEFAULT 10 for "never
  dragged", which read as a deliberate move-to-book and EMPTIED every fresh
  bar (the user's empty-bar bug). `learn_skill` now inserts `pos=-1` and
  `build_skill_positions` ignores `p < 0`, keeping the dev layout until the
  user actually drags. Drags via `CHANGE_SKILL_POSITION` (192) persist real
  slots 4-9 / pool 10; `CHANGE_SKILL_INDEX` (316) persists `skill_index`.
- **Weapon signature skill is LEARNED.** `h_character_create` learns
  `GD.weapon_skill_id(starting weapon)` and `_push_main_player_create`
  backfills pre-fix saves (`_ensure_weapon_skill_learned`) — the client only
  shows a weapon's skill on its item panel from random attrs, but the bar/book
  reads CHARACTER skill_info entries, so unlearned weapon skills stayed
  invisible. `SYNC_SKILL_INFO`=540, `CHANGE_SKILL_POSITION`=192,
  `CHANGE_SKILL_INDEX`=316, `SKILL_LEVEL_UP`=130 (+gold cost) implemented.
- **Weapon skills now display.** `random_attri.skillId` (field 4) was always
  empty, so the item-info panel (`ItemInfoSubRootLogicNew.ShowOtherEquipInfo`)
  filtered every entry out and a weapon read as "not holding a skill".
  `GD.weapon_skill_id(item_id)` maps a weapon to its tier's TeamID-1 SkillData
  attack (groups 105/10001/11001/12001/13001 by class); `_ensure_weapon_skill`
  (handlers.py) appends it as a random_attri entry at index 0 for every weapon
  (starting gear + appraise), keeping the rolled stat attributes too. The
  skill entry uses `quality=99` (> len(qrows)) so it never inflates
  `_appraised_quality`; armor keeps plain attributes.
- **Chat history + offline mail.** `chat_messages` table; `h_chat` routes by
  chattype (5 private→live+offline queue, 4 guild→members, 0/2 global,
  else local map) with stateless sender payloads (comb_value via
  `W.compute_power`, guild id/name); `req_offline_chat(168)` serves pending
  private mail + recent WORLD/GUILD history. `world.broadcast_all` / `players`
  helpers added.
- **Item New badge.** `gameitem`/backpack `parm` (field 7, integer array)
  encoded; `h_change_item_state` persists `parm[5]=viewed` via
  `db.mark_item_viewed` so re-fetched items stop flashing "New".

## Latest changes (2026-12-13, copy + enhance swept through the original client)

- **`single_copy_scene_npc_die`(127) — field 0 is the NPC ServerId, not the
  player.** `CashSneakingSceneManager.OnNpcDie` assigns
  `request.characterId = objNPC.ServerId` (== the pushed `npc_attribute.id`),
  `request.npcdataid = objNPC.NPCDataID` (STRING, the NpcData row id). Wave
  membership must be checked on field 0; the old handler read a kind string
  from field 1 (never a `WorldNpc.npc_id`) so EVERY copy kill was rejected
  and copies froze on wave 1. `server/handlers_pvp.py` fixed; REQUEST_SPEC
  stays `{0:"i",1:"s",2:"i",3:"i",4:"i"}` (pos_x/pos_z = FloorToInt(pos*100f)).
  Bar-fight and wild-survive tests send the same shape now.
- **Full copy run e2e through the ORIGINAL client**
  (`tools/sim_client/scenarios/copy_complete_flow.json` +
  `test_copy_complete_flow_scenario`), and **equip-enhance e2e**
  (`tools/sim_client/scenarios/enhance_flow.json` + `test_enhance_flow_scenario`):
  story missions 1001→1002 (dialog flow) pay a free Body Armor, copy 906
  clear drops the 3001 enhance material, `equip_enhance`(167) spends gold +
  material and the upgraded item rides `update_item`(525). PASSED=47
  FAILURES=0 PUSHES=109.
- **Sim runner `$var+N` arithmetic** (`tools/sim_client/src/ScenarioRunner.cs`):
  request values like `"$npcA+1"` resolve the saved npc id then add the
  literal offset — needed because copy waves spawn consecutive world-npc ids
  and you can only save the first `npc_create` per `see` step. Rebuild the
  sim with `bash tools/sim_client/build.sh` after touching the runner.
- **ShowRewardData "equip copy" drops (ItemType 13)** are `展示[X]-N阶装备`
  display rows, NOT real EquipData gear (8008/8106/8205/8304 have no
  `EquipData` row and are mapped `consumable` in economy). They ride the
  reward page + bag but must NOT be enhanced; genuine gear comes from
  EquipData rows. `economy.ITEMS` classifies by `_ITEM_TYPE_OF` (2=equip,
  16=fashion, 6=badge, else consumable).
- **Enhance cost floor**: first upgrade level costs a flat 5000 gold + 1×3001
  material on every part (K table), so a fresh 5000-gold character can
  complete ONE 0→1 enhance after any free gear source + one material drop.

## Latest changes (2026-12-09, Milestone 7 protocol-coverage)

- **`tools/check_protocol_specs.py` — automated spec-vs-client audit.** Parses
  every `analysis/SprotoType/*.cs` decompiled request/response class (brace
  matching), maps each `deserialize.read_*()` call to a wire kind
  (`read_integer`/`read_string`/`read_boolean`/`read_obj`/`read_*_list`/
  `read_map`), and cross-checks `server/protocol.py` `REQUEST_SPECS` +
  `RESPONSE_SPECS` against it. Reports 0 hard mismatches after the fixes below.
  Convention: REQUEST_SPECS must match the client's `request` class; server
  replies must match the client's `response` class; **pushes are decoded by the
  client using the `request` class** (Sync/Ret/Notice handlers in NetReceiver
  receive `X.request`). A wire-type mismatch at a shared tag (string vs int) is
  what desyncs sproto and silently drops a frame — the primary bug class.
  One-way push shapes (no client `response` class) are printed as `INFO`
  shape-audit, not hard issues. Server-initiated ack messages (e.g.
  `sync_skill_info` tag 540) invert roles: server pushes the `request` class
  and the client replies with its `response` class (handled via
  `SERVER_INITIATED_REPLY`).
- **Request spec fixes from the audit** (`server/protocol.py`):
  `SET_GUILD_BATTLE_MEMBER` is an INTEGER list of member characterIds, not a
  string array (`{0:"ia"}`); `SKILL_USE` adds `{3:"oa",4:"i"}`; `ENTER_COPY_SCENE`
  adds `{1:"b"}` (`reaminItem`); `DEL_FRIEND` adds `{1:"i"}`; `EQUIP_BADGE` adds
  `{1:"i"}`; `LOCAL_NPC_DIE` adds `{3:"i"}`; `TIANTI_REQ_WIN_COUNT_REWARDS` is
  `{0:"i"}`; `SYNC_SKILL_INFO` request is `{0:"b"}` (client acks the push with
  its `response` class `{isLevelUp}`).
- **`USE_MOUNT` has NO request fields** in the client (it rides the equipped
  mount). Spec is now `{}` and `h_use_mount` falls back to `using_car`, then the
  first owned car, when field 0 is absent.
- **`send_mail` request is `{receiveId(int), context(string)}`** — no separate
  title. `h_send_mail` treats field 1 as the message body (title ""), keeping
  field 2 as a test-only extension so the two-field test still passes.
- **`update_player_map_info` response includes `pos(2)`** as a `position`
  object (x,y,z,o ints); `h_update_player_map_info` now replies with the
  player's live `wp.pos`. TEST fix: `test_guild_battle.py` now sends
  `SET_GUILD_BATTLE_MEMBER` as `sproto.encode_integer_array([a_id])` and
  expects `str(a_id)` echoed (matching the real client's int-list wire).
- **Wire-format conventions (confirmed):** mission/academy/skill/mount/car/npc
  ids travel as STRINGS; friend/mail recipients as characterId INTs;
  `SINGLE_COPY_SCENE_NPC_DIE` body = `{characterId(0), npcdataid string(1)}`.
- All 80 pytest tests pass (~25 s).

## Latest changes (2026-12-09, Milestone 8 — reconstruction & asset audit)

- **Milestone 8 done/committed.** Full client→server reconstruction,
  systems audit & asset integration. The server now runs on the REAL APK
  tables:
  - `server/economy.py` **`ITEMS` is rebuilt from `ItemData`** (560 real
    items: 151 equipment, 209 fashion, 80 package, 74 badge, 31 consumable,
    7 car_voucher, 5 ticket, 3 gold). `Price` parses `#`-separated lists
    (first value = sell price); `h_sell_item` uses the real vendor price.
  - **`equip_appraise(303)` / `equip_refine(183)` / `equip_inhert(184)` /
    `badge_merge(199)` fully implemented** + wired in
    `server/handlers.py` map; specs in `server/protocol.py` (field layouts
    from `analysis/*UIRootLogic.cs`). Tests: `tests/test_refine.py`,
    `tests/test_badge_merge.py`, `tests/test_equip_inhert.py`.
  - `equip_inhert(184)` follows the **official EXP curve**: the target gains
    levels via `EquipData.GetUpgradeLevelByExp(levelUpItem.ItemLevel,
    levelDownItem.Parm[0])` (`GD.upgrade_levels_from_exp`), the fee is
    `costCoinsN==1` gold per EXP point consumed, and the source's `parm[0]`
    EXP carries over (legacy pre-EXP items imply EXP from their level).
  - **Full RPC coverage**: handlers=140; only `ask_confirm(601)` (a
    server→client push the server never emits) is unhandled.
    `facebook_link/unlink(5,6)` ack; `sync_skill_info(540)` ack consumed.
  - `goto`/catch-all: run `python3 tools/audit_protocol_coverage.py` to
    regenerate `docs/PROTOCOL_COVERAGE.md` after spec/handler edits, and
    `python3 tools/check_protocol_specs.py` (0 issues) after spec edits.
  - **M8 audit docs**: `docs/ASSEMBLY_AUDIT.md`, `docs/CLIENT_SERVER_MAPPING.md`,
    `docs/FEATURE_COVERAGE.md`, `docs/ASSET_INTEGRATION.md`,
    `docs/DATABASE_SCHEMA.md`, `docs/IMPLEMENTATION_STATUS.md`.
- **Visitor isolation**: `db.get_or_create_account` mints a FRESH account per
  `visitor` (one install = one save); `config.STABLE_VISITOR` opts back into
  the legacy stable-guest heuristic. Multi-account tests in
  `tests/test_accounts.py`.
- **Full suite: 95 tests pass** (~27 s). Reset: `ATG_FRESH_DB=1 python -m
  server.main` or `python3 tools/reset_db.py`.

## Latest changes (2026-12-09, equipment milestone)

- **Full game data now extracted straight from the APK's `Data.bundle`**
  (`tools/extract_data_tables.py`, UnityPy): `server/data/equip_tables.json`
  now holds the COMPLETE `EquipData` (incl. `WeaponType`/`Class`/`QualityID`),
  the full `QualityData` (EquipQualityScore / AttQualityScore /
  AttInitialScore / Modulus / EquipInherit / WeaponInherit / EquipStar0..7 per
  tier), the `EquipmentUpgradeData` K table and the full per-level `BaseLvData`
  (RecomPower / Exp / ATK/HP/DEF... per profession). `server/data/game_tables.json`
  holds ItemData / BadgeData / SkillData / NpcData / ConfigData / MissionData /
  ShopData / FunctionData / MapInfoData.
- **`server/game_data.py` is a faithful replica of the client's equipment
  math** (EquipData + GameItem + QualityData + GameDefine): base attr =
  `floor(BSValue*QualityModulus + K*itemLevel)` with the K column chosen by
  WeaponType (weapons Job=-1) or Job (armor); combat value = sum(base
  attrs * per-class combat weights, 2001-2013 = 5, unknown = 0); appraised
  quality = GetQualityByScore summing per-attr `AttInitialScore` bucketed by
  `EquipQualityScore`; star = `Class - 1` (item tier). `base_stats(level,
  profession)` returns real BaseLvData; `character_attributes(...)` aggregates
  base + equipment into atk/hp/def/hit/dge/cri/res and the combValue.
- **Random attributes roll first and the item QUALITY is derived from their
  score** (`_appraised_quality`), so a piece's colour always matches its
  attributes (higher tier attrs -> higher quality -> stronger base via the
  modulus). Appraise now keeps the tier stable instead of recomputing from an
  unrelated quality field.
- **`visitor` returns a STABLE guest account** (`db.get_or_create_account`:
  the account holding the most characters), so a client that loses its saved
  account and re-registers still lands on the same save (`get_or_create_account`
  in `server/db.py`).
- **Device/verfiy model is one-device-one-account.** Multi-player unit tests
  mint distinct accounts via `tests/test_economy.py: fresh_account(srv)` +
  `login_and_pick(..., account=(id,key))` (logs in through `verfiy` directly).
  Multi-user call sites were updated in test_game_systems / test_world_entry /
  test_guild_battle / test_pvp_dungeons.
- **All 68 pytest tests pass** (~25 s); each test is well under 10 s.
  `tests/test_equipment_math.py` pins the reconstructed math against the real
  tables.

## Run the server (in the sandbox)

```bash
python3 -m server.main          # single-port: gate+game on 0.0.0.0:13103 (env ATG_PORT)
```
Logs go to stdout (redirect to a file when backgrounding). `server/config.py`:
`SINGLE_PORT_NUM=13103`, `ADVERTISE_IP`/`ADVERTISE_PORT` override the hop the gate
advertises. `tools/relay/relay_server.py` is the git-based phone-polling relay
(`work-1:12000`).

## Client facts (Unity 4.7 / Mono, 32-bit armeabi-v7a)

- Gate = raw TCP `gangsterlogin.galaxyaura.com:9777` (`PlayerData.loginPort`), game
  hop `:9555`. Transport: `SocketAPI.Connect` -> `new Socket(AddressFamily.InterNetwork)`
  -> `Dns.GetHostEntry(host)` -> `socket.Connect`.
- `gangsterlogin.galaxyaura.com` / `gangsterlogin2.galaxyaura.com` are **NXDOMAIN**
  (dead). The client shows "Connecting to update server…" (that label is
  `AccountVersionCheckRootLogic`) then "The current network is unstable.You are offline."
- The client opens **AF_INET6 v4-mapped** sockets (`[::ffff:a.b.c.d]`) for its HTTP /
  Unity traffic; the gate socket is AF_INET. Any `connect` hook must handle both
  `AF_INET (2)` and `AF_INET6 (10)`.

## On-device redirect (Frida) — proven approach

1. Publish the sandbox server to a real public `ip:port`:
   `tools/publish_server.sh 13103` (pinggy TCP; endpoint changes each run, ~60 min TTL).
2. Point `tools/frida/atg_redirect.js` `TARGET_IP/TARGET_PORT` at that endpoint.
3. **DNS fix on the rooted phone** (required — Mono's resolver is *not* intercepted
   by hooking libc `getaddrinfo`/`gethostbyname`): map the dead domain to the public
   IP via a bind-mounted hosts file:
   ```sh
   cp /system/etc/hosts /data/local/tmp/hosts_atg
   echo "91.236.230.6 gangsterlogin.galaxyaura.com"  >> /data/local/tmp/hosts_atg
   echo "91.236.230.6 gangsterlogin2.galaxyaura.com" >> /data/local/tmp/hosts_atg
   mount --bind /data/local/tmp/hosts_atg /system/etc/hosts
   ```
4. Phone control: `tools/driver/phone.py` (shot/tap/swipe) and
   `tools/driver/frida_drive.py` (spawn/attach, `--call`, `--follow`) over the phone's
   pinggy SSH tunnel (`--host/--port --key ~/.ssh/id_ed25519`). Frida is reached via
   `ssh -L 27042:127.0.0.1:27042`; run the **32-bit** `frida-server-arm`.
5. The `connect` hook rewrites `:9777`/`:9555` -> `TARGET`, so the gate lands on the
   published server even though the client itself resolved the domain to `TARGET`.

RPC on the script: `redirect(on)`, `setTarget(ip,port)`, `verbose(on)`, `diag()`,
`stats()`. `VERBOSE` logs every DNS lookup and AF_INET/AF_INET6 connect.

Notes:
- "Return to Login" in the offline dialog kills the app process — don't tap it while
  attached; use **Reconnect** or re-spawn.
- Frida **spawn** (`--pkg`) works with the arm server and is required to catch the
  startup gate connection; the old low-memory deaths were from the wrong frida-server.

## Session findings (runtime, verified end-to-end)

- **Public redirect now works.** Phone client (via Frida) reaches a REAL public
  endpoint (e.g. `91.236.230.6:36537`) and completes the full login against the
  backend: server logs `visitor` -> `verfiy ok` -> `login` -> `character_list` ->
  `request_random_name` -> `character_create` -> `character_pick`, then the
  in-game data burst + heartbeats.
- **Root bug that blocked every connect**: `ipToU32`/`u32ToIp` in
  `tools/frida/atg_redirect.js` were byte-swapped vs Frida's little-endian
  read/write, so the rewritten sockaddr became `6.230.236.91` (kernel reads
  network order) -> `connect()` returned -1. Fixed so the dotted quad serializes
  to network-order bytes; also logs `errno` on failure.
- **Relay bug fixed**: `enqueue()` never registered the record in `results`, so
  `store_result()` always failed and every `relay_run` timed out (phone was
  executing commands the whole time). One-line fix in
  `tools/relay/relay_server.py`.
- **SSH workflow (preferred over relay for file transfer)**: start `sshd` on the
  phone and a pinggy TCP tunnel to `:8022` from the phone, then `ssh`/`scp` from
  the sandbox with `~/.ssh/id_ed25519`. `screencap` needs `su` (0 bytes as app);
  write to the app home dir and `chmod 666` then `scp`.
- **32-bit frida-server** must be launched via `su -c` (Termux's 64-bit shell
  refuses the 32-bit ELF). `~/frida-server-arm` (v17.31.1) works with the phone's
  frida CLI 17.17.0. Headless driver: `tools/frida/atg_run.py` (spawn+attach+load,
  stops on `~/atg_stop`).
- **Remaining blocker = map-scene load (client-side, NOT backend).** After
  `character_pick` the server pushes `enter_map(503)`+`main_player_create(504)`;
  the client enters `LoadingWindow.LoadScene(11)` -> scene name **DSJ_GTA**
  (`assets/Scene/DSJ_GTA.unity` IS built-in, confirmed in `mainData`). But the
  APK ships only `level0`/`level1` and **no `Bundle/Scene/*.bundle`**; the
  download dir (`/sdcard/Android/data/com.doodlemobile.vicecity/files`) is empty
  and the CDN is dead. If `MapInfoData[11].DirectLoad != 1` the client takes
  `BundleManager.LoadScene("DSJ_GTA")` (WWW of `Bundle/Scene/DSJ_GTA.bundle`),
  which is absent -> `OnLoadSceneFinish(false)` retry loop (~40% CPU, bar frozen
  ~5%). Client heartbeats continue, but `map_ready(100)` never fires.
  -> To get in-world we need either the streamed `Bundle/Scene/*.bundle` resource
  packs, or to force the built-in `DirectLoad` path for map 11.

## Asset/update mechanism (RE'd from the repack + captured frames)

- The game is a THIN client: `assets/Bundle/` ships only Animation/Data/Effect/
  Items/Model/Sound — **no `Bundle/Scene/*`**. All 148 shipped bundles are read at
  boot. Map scenes (`Bundle/Scene/<name>.bundle`, incl. main city
  `DSJ_zhuCheng.bundle` + `CommonPrefab.bundle` + lightmaps) are downloaded.
- Downloader (`analysis/FileUpdateHelper.cs`): base `mServerUrl = resServerUrl`
  (passed in), then
  `{mServerUrl}/RES_{dataVersion:D3}/{Version.info,UpdateFileList_1.info,Bundle/...}`.
  It compares `PlayerData.ServerDataVersion` (login/verfiy `dataVersionCode`) with
  local `UpdateInfo_UNITY4/Version.info`, md5-checks every file in the manifest,
  and only re-downloads on mismatch. Saved to
  `Android/data/com.doodlemobile.vicecity/files/ResData_UNITY4` + `UpdateInfo_UNITY4`.
- **The repack's asset server**: `https://9555-1-production.up.railway.app/RES_235/`
  (serves `UpdateFileList_1.info` + all `Bundle/*`; `Version.info` is 404 yet the
  client still works). `RES_235` = the data version (235, not 200/1.012.x).
- **Captured the repack server's responses** (Frida send/recv, decoded with
  `server.sproto`): verfiy response `={state:0, session, game_server:"",
  user_server:"", fb:0, versionCode:"1.012.017", dataVersionCode:"235"}`; the
  client gets the server list from `update_game_server(7)` (empty game_server in
  verfiy). **Our server must send `dataVersionCode=235`** — done via
  `ATG_DATA_VERSION` default in `server/config.py`.
- Repack endpoints (UTF-16 in `Assembly-CSharp.dll`): game hop via Railway TCP
  proxy (`roundhouse.proxy.rlwy.net` / `yamanote.proxy.rlwy.net` on a random port)
  → `66.33.22.242:15589`; asset server = the Railway app above. Redirect script
  now also rewrites `*.proxy.rlwy.net` and ports `[15589]`, treats `66.33.22.242`
  and `TARGET_IP` as self.

## Current status / remaining gap

- **FIXED (2026-12-10, M8 live): two sproto wire bugs that crashed the client
  at world entry** (committed `7514e25`, pushed to main; full suite 97 passed).
  A live phone run got all the way through verfiy/login/create/pick and the
  world-entry push burst, then the client threw (logcat Unity lines):
  1. `SprotoType.random_attri "error array object"` in `GameItem.decode`
     (character `random_attri` field 9) → `main_player_create` was dropped.
     `encode_random_attri_map` used `{tag: bytes}` object tags, but the
     client's `read_map` (SprotoTypeDeserialize.cs:294) expects a CONSECUTIVE
     `(u32 len + object)` element stream keyed by each value's `index`
     (`gameitem.cs:243`); empty must be a **zero-length stream** (`b""`), not
     an empty sproto object (which reads 2 < 4 → "error array size").
     Fixed in `server/protocol.py` → now `_enc.encode_object_array(...)`,
     empty → `b""` (`server/world.py` equip patch).
  2. `read invalid integer size (168)` in `character_aoi_attribute` decoding
     the `aoi_update_attribute(510)` push. `encode_aoi_update_attribute`
     already returns the FULL request body `{0: character}`, but all 4 push
     sites wrapped it AGAIN as `{0: <body>}` (`push(...)`); the client read
     the nested `{0:...}` blob length (168 = character length) as
     `character.id`. Exactly the same double-wrap class as the resolved
     `main_player_create` bug. The 4 sites now use `push_raw(...)`.
     Also: `combValue` moved to `attribute_other` tag 3 (was 16 = pkMode),
     `WeaponItemId` to `characterVisual` tag 15 (was 14 = mount_color).
  Regression tests live in `tests/test_world_entry.py`
  (`test_aoi_update_attribute_push_body_matches_client`,
  `test_random_attri_map_decodes_as_client_map`) and updated gameitem/aoi
  decoders in `tests/test_game_systems.py`.
- **DONE (2026-12-10, live-verified): `map_ready(100)` on the REAL client.**
  A fresh `atg_run` spawn (frida-server-arm on the phone, relay-driven after
  the phone's `remote_agent.sh` was re-run) completed
  `verfiy -> login -> character_list -> character_pick -> world-entry burst ->
  map_ready` in ~15 s, log: `Angela Bianchi entered map 11 (line 0)`.
  The client then PLAYED for minutes: `move`, `request_tower_copy_info`,
  `unlock_function_complete` burst, `download_finish` (reward claimed),
  `chat`, and repeated `equip_item(116)` ("equipped 30103..30106 on slots
  2..5") + `change_item_state(240)` with continuous heartbeats — no client
  decode errors, no server handler errors. Both wire bugs from `7514e25`
  are confirmed dead (equipping exercises the fixed `aoi_update_attribute`
  `push_raw` path live). A prior run's client exit after ~45 s was NOT a
  crash (no frida error, no logcat FATAL) — likely app closed/backgrounded.
  Phone channel note: the user re-ran (a) `remote_agent.sh`; the pinggy SSH
  endpoint (b) is dead (NXDOMAIN) and NOT needed — the relay is the control
  channel. `atg_run` auto-kills the game after MAX_S=1800 s.
- **FIXED (2026-12-09): world entry works end-to-end on OUR server.** Client →
  verfiy/login/character_list/character_create/character_pick → **map_ready(100) →
  h_map_ready logs "entered map 11" → refresh_online_state** → in-game (heartbeats).
  Three server-side fixes shipped:
  1. **Complete `my_player` blob** (`server/world.py`): the v235 client's
     `ObjInitPlayerData.InitData` hard-dereferences sub-objects at character tags
     9(equipment), 10, 11, 12, 14 that our from-scratch encoders omitted.
     `encode_main_player_create` now builds from a captured 1453-byte template
     (`server/data/my_player_template.bin` + `my_player_movement.bin`) and patches
     only id + name. Blob must be a FULL SprotoType.character (~1500 bytes), not a
     300-byte stub.
  2. **World-entry data-push burst** (`server/handlers.py` `_WORLD_ENTRY_PUSHES`
     from `server/data/dev_worldentry.json`): the dev server fires ~50 verbatim
     pushes (614/641/692/611/592/604/616/525/555/619/689/665/640/645/649/674/
     658/646/579/519/...) around `enter_map(503)`+`main_player_create(504)`;
     we replay them via `Session.push_raw` → `P.encode_frame_raw`. Without them
     map_ready never arrives.
  3. **Picked character survives the game-hop reconnect**: after pick the client
     opens a FRESH connection, re-logs-in, and sends map_ready there.
     `characters.current` column (`server/db.py`) + `db.set_current_character()` /
     `get_current_character()`; `h_map_ready` falls back to it when
     `pending_world_player` is None.
  4. **Type 268 (`unlock_function_complete`) was corrupting the handoff**: its
     REQUEST_SPEC was `{0:"i"}` but field 0 is a STRING id (`"109"…`) →
     `SprotoError('read invalid integer size (3)')` → the old session loop killed
     the connection → the exact "98% → reconnect UI → stuck" the user kept
     hitting (reconnect B then died the same way). Now `REQUEST_SPECS` has
     `UNLOCK_FUNCTION_COMPLETE: {0:"s",1:"i"}`; handler records
     `progress.unlock_func_<id>` and replies `{0:0}`. (Handler bug: `"…%d" % id`
     threw on the string id → `%s`.)
  5. **Pick response is `{0:1}`** (captured from the dev: 16-byte reply, field 0
     = 1), NOT empty. Empty lets the client continue but the dev-faithful `{0:1}`
     is correct.
- **Gate→game handoff must be forced**: the v235 client never finishes the scene
  load on the gate connection (`map_ready` never arrives there); it opens a fresh
  game connection only AFTER the gate closes. So `h_character_pick` schedules
  `_close_after(s, 1.5)` after the world-entry pushes. Leaving the gate open =
  loading screen forever; the auto-reconnect (≈15 s) or the user's reconnect click
  lands on the game connection, which logs in and `map_ready`s in ~1 s.
- **CRITICAL operational rule: the device-facing (published) server MUST use
  its own DB** — `ATG_DB_PATH=/tmp/atg_live.db nohup python3 -m server.main`.
  Any `ATG_FRESH_DB=1` (e.g. every `run_sim_client.py` spawn) unlinks
  `atg_server.db` out from under a live server sharing that path; sqlite then
  goes **read-only** ("attempt to write a readonly database" on the `last_login`
  UPDATE) and verfiy times out → the phone hangs at the login/boot screen — a
  SECOND device-boot failure mode distinct from the dead-ingress hang.
- **Public endpoint (current, 2026-12-10 device-boot-fix session)**: pinggy
  tunnel **104.128.228.141:34027** → 127.0.0.1:13103 (server running in this
  sandbox via `nohup python3 -m server.main` with
  `ATG_DB_PATH=/tmp/atg_live.db`; PID in `/tmp/atg_server.pid`; log
  `/tmp/atg_server_run.log`). `tools/frida/atg_redirect.js` points at it.
  Caveat: `free.pinggy.io` DNS is unstable — the resolver sometimes returns an
  unreachable IP (e.g. 172.235.48.89 times out and DROPS SYN), which HANGS the
  client on the boot/update screen. `tools/publish_server.sh` now probes
  reachable ingress IPs (resolved + known-good fallbacks: 104.128.228.141,
  91.236.230.6, 45.33.62.68), creates the tunnel on the first that grants one,
  and AUTO-PATCHES `atg_redirect.js` TARGET_IP/TARGET_PORT. Verify the new port
  from the PHONE (`python3 socket.getaddrinfo` + connect) — the sandbox's own
  egress can refuse the ingest IP while the phone's does not. Requires
  `openssh-client` (`sudo apt-get install -y openssh-client` if missing).
  Free pinggy expires ~60 min — re-run `tools/publish_server.sh`, re-push
  `atg_redirect.js` to the phone. `atg_redirect.js` `connect()` now fails fast
  (non-blocking connect + select, `CONNECT_TIMEOUT_MS`=15 s → ETIMEDOUT) so a
  dead ingress shows the offline dialog instead of an infinite boot freeze.
  Sandbox SSH pubkey `atg-sandbox`:
  `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIC7UECH0746w1SeTnuxs7w8EiJOCBmWJ4WiWKMOid2Co`.
- Phone control: pinggy SSH keeps expiring; **use the work-1 relay instead**
  (`tools/relay/relay_server.py`, KEY in `tools/relay/.key`, BASE
  `https://work-1-…all-hands.dev`): `POST /queue?k=KEY` (form `cmd=…&timeout_s=…`)
  runs a command on the phone; big outputs must be filtered/chunked (a 1 MB
  `base64 -w0` output stalls the agent loop). `tools/frida/decode_frames.py`
  decodes captures (manual 2-byte BE length split + `sproto_unpack`, skip 0-len).
- Capture gotcha: Mono uses `send` for TX and `recvfrom`/`read` for RX; hooking
  `read` also dumps file reads when a captured fd is reused → drop the fd from
  the capture set on `close()`.

## RESOLVED: "98% / stuck loading" (main_player_create double-wrap)
The loading bar caps at 0.9 (`LoadingUIRoot`) until `GameManager.IsSceneReady`,
which only flips in `ObjManager.CreateMainPlayer` when the client PROCESSES
`main_player_create(504)`. Our server wrapped it twice:
`s.push(504, {0: encode_main_player_create(...)})` while
`encode_main_player_create` ALREADY returns the full request body
`{0:character, 1:movement}`. The client decoded that inner object as
`character`, read the blob length as an int size and threw
"read invalid integer size" in `SprotoType.character.decode`. Fix: push the
pre-encoded body verbatim: `s.push_raw(P.MAIN_PLAYER_CREATE,
W.encode_main_player_create(...))`.
Diagnose this class of bug with `logcat -d | grep "Unity   :"` (the client
logs sproto decode exceptions and NullReferences to logcat even in release).
`character` field numbers: 0=id 1=general 2=attribute_other 5=property
6=visual 7=movement 8=skills 9=equip 10=badge 11=fashion 12=potion
13=runtime 14=equip_enhance 15=download 16=skill_index. InitData
dereferences runtime.attribute + runtime.attribute_all.mov unguarded.

## Asset download (the "download packet" / Get Luxury Reward UI)
The stripped APK ships only the v200 built-in bundles; the v235 RES content
(Scene/Model/...) is downloaded from FileUpdateHelper.mServerUrl =
http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4:
  RES_235/UpdateFileList_1.info   manifest lines: key,MD5HEX,size
  RES_235/{key}                   each bundle (key = path under ResData_UNITY4)
Flow to self-host:
  tools/assets/pull_from_device.sh <host> <port>   # copy device ResData_UNITY4 -> assets/RES_235
  python3 tools/assets/serve_assets.py --root assets/RES_235 --port 8080
  ssh -R 8080:127.0.0.1:8080 ...                   # phone:8080 -> sandbox:8080
  tools/phone/atg_net_setup.sh                     # CDN host->127.0.0.1, :80->:8080
When the client verifies the manifest it shows "The download is complete"
(100%) and a "Get Reward" button. That button sends download_finish(270)
WITHOUT a session (Send<download_finish>() has no rsp handler), so the server
must grant via pushes, not a session-matched response. h_download_finish acks,
grants the one-shot reward (SHOW_REWARD_ITEMS_TIPS + SYNC_BACKPACK_ITEM) and
logs "claimed download reward". The panel is closed by its X button
(OnClickCloseBtn), not by the claim.

## Equip map (character.equip, field 9) & in-world gear model
`main_player_create` equip (field 9) is a `map<long, gameitem>` whose values
are `long indexId -> item`; the client echoes the value's owner key back on
unequip, so the SERVER fixes each indexId: bag ids are DB row ids, worn ids
are `10000 + slot`. `_patch_template_equip` (server/world.py) emits exactly
one gameitem per ACTUALLY worn slot (no phantom copies of the template's
elements) with tags: 1=itemId, 3=level, 6=quality, 8=appraise, 9=random_attri.
The wire format of the map body is CONSECUTIVE `u32 len + object` (no leading
`total`), so parse it with `_split_object_array`, not the total-prefixed
`decode_object_array` helper.
Appraise is server-gated to bag items (`index_id < 10000`); worn gear is
seeded/pushed `appraise:1` so EquipPanel shows Take Off instead of the
appraise prompt.
In-world character visuals come from `characterVisual` parts HeadId=2 /
BodyId=3 / LegId=4 / WeaponId=5 = EquipData.ModelId rows (e.g. `QJ_A_WQ`).
`_equip_visual_parts(equip, profession)` (server/world.py) fills those tags
from the worn set (belt/necklace have no mesh), falling back to the base
`<PROF>_T/_S/_X/_WQ`; the same parts ride `aoi_update_attribute.visual` so
equipping swaps the mesh live. `tools/extract_data_tables.py` stores the
`model` column (re-run to refresh; it takes <5s).
For repeatable tests from a clean DB: `ATG_FRESH_DB=1 python -m server.main`,
or `python3 tools/reset_db.py`.
