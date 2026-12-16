# Changelog

## 2026-12-10 (login re-entry fix + main-quest backfill)

- **`character_pick` reply is byte-faithful `{0:1}`** (`config.PICK_RESPONSE_ERRNO`
  default back to 1). A captured dev frame is exactly `{0:1}` and the v235
  `NetManager.PickResponse` does NOT act on errno==1 — it leaves the
  connection open so the pipelined world-entry pushes are consumed and the map
  scene starts loading. `errno=0` was WRONG for that: `PickResponse` (errno==0)
  calls `LeaveGame()` immediately, which drops the world-entry pushes the
  server pipelines right after the reply (the client is still on the Login
  scene during create/pick, so `LoadScene(0)` does not even re-run and the menu
  "ConnectSuccess" re-entry sends `logintype=1` → role-select again). The
  previous "errno=0 dialog-free" reasoning is superseded by the audit below.
- **`login.response.type` now drives the client's re-entry mode.** The client's
  `LoginResponse` branches on `type`: `>=2` → character list / role-select UI
  (normal login, client on the Login scene); `==1` → the SAME role-select
  behaviour on the Login scene but, when the client is NOT on the Login scene
  (the `NetManager.ReConnectSuccess` reconnect / gate→game handoff path, which
  sends `logintype=0`), it auto `character_pick`s `MainPlayerServerId` and
  `StartReconnecting`s straight back into the world; `==0` is treated as
  connection-lost. `h_login` now answers `type=1` when `logintype==0` AND the
  account has a current character (the reconnect auto-pick), else `type=2`
  (role-select). A fresh login whose `MainPlayerServerId` is still -1 can never
  be auto-picked (the `current_character` guard).
- **Main-quest backfill at `character_pick`.** A save with an EMPTY mission
  table (pre-seed characters) showed no main quest because the client's quest
  HUD/panel is driven solely by accepted Class-1 missions. `h_character_pick`
  now re-grants chain start 1001 once, only for empty low-level (<=5) saves —
  high-level saves that finished the starter chain are untouched (level gate),
  and the pick-time placement (not `_sync_missions`) avoids re-granting a
  just-completed mission before the completion handler accepts its successor.
- New `tests/test_mission_dialog.py::{test_pick_backfills_main_quest_for_empty_low_level_save,
  test_pick_keeps_high_level_empty_save_chainless}`, and
  `tests/test_e2e.py::{test_login_type_flags_reconnect_autopick,
  test_login_type_fresh_logintype0_noautopick, test_pick_sets_current_character}`.

## 2026-12-10 (vehicle/mount visuals + reward-token routing)

- **Vehicle/mount wiring completed end-to-end.** `WorldPlayer.mount_id` /
  `mount_color` now ride every character blob that carries visuals
  (`encode_main_player_create`, `aoi_add`/`aoi_update_attribute`,
  `_visual_blob`, `_template_my_player`); `h_mount_equip` /
  `change_mount_state` / `use_mount` / `unuse_mount` re-broadcast a fresh
  `aoi_add` after the DB update so nearby observers see the rider mount up. The
  default mount color is persisted at purchase (`h_buy_car` reads
  `MountData.DefaultColorId`) and `h_mount_use_color` persists recolors.
  `_mounted_state` was hardened against `sqlite3.Row` (`row["using_car"]`, not
  `(row or {}).get(...)`). New `tests/test_mount_visual.py` (self visual,
  dismount, observer `aoi_add`).
- **Reward tokens no longer leak into the backpack.** The real reward tables
  encode progress payouts as ItemData rows that are not bag items — 2001 =
  character EXP, 2002 = honor/title exp, 1001/1002/1003 = currencies. Two
  grant paths used to `add_item` them straight into the bag (and double-grant
  EXP via the `exp` key): ShowRewardData-derived **copy rewards** (copies
  101/1201/223-229 carry a 2001 EXP line; `_grant_copy_reward` now routes via
  `_grant_reward_items`) and the **exp/honor course boxes** 5011-5013 /
  5021-5023 (`GD.box_reward` now returns them under `exp`/`honor`, never in
  `items`). The `h_use_item` box-grant loop is now defensive (string/int id
  normalization, tokens to balances, unknown ids dropped with a warning) and
  `_grant_pack_items` / `_grant_reward_list` are unified on the router. New
  `tests/test_reward_token_routing.py`.

## 2026-12-10 (Class-8 time-limit mission payouts + SRD count default)

- **Class-8 (TimeLimit) chain missions now pay REAL rewards.** The 60
  `MissionData` Class-8 rows (`46001`-`46060`) carry no reward columns of
  their own — the client's `ShowRewardManager` (REWARD_TYPE.MISSION) resolves
  a Class-8 mission's payout from its `TimeLimitMissionData` row
  (`TimeLimitId` -> `ShowRewardId`). `economy._mission_show_reward_id` now
  falls back to that row, so `mission_def(46001..46060)` pays the real
  70001 exp+cash bundle instead of the `(1001,0)` placeholder.
- **`complete_mission` star milestones:** the Class-8 client sends its earned
  star score (`GetTimeLimitMissionStar`: rest >= Reward3/2/1Time -> 3/2/1) in
  `complete_mission.parm`. `h_complete_mission` now stacks the
  `TimeLimitMissionData` Reward1/Reward2/Reward3 bundles
  (47101/47201/47301-family exp+cash) onto the base payout per star. The
  accept-time already rides `parm[7]` in `encode_mission_state`, which drives
  the client's TimeLimit countdown and rest-time star computation.
- **`show_reward_items` defaults missing counts to 1** (matching
  `economy._show_reward`). Drop-style SRD rows (e.g. 70001, the 302xx tool
  packs — 183 item slots had empty counts) previously resolved to NO items
  and silently dropped their grants from missions/levels/dailies/escorts.
- New tests: `test_class8_time_limit_missions_resolve_real_rewards`
  (item_integrity) + `test_class8_time_limit_chain_pays_star_milestones`
  (mission_dialog, wire path).

## 2026-12-10 (protocol sweep — team-copy confirm relay)

- **`notify_confirm_state` (603) is now emitted — the last reachable gap in
  the client-push audit.** `h_ret_ask_confirm_multi_copy_scene` relays every
  member's verdict as `{characterId, state}` to the whole team, so each prep
  page flips that row's ready/refuse pic (`notify_confirm_state_handler` sets
  `IsReadyEnterCopy` / `IsRefuseEnterCopy`) instead of staying blank until the
  copy starts. The remaining un-emitted pushes (hit_action 514, mail_delete
  532, update_team_member 575, ask_confirm 601, send_dialog_notify 653,
  sample_copy_result 613, bar_fight_notify 659, notice_copy_scene_info 683,
  escort send_escort_info/grant_activity_reward 620/621) are all documented
  decisions (cosmetic, client-local, or blocked on a live multi-client
  capture) in `docs/FEATURE_COVERAGE.md`.
- **Audit re-check after the change:** 409 client tags, 237 server handlers,
  19/19 RPC tags handled (missing 0), 0 client->server requests without a
  handler, request-spec check 0 issues, and every server-emitted tag (139 emit
  sites) resolves to a real client tag. Full non-sim suite 318 passed.

This project follows Milestones 1-8 of the reverse-engineering plan (see
`AGENTS.md`). Early milestones (1-6: inventory, tag extraction, asset
catalog, handler mapping, incremental implementation, integration testing)
are summarized from the historical working state; Milestones 7-8 work is
listed per commit.
## 2026-12-10 (assortment packs, item-id reconciliation, LOCK1 sim)

- **Assortment weapon packs 9101-9105 grant real weapons** — `GD.box_reward`
  (fn 95401..95405) now resolves the pack's tier from its id and grants one
  random real weapon of that tier («从三种武器中随机获得一种武器»: the three
  professions' WEAPONS rows for the tier). New
  `test_open_assortment_weapon_pack_grants_real_weapon` pins tier-3 -> a real
  tier-3 weapon (10001/20101/30101 family), box consumed.
- **All 13 legacy synthetic item ids (1..40) REMOVED from `economy.ITEMS`.**
  They were unreachable from any real client flow (no shop/grant references)
  and every encode path had to guard against mirroring them (the client
  NullRefs on any non-ItemData id via `DataManager.GetItemDataByID`). The
  `SYNTHETIC` whitelist in `tests/test_item_integrity.py` is now an empty
  frozenset: every `economy.ITEMS` key is a real ItemData row. `h_use_item`
  still consumes legacy server-side rows safely (no definition = no effect).
- **LOCK1 box flow now sim-verified under the ORIGINAL client** — new
  `tools/sim_client/scenarios/lock_box_flow.json` (test_lock_box_flow_scenario)
  buys the badge case 9403 + its FunLock key 9404 from the Big Sale shop
  (new goods 107/108), sends `open_item_package(224)` with
  `{indexId=box, indexId2=key}`, and the ret_ open_item_package items List
  decodes through Assembly-CSharp.dll (PASSED, FAILURES=0).
- **All 9 badge x10 packs (9700..9708) grant their real family badge.**
  `GD.box_reward` now resolves every `<Family> Badge Lv.1*10` pack (fn
  80019..80027) to ten of the family's Lv.1 `BadgeData` row — 9704 Speed →
  50111, 9705 Endurance → 50121, 9706 Metal → 50201, 9707 Calmness → 50211,
  9708 Fortitude → 50221 (the first five were already mapped). New
  `test_open_badge_packs_by_family` pins all of them. `test_open_unresolved_box_kept`
  now uses 圣诞赌博箱 (9800, fn 95300 — a genuinely unterivable prize) instead
  of the now-resolvable 9101.
- **4 fire-and-forget pvp RPCs are now handled** — `rank_pvp_reward(545)`,
  `rank_pvp_start(547)`, `real_pvp_state(548)`, `real_pvp_start(549)` map to
  `h_noop`: their client handlers return null after (rank/real start) calling
  `SceneManager.StartGame()` locally, no request fields, no response class.
  Removes them from the coverage audit's unhandled list (8 → 4).
- **Last coverage gap closed**: `ask_confirm(601)` gains `h_ask_confirm` (the
  client's `ask_confirm_handler` is an empty stub — it returns null; the
  server never pushes a prompt and the client never emits the `{state}`
  reply). The audit now reports 19/19 RPC tags handled, 0 missing.

## 2026-12-10 (welfare wire-map sweep, original client)

- **Welfare `read_map` pushes verified under the ORIGINAL client** — new
  `tools/sim_client/scenarios/welfare2_flow.json` nails the daily-active,
  daily-buy, invest and monthly-card panels (`test_welfare2_scenario`):
  `request_daily_active(261)→ret_request_daily_active(649)` decodes
  `daily_actives` (21 rows) + `daily_rewards` (16 rows) + `score`;
  `request_daily_buy(258)→646` `daily_buys` (3 rows); `request_invest_pack(257)→645`
  `invest_pack` (17 rows); `require_vip_info(299)→678` single `vip` obj
  (id "1", state -1 unowned). Every one of these is a `read_map((v) => v.ID)`
  consumer — the same object-array-by-value-key wire that used to desync the
  client — and each NetReceiver handler (ret_request_*_handler /
  ret_require_vip_info_handler) decodes it clean through Assembly-CSharp.dll.
  `require_daily_active_reward(265)` on a score-0 char and
  `require_vip_reward(300)` on an unowned card stay correctly dormant.
  Scenario: PASSED=46 FAILURES=0 PUSHES=5 under Mono.

## 2026-12-10 (escort/robbery missions accept+complete, server-side pool)

- **Class-4/5 escort/robbery missions are now playable server-side.** The
  old `accept_mission` path rejected every escort/robbery mission (the ids were
  not in `economy.MISSIONS` -> `ret_accept_mission` ret 2), yet the client's
  `ret_accept_mission_handler` ADDS the mission locally regardless of ret, so
  the mission sat accepted-client-side but was uncompletable. The 10 real
  `EscortData` rows now feed `economy.MISSIONS` (Type 1 -> Class 4 ESCORT,
  Type 2 -> Class 5 ROBBERY) and ride the standard accept/complete/abandon
  RPCs.
- **The daily attempt pool is now server-authoritative.** `activity_info.CurNum`
  for the 30001/30002 rows = `EscortData.MaxPlayNum` minus today's accepted
  runs, kept in a day-scoped ledger (`db.get/set_escort_state`,
  `economy.escort_pool`/`escort_pool_consume`). `h_accept_mission` consumes one
  token on a successful accept and rejects with ret 4 once the pool is spent;
  a duplicate-accept (ret 3) never drains the pool because the token is drawn
  only after the accept lands.
- **Completion pays the per-level escort payout.** The client only sends
  `complete_mission` for an escort AFTER the convoy result was shown (the run
  is client-authoritative — `grant_activity_reward(620)` flips the mission
  COMPLETE on the client), so the server honors it while the mission row is
  still ACCEPTED and pays `EscortData.ShowRewardId` resolved for the player's
  current level (`_drop_hs` DorpKeyDic -> exp + gold-bar 2002). Completion does
  not restore the pool (MaxPlayNum = runs per day).
- **Data finding**: `ItemData.ConsignPrice` is empty in every one of the 683
  extracted rows, so `ItemData.CanConsign()` (`ConsignPrice > 0`) returns
  false for ALL items — the ORIGINAL client never enables its Consign (auction)
  button for any item in v235. The server's 186-190 consign handlers remain a
  supported path for a defanged client, but this is why the UI stays dormant.
- **Full suite**: 303 non-sim + sim scenario subsets green.

## 2026-12-10 (domin resource collection buy-out fix + end-to-end tests)

- **`require_domin_rewards(312)` buy-out now pays the FULL resource Total.**
  The client's `DominInfoRootLogic.OnClickReward1Btn`/`2Btn` shows the confirm
  dialog as "item x Total" and charges the fee for the missing remainder
  (`ceil((Total - accrued) * Price / 10000)` of PriceType currency), so
  `cost=true` grants the whole lot — the handler previously granted only what
  had accrued (the player paid for the missing portion and never received it,
  and a fresh capture's costing claim collected nothing at all).
- **End-to-end domin economy tests** (`test_domin_rewards_collect_accrued`,
  `test_domin_rewards_buyout_pays_full_total`): capture → backdate the
  `res_time1` accrual clock → panel shows the full count (res_count +
  (now-res_time)/Speed) → collect grants gold (Resources1 item 1001) and
  resets the counters; the costing claim charges the ingot fee and grants the
  full Total. test_guild_city: 5 passed.

## 2026-12-10 (domin PK capture resolution)

- **The domin PK fight now resolves.** `enter_domin_pk_scene(311)` previously
  spawned a guard + countdown but the kill did nothing — the fight was a
  dead end (no copy-scene state, no win/lose, no capture). It now registers
  the guard with the battle board + `battle_key ("domin", did)` and, when the
  guard dies (`_pay_npc_kill`), the killer's **guild captures the building**
  (`dominium` row → state 1, guild + `server_id` = killer), the killer
  receives the `sample_activity_result(685)` win push, and an open
  DominPageRoot refreshes via `_broadcast_domin`. A guildless killer cannot
  hold a building — the guard respawns (mirrors `_resolve_guild_capture`).
  Tests: `test_domin_capture_by_guild`, `test_domin_capture_requires_guild`
  in `tests/test_guild_city.py`.
- **Full suite**: 375 tests pass.

## 2026-12-10 (escort attempt pool, original client)

- **Escort/robbery activities seed a real daily attempt pool**
  (`handlers_welfare.py::_escort_cur`, new `GD.escort_rows()`): `CurNum` on
  the `ret_request_activity_info(619)` escort rows comes from
  `EscortData.MaxPlayNum` (2 for escort 30001, 1 for robbery 30002) instead
  of a permanent 0. The client never mints these attempts itself —
  `ActivityData` gates the activity panel button AND
  `MissionManager.CanAcceptMission` for Class 4/5 escort/robbery missions on
  `activity_info.CurNum > 0` (ActivityData.cs:448) — so the 0-pool locked
  every escort/robbery mission. `welfare.json` now asserts
  `activity_info.30001.CurNum == 2` decoded through Assembly-CSharp.dll;
  `test_activity_info_panel` pins the pools.
- Next gap (documented in FEATURE_COVERAGE): the server-side escort
  accept/complete wiring + the `grant_activity_reward(620)` /
  `send_escort_info(621)` end-of-run pushes that let the convoy finish.
- **Full suite**: 373 tests pass.

## 2026-12-10 (account-progress sweep)

- **Full garage model for mounts.** `ret_mount_info` / `RET_MOUNT_EQUIP` now
  list EVERY owned car, not just the selected one — `PlayerCarRootLogic.Reset`
  stores the push as `Dictionary<string, mount>` keyed by mount ID, so any
  missing car would silently vanish from the panel. Ownership is the union of
  the per-mount `car_colors` map (every purchase persists its default color)
  plus the legacy `characters.car_id`. `use_mount` rides the garage and
  `mount_use_color` accepts any owned car; a `MOUNT_EQUIP` id is a STRING.
- **`tests/test_account_max.py::test_level1_to_maxed_account`** exercises a
  full account lifecycle from a fresh level-1 character to a maxed one:
  create → farm/level → appraise+enhance gear → profession/weapon skills
  learned+leveled+pinned → badge fragment grant/merge/equip → buy every car +
  ride + color → slot spins + pity → level/VIP/retrieve/welfare claims →
  reconnect persistence on the SAME account and isolation from a second one.
- **`economy.ITEMS` now defines every real ItemData row** (560 → 669), not just
  price-bearing ones: reward-only rows the server actually grants (daily-active
  chests 8901-8904, outfit equipment 60001-60006, mission items 90001-90015)
  now carry baggable `type`/slot metadata for container routing + use-effects.
  `_ITEM_TYPE_OF` mirrors `GameDefine.ITEM_TYPE`; currency/exp pseudo-rows
  (1001-1004, 2001-2004) stay out of the bag (routed via `currency_item_currency`
  / `add_exp`) and unknown-type priced rows keep the legacy consumable mapping.
  `tests/test_item_integrity.py` pins the invariants: every non-synthetic
  `ITEMS` id references a real ItemData row (client `GetItemDataByID`), every
  grant-table id has a baggable definition, and currency pseudo-rows never bag.
- **Level-gating parity.** `_require_char` re-reads the live character row for
  level-gated handlers (level rewards, retrieve, shop windows, big packs) so
  the pick-time snapshot never goes stale; starter gear tier follows the
  starting level (LVL1 at 1-10 → LVL8 at 71-80); `START_LEVEL` config added.
- **Verification matrix fully green in-environment**: 367 tests pass (299
  python/e2e + 68 original-client sim scenarios run under Mono against the
  live server); `tools/check_protocol_specs.py` 0 issues. The sim harness
  pins `ATG_START_LEVEL=80` (scenarios were authored against the old
  level-80 default; standalone server default stays `1`).

## 2026-12-10 (diamond shop + empty-shop wire fix) — original-client verified

- **"Buy Diamond" tab (shop type 4) audited & verified under the original
  client.** `ShopUIRootLogic.OnClickBuyDiamondBtn` sends `ask_shop_list{type=4}`
  and `ret_ask_shop_list_handler` routes it into `BuyDiamondRootLogic.Reset`,
  which maps each `shop_item.ID` to a client-side `PurchaseData` row and
  `BuyDiamondItem.Reset` dereferences it UNGUARDED. The stripped APK ships no
  `PurchaseData` table, so any non-empty shop list would hand the client a null
  row and crash the panel. The server therefore answers type 4 with an EMPTY
  shop list; new `tools/sim_client/scenarios/diamond_shop_flow.json` proves the
  empty frame decodes through the original `Assembly-CSharp.dll` under Mono
  (`ret_ask_shop_list` type=4, `HasShop_list=false`, wait box closes).
- **Fixed a latent wire bug the scenario caught**: the unknown-shop-type branch
  pushed `{3: None}` and `sproto.encode_object` raises `SprotoError` on None,
  so asking for a shop type outside SHOPS (e.g. the diamond tab) CRASHED the
  handler/session. Field 3 is now omitted entirely (absent field -> the client's
  `HasShop_list=false`). Grep-verified no other push body uses a literal None.
- Full suite: **368 passed, 0 skipped (9:27)** — 299 python/e2e + 69 sim
  scenarios through the original client under Mono.

## 2026-12-10 (revival sweep) — sim suite back to green + real-ItemData copy rewards

- **All 67 `tests/test_sim_client.py` scenarios pass again** (was 63 pass /
  4 fail). The four failures were stale seed/scenario data, not server bugs:
  - `shop.json` pinned the old un-filtered EQUIP_SHOP page count (`maxPage 5`);
    after the class filter the prof-1 shop is 47 rows = 3 pages. Scenario +
    test assertion now pin `maxPage == 3`.
  - `trip_flow.json` / `character_info_flow.json` never returned to the main
    city, so the `npc_create (509)` re-spawn push could not fire. Both now hop
    back to map 11 (and the teleport-point step) so the re-entry burst lands.
  - `test_consign_populated_market_original_client` seeded the consign market
    with legacy item 1 (non-ItemData). `h_consign_sale_item` correctly refuses
    such listings (the auction id rides into every buyer's bag and a
    non-ItemData id NullReferences the Bag tabs), so the seed used to fail on
    `ret_consign_sale_item.body[1] != 0`. The seed now lists a real ItemData
    row (50001 badge); the whole populate+query+buy round-trip passes on the
    ORIGINAL client.
- **Legacy rewards stopped granting non-ItemData ids.** `_copy_default_reward`
  and the two legacy copy fixtures (1, 2) granted items `1` / `20` that have no
  ItemData row — an actual client-freeze class. They now grant real rows:
  `9001` (紧急止血药 potion) and `50001` (badge); the daily-copy base fallback
  uses `9001` too. A server-wide audit confirms every `add_item(...)` call
  site and every shop/ShowRewardData/NPC-loot grant references a real ItemData
  id.
- **Batfighter starter crate** (`h_open_item_package`, ItemData `Function`
  74000) now grants a random real LVL1-8 fists weapon (`20001 + tier*100`)
  instead of nothing.
- Full suite: **285 python + 67 original-client mono scenarios pass**;
  `tools/check_protocol_specs.py` 0 issues.

## 2026-12-10 (revival sweep) — IAP-pack equipment slot backfill

- **Big-pack/IAP equipment rows (e.g. 10407/20407 from `check_purchase`) were
  missing `slot`/`subtype`.** ItemData rows outside the curated
  REAL_WEAPONS/REAL_ARMOR sets got only name/price from the enrichment loop,
  so `h_equip_item` (`idef["slot"]`) raised a KeyError on equipping them and
  `h_equip_inhert` rejected them as "different slot" (`state 2`) against a
  same-slot starting weapon — even though the client (InhertUIRootLogic)
  groups candidates by ItemData.SubType (`"0"` = weapon), which these rows
  share with a starting weapon.
- The enrichment loop now derives `slot`/`subtype` from the real EquipData
  `position` (falling back to ItemData.SubType) and backfills weapon `power`
  (`basestatus 1001` -> bsv) + `job` for locked armor. `_ec_int` tolerates
  already-int cells. Regression tests: `test_inherit_pack_weapon_pairs_with_same_slot`,
  `test_equip_iap_pack_weapon` (both fail pre-fix, pass post-fix).
  Full suite green: 274 python + 66 mono sim tests.

## 2026-12-10 (revival sweep) — Mono sim suite unblocked; guild city `state` pinned

- **The `tools/sim_client` suite now runs in the sandbox** (mono-runtime +
  mono-mcs installed), so the ORIGINAL `Assembly-CSharp.dll` scenarios are no
  longer skipped. Full run: **66 passed, 0 failed** (~5.5 min).
- Running it surfaced one stale expectation: `guild.json` asserted
  `guild_map_info.101.state == 0` for a fresh unguilded character, but the
  server (correctly) sends **state 1**. Verified against
  `analysis/GuildCityItemLogic.cs`: the capture button / OKCancelBox ->
  `enter_guild_city_scene` (322) renders **only for state == 1** (city not
  owned by my guild), while state 2 = owned node (claim button). Unowned
  nodes must be state 1 or no player could ever attempt a capture.
  Scenario + test assertion updated to state 1 with an explanatory note.

## 2026-12-10 (revival sweep) — equip_inhert EXP transfer preserves the source

- **`equip_inhert` (184): both items now survive.** The v235 client's
  `EquipInhertResponse` updates `item1` AND `item2` in place
  (`GameItem.UpdateItem(response.item1)`); a destroyed source would leave the
  level-down piece a stale container ref. The server now keeps the donor,
  recomputes its level from the un-transferred EXP
  (`GetUpgradeLevelByExp` on the remaining EXP), and returns both refreshed
  gameitems in the response (with real level+parm, not a level-0 ghost). The
  EXP-curve transfer itself (target gains levels from the source's parm[0],
  fee = 1 gold per EXP used) was already faithful.

## 2026-12-10 (revival sweep) — GAP-26 closed

- **All 26 no-scenario client-flow tags now have a disposition** recorded in
  `docs/FEATURE_COVERAGE.md` (GAP-26 table). The last two uncovered tags were
  multi-player guild membership RPCs, now e2e-tested:
  - `guild_approve_resverve` (154): approval-gated guilds admit joiners as
    Candidates (job 4); the leader's Agree/DisagreeJoinGuild `{characterId,
    isAgree}` promotes them (ret push `{characterId, isAgree, state}`) or
    removes them.
  - `guild_job_change` (150): ChangeMemberJob `{characterId, jobId}`; the
    one-way alias (589) means the read-back IS the `ret_guild_job_change`
    push `{characterId, job, state}`.
- Registered-but-never-sent tags (138 `real_pvp_register`,
  276 `enter_single_exp_scene`) verified to have NO v235 call site (only
  Protocol.cs + SprotoType definitions) before recording their disposition.

## 2026-12-10 (revival sweep) — guild admin + ladder force-win coverage

- **`rank_pvp_other_player_die` (137) is the ladder force-win RPC**:
  `RankPVPLocalSceneManager.SuccessMission()` sends it with an EMPTY request
  when the zombie opponent dies (client class has NO fields — not the
  `{characterId, damage}` attack shape). The server now has an e2e test
  (`test_rank_pvp_other_player_die_force_win`) and a Mono scenario
  (`rank_pvp_zombie_die.json`) proving the win + tiantti_result +
  rank_pvp_reward pushes.
- **Guild membership admin coverage**: `req_seting_guild_appro` (173) is
  leader-only (member replies `{0:2}`); `guild_leave` (148) is only sent by
  NON-chief members (`Guild.CanLeaveGuild()` is false for `JOB_Chief`) and the
  server answers with the `ret_guild_leave` (565) push `{guildId, dismissTime}`.
  Multi-player python test in `tests/test_guild_actions.py`; the
  `guild_social_flow.json` Mono scenario drives the solo-reachable
  create + set-appro path.

## 2026-12-10 (revival sweep) — local_npc_die rob-car event wired

- **`local_npc_die` (307) is NOT the solo-copy NPC-death report only.** The
  v235 `CitySimController` ALSO uses it as the ROB_CAR / TARGET_ROB_CAR
  MISSION EVENT: after stealing a random car it sends `{type=2}`, after a
  target-car theft `{type=6}` (`isCurMissionTypeEnable(ROB_CAR/TARGET_ROB_CAR)`),
  with **no npcid**. Field 0 is the STRING npcid in `local_npc_die.request`,
  so the old `{0:<int>}` bounce here fed an integer into a string-slot
  (`read_string`) — the exact wire-class of bug that desyncs sproto. The
  handler now branches:
  - Rob-car shape (`{type=2/6}`, no npcid) → logged, acked EMPTY.
  - NPC shape with no matching world npc → acked EMPTY (never a typed-error
    frame), only real world-npc ids reach the kill/attack path.
- Tests: `test_local_npc_die_rob_car_event_acks_empty`
  (`tests/test_game_systems.py`) and the `rob_car_event.json` Mono scenario
  (307 fb ×2 → clean stream) registered as `test_rob_car_event_scenario`.

## 2026-12-10 (revival sweep) — guild city capture wired end-to-end

- **`enter_guild_city_scene` (322) is no longer an acked no-op.** Fixed the
  underlying disconnect: no server flow ever GRANTED a `guild_capture` node,
  so the claim path (`request_guild_map_reward(320)→690`) was unreachable and
  the city-capture subsystem was frozen at "every node unowned forever".
  - **Unowned nodes now list as capturable** — `guild_map_info` state 1 (was
    0, which made `GuildCityItemLogic.OnClickBtn` show the "can't do this"
    notice instead of the enter box). State 1 is the ENTER-button key per
    `GuildCityItemLogic.UpdateInfo`; owned nodes report state 2 with the
    claim/claimed rendering.
  - **Entering spawns the node's real defending guardian.** The node's
    `GuildCaptureData.NpcID` NpcData mob (registered via
    `economy.npc_kind_for_row`, real Lv/Hp/Damage) spawns on the current map
    with the battle board + `DurationTime` countdown, mirroring the
    guild-boss/demim guards.
  - **Killing the guard resolves the capture.** The killer's guild takes the
    node (`guild_capture` row, require_state 1) and the refreshed
    `ret_request_guild_map_info(689)` broadcasts to the main city so open
    panels repaint; members then claim `ShowRewardID` (320→690) once. A
    guildless killer respawns the guard instead.
  - Documented reconstruction: the event window (`Week/StartTime/DurationTime`
    gating) and the end-of-window top-5 `Rank1..5` DropID allocation are not
    replicated; kill-based capture is deliberate.
- Tests: `test_guild_city_capture_and_claim` + `test_guild_city_capture_requires_guild`
  in `tests/test_guild_battle.py`, updated node-state assertions in
  `tests/test_guild_city.py`, and the `guild_city_capture.json` Mono scenario
  (319→689 node decode, 322→npc_create+count_down decode) registered as
  `test_guild_city_capture_scenario`.

## 2026-12-10 (revival sweep) — push-tag wire-fidelity shippings

- **`rank_pvp_create_zombie_user` (544) emitted for the ladder fight.**
  `select_pk_character` (135) pushed only the empty `rank_pvp_start` (547);
  the client handler needs a FULL `SprotoType.character` for the opponent
  (`ObjInitPlayerData.InitData` -> `CreateZombiePlayer` + the
  `PVPBeforeStartRoot` pre-battle page with name/profession-pic/combValue).
  The server now pushes 544 with the picked card's character blob before 547.
  `encode_character_blob` gained a `comb_value`; candidate cards carry
  `profession`/`level`. Verified by the Mono `rank_pvp.json` scenario
  (`HasCharacter: true` decoded by the REAL Mono `character` decoder) and
  `test_rank_pvp_ladder_flow`.
- **`notice_guild_battle_rank` (676) broadcast after a round settle.**
  `_settle_guild_battle_round` now `broadcast_all {guildId}` to every online
  player — the client handler sets `PlayerCommonData.ChampionGuildId` and
  refreshes the champion crest on all player frames. Asserts:
  `test_guild_battle_round_resolution`.
- **`apply_join_state` (576) on the team leader's approve/reject verdict** so
  the applicant's pending badge clears (`RemoveApplyTeam`); **`update_queue_rank`
  (577) on the solo auto-match queue** — both via `server/handlers_team.py`,
  covered by `test_team_verify_apply_flow` / the Mono `team.json` scenario.
- **Full suite: 328 passed** (Python + Mono-sim scenarios) in ~8 min.

## 2026-12-13 (server) — combat/panel sweep + change_skill_index data-loss fix

- **BUG FIXED: `change_skill_index` (316) wiped the character's stored data.**
  `h_change_skill_index` wrote `set_char_data(char_id, {"skill_index": ...})`
  but `set_char_data` REPLACES the whole JSON blob — every skill-plan toggle
  deleted `title`/`refine`/`equip_quality`/welfare state. Now merges into the
  existing data first. Regression: `test_change_skill_index_persists` seeds a
  title and asserts it survives the toggle.
- **New sims (`tools/sim_client/scenarios/...`) all PASSED vs the original
  Mono client**, bringing covered handled tags from 150 to 162:
  - `combat_flow.json` — `accept_damge` (111, `List<acceptdamge>`
    {id,damage,skillId,effinfoId,cri}) rebroadcast as `show_damage_board`
    (511); `impact_npc` (298) sent with an EMPTY body (the request's single
    `type` field is never set by `ObjRagdollNPC`); `tutorial_finish` (306)
    and `change_show_type` (223) `{0:0}` acks decode from the request classes.
    PASSED=29 FAILURES=0.
  - `panel_flow.json` — `update_game_server` (7, sync server list),
    `change_skill_index` (316 fb, request field is `index`), `request_level_pack`
    (256 → ret_request_level_pack 644), `require_level_reward`/`receive_level_reward`
    (262/297, silent below level gates), `heart_beat` (218, echo decodes as its
    response class), `update_client_state` (280), `game_check` (308),
    `refresh_online_state` (281), `start_download` (269). PASSED=39 FAILURES=0.
- **Fixed pre-existing `test_map_and_line_helpers`**: it expected an `{0:0}`
  reply from `enter_new_map` (106) — that is exactly the client-desyncing ack
  removed in the 87f0321 fix (field 0 is the STRING mapInfoId). Now asserts an
  EMPTY body and switches to map `"1"` (map `"2"` is not a real MapInfoData id).

## 2026-12-13 (server) — ask_character_info full character_look + 4 sweep scenarios

- **WIRE BUG FIXED: `ask_character_info` (142) replied with a friend_info
  blob, not a character_look.** The client's `ask_character_info.response`
  field 0 is a FULL `SprotoType.character_look` (general/attribute/
  attribute_other/visual/equip/skills) — `RetAskCharacterinfo` dereferences
  `character.general.profession` and OtherPlayerInfoUILogic reads the equip
  map. Serving a friend_info blob made the client's `read_obj<general>` parse
  an int as an object length → sproto "invalid decode header" → the whole
  request went unanswered (sim: "no response within 14s"). `h_ask_character_info`
  now builds the full look with the target's real gear/skills/refine via
  `W.encode_character_look` (extended with equip/equip_attrs/refine/skills).
  pytest `test_friends_flow` updated to decode the character_look.
- **New sims (`tools/sim_client/scenarios/...`) all PASSED vs original Mono
  client:** `skill_use_flow.json` (102 with List<attack_list>, ret 508),
  `abandon_mission_flow.json` (114 → ret_abandon_mission 522, ret 0/2),
  `character_info_flow.json` (request_daily_mission 121 fb → send_daily_mission
  530 pushes; ask_character_info 142 sync with full character_look;
  enter_teleport_point 251 fb with {0:0} int ack that decodes cleanly).
- Tests: `test_skill_use_flow_scenario`, `test_abandon_mission_flow_scenario`,
  `test_character_info_flow_scenario`, `test_trip_flow_scenario`,
  `test_skill_use/abandon` in tests/test_sim_client.py.

## 2026-12-13 (server) — enter_new_map wire desync fixed + trip_flow sim

- **`trip_flow.json` sim (PASSED=27 FAILURES=0).** `enter_new_map` (106)
  through the ORIGINAL client: `TeleportPoint.cs` / `TeleportPointNew.cs` /
  `ActivityTipsRootLogic.cs` / `TutorialCarSceneManager.cs` all send it
  FIRE-AND-FORGET (`Send<T>`, no response class).
- **WIRE BUG FIXED: `{0:0}` ack on 106 desynced the client.** The server
  replied to the one-way enter_new_map with `{0:0}` pushed back on tag 106,
  which the client decodes as `enter_new_map.request` whose field 0 is a
  STRING (`mapInfoId`) — sproto threw `invalid pos.` on every teleport.
  `h_enter_new_map` now replies empty (the world switch is delivered purely
  by the follow-up aoi_add/npc_create pushes) and refuses unknown maps
  silently. Sweeps the reply-less scene_line switch (155, field `line_index`)
  and the invalid-map refusal.
- Tests: `test_trip_flow_scenario` in tests/test_sim_client.py.

## 2026-12-13 (server) — potion/rename/badge_merge swept; buy-container wire fix

- **`potion_flow.json` sim (PASSED=25 FAILURES=0).** `change_potion` (185)
  fire-and-forget (`PotionLogic.ClickSelectItem` sends the selected potion's
  `IndexId`); consumable buys land in ITEM_BACKPACK (containertype 2), the
  container `PotionLogic.GetTargetPotionItemLevel` reads the quick-use list
  from.
- **`rename_flow.json` sim (PASSED=23 FAILURES=0).** `re_name` (301)
  fire-and-forget (`ReNameRootLogic`); `ret_re_name` (680) `{name, state=1}`
  decodes through the original client.
- **`badge_merge_flow.json` sim (PASSED=26 FAILURES=0).** `badge_merge` (199)
  is the session-with-callback flow (`Send<badge_merge>(req, BadgeMergeResponse)`
  — one of the few we still send with a session); a fresh char cannot afford
  the 4x+100000-cash ladder merge so the request+response wire is validated
  through the state=2 (unmergeable) branch.
- **Container-routing fix (`_bag_container`, handlers.py).** `update_item`
  looks an index up in EXACTLY the container named by `containertype`
  (`update_item_handler` → `PlayerData.GetItemContainer(type)`), and the
  client keeps four separate backpacks (equip 0 / item 2 / badge 3 / fashion
  5). Shop buys and sells were pushing every non-equipment item as ITEM_BACKPACK
  (2), so a bought badge/fashion's update_item was silently dropped (only the
  full SYNC_* full-sync rescued it). `_bag_container` now routes bag
  update_items by ItemData type; tests: shop badge buy expect containertype 3.
- Tests: `test_potion_flow_scenario`, `test_rename_flow_scenario`,
  `test_badge_merge_flow_scenario` in tests/test_sim_client.py.

## 2026-12-13 (server) — attribute-inhert + consign-sale swept through the original client

- **`inherit_flow.json` sim (PASSED=31 FAILURES=0).** `attribute_inhert`
  (302) is FIRE-AND-FORGET on the real client: `EquipInhertRootLogic.
  OnClickInhertBtn` calls `Send<Protocol.attribute_inhert>(req)` with NO
  RpcRspHandler and `Protocol.cs` registers 302 with `SetRequest` but NO
  `SetResponse`, so the frame is a session-less TYPE push (`index1`/`index2`/
  `attribute_index1`/`attribute_index2`) and the result rides the
  `update_item` (525) pushes for the worn source (EQUIPPACK containertype 1,
  indexId `10000+slot`) + bag target (containertype 0, `gameitem.
  HasRandom_attri` true). Index semantics confirmed: the server rolls random
  attrs at 0-based `index`, the client's UI shows `index-1` and sends
  `CurSelectIndex+1`, so the wire value equals the server's stored index.
- **`consign_sale_flow.json` sim (PASSED=50 FAILURES=0).** `consign_sale_item`
  (186) happy path through the ORIGINAL client (`ConsignSellLogic.ClickSell`:
  fire-and-forget, `itemType = ItemData.ItemType` = 2 for equip):
  listing commits → `ret_consign_sale_item` (593, `success==0`, no gameitem
  when the stack fully leaves) → shows in `ret_consign_ask_my_items` (595,
  map keyed by listing id, `consign_items.1.itemId = "3"`) and the market
  browse `ret_consign_ask_items_info` (596) → `consign_cancel_sale` (187)
  returns it (594). Sink: after the 3000-cash Body Armor buy the 1000-cash
  commission is still affordable.
- Both scenarios decode through the client's own `read_map`/`read_obj` paths
  (`HasGameitem`/`HasRandom_attri`/numeric-key map expects) with zero wire
  failures. Tests: `test_inherit_flow_scenario`,
  `test_consign_sale_flow_scenario` in `tests/test_sim_client.py`.
- Runner note: DoRpc ignores a co-located `see` (if/else-if dispatch) — the
  follow-up `wait_pushes` must be its own step; same-tag waits share one push,
  so repeat-tag expects are split across steps.

## 2026-12-13 (server) — open-world NPC kill swept through the original client

- **`kill_npc_flow.json` sim (PASSED=26 FAILURES=0).** `attack_local_npc`
  (317, `request.damge` = the pushed `npc_attribute.id`, `effinfoId`
  STRING = skillId) ticks `show_damage_board` (511); a lethal hit
  broadcasts `local_npc_die` (307, `npcid`(0) = NpcData row STRING, `type`
  (3)) + `drop_item_info` (527, a FLAT body: `serverId`/`pos_x`/`pos_z`/
  `type`/`item`/`ownServerId` — body-wrapping it crashes the client's
  `drop_item_info_handler`, which dereferences `itemDataByID.Type`) and
  settles exp/gold/level via `aoi_update_attribute` (510). The drop push
  decodes live: `serverId=9001 pos_x=30000 pos_z=30000 item=<item>
  ownServerId=9001` (reproducible drop-wire run: `--scenario
  kill_npc_flow.json`).
- `test_open_world_kill_flow` (e2e, `tests/test_e2e.py`): real server +
  real encoder, loot roll forced via a `Random` subclass (deterministic —
  the handler path is the real `kill_npc`); asserts the death burst, the
  RepairMan gold/exp payout and both forced drops (items 1/2).

## 2026-12-13 (server) — copy-scene NPC-die wire fix; full copy + equip-enhance e2e sims

- **`single_copy_scene_npc_die`(127) wire fix (REAL client).**
  `CashSneakingSceneManager.OnNpcDie` assigns `request.characterId =
  objNPC.ServerId` (the pushed `npc_attribute.id`) and
  `request.npcdataid = objNPC.NPCDataID` (the NpcData row id STRING). The old
  handler checked wave membership on field 1 (a kind string, never a
  `WorldNpc.npc_id`) so EVERY copy kill was rejected and the copy froze at
  wave 1. `h_single_copy_scene_npc_die` now keys on field 0;
  REQUEST_SPEC `{0:"i",1:"s",2:"i",3:"i",4:"i"}` unchanged.
  Regression: `_npc_die_body` in `tests/test_pvp_dungeons.py`, and the
  bar-fight / wild-survive tests now send the correct shape.
- **Full copy run through the ORIGINAL client**
  (`tools/sim_client/scenarios/copy_complete_flow.json` +
  `test_copy_complete_flow_scenario`): `enter_copy_scene`(107) →
  `single_copy_scene_npc_die`(127, field 0 = saved `npc_attribute.id`) for
  every wave NPC → `next_wave`(515) → victory (`update_copyscene_info` 561 /
  `copy_scene_result` 552 / `show_reward_items_tips` 638), all decoded by
  the client's own sproto classes. PASSED=30 FAILURES=0 PUSHES=62.
- **Sim runner now supports `$var+N` offsets** in scenario request values
  (`tools/sim_client/src/ScenarioRunner.cs`), so consecutive-world-npc-id
  waves can be killed without hardcoding ids.
- **Equip-enhance e2e through the ORIGINAL client**
  (`tools/sim_client/scenarios/enhance_flow.json` +
  `test_enhance_flow_scenario`): story dialog missions 1001→1002 pay a free
  Body Armor (bag id 2), copy 906 clear drops the 3001 enhance material,
  `equip_enhance`(167) spends gold + material, and the upgraded item rides
  `update_item`(525). PASSED=47 FAILURES=0 PUSHES=109.
- **Environment note:** the sandbox lost mono mid-session;
  `sudo apt-get install mono-runtime mono-mcs` restored it (sim tests
  depend on it).

## 2026-12-13 (server) — guild-battle wire sweep; error acks keep ret_* shapes

- **Guild-battle flow driven by the ORIGINAL client**
  (`tools/sim_client/scenarios/guild_battle.json` + `test_guild_battle_scenario`):
  `guild_create`(146→567) then the whole weekly-war UI (285/289/288/290/287/
  291/295/286 → 662/666/665/669/663/667/673/677) decode through the Mono
  client with zero failures.
- **Fix: guild-battle ERROR acks must match the ret_* wire shape.** The
  no-guild/out-of-permission paths used `s.respond(msg,{0:<int>})`, which the
  `RESPONSE_ALIASES` deferral turned into a `ret_*` PUSH with an int where the
  ret class needs an OBJECT (`ret_guild_battle_info`/`_state`/`_score_info`)
  or an obj-LIST (`ret_guild_battle_member`/`_rank`) — the real client read
  the int as a length and desynced. Failure paths now push
  `encode_guild_battle_info(errno,…)`, `encode_guild_battle_score_info([])`
  or `encode_object_array([])`. Regression `test_guild_battle_errors_are_wire_safe`.
- **Disposed the 8 no-response-spec tags** (177/206 client-never-sent;
  545/547/548/549/578/670 server pushes decoded via the client request class)
  — `RESP=None` is correct, documented in AGENTS.md.
- **Inner-guild panels swept through the ORIGINAL client**
  (`tools/sim_client/scenarios/guild_inner.json` +
  `test_guild_inner_scenario`): notice(169)/member-info(170→581)/log(174→584)/
  donate(175→585)/skill(212→609,151→564)/star(293→671,294→672)/shop(171→582,
  172→583) all decode with zero failures. Also pinned down that
  `ret_open_guild_shop`(582) is the ONLY catalog transport — the client
  never sends `req_open_guild_shop`/`req_buy_guild_goods` (registered, no
  call sites).
- **Mailbox flow verified through the ORIGINAL client**
  (`tools/sim_client/scenarios/mail_flow.json` +
  `test_mail_flow_scenario`): `send_mail`(122)→`mail_update`(531) push,
  `mail_operation`(123) read/delete, `req_offline_chat`(168) offline
  re-delivery and the `send_mail_box`(284) GM form all decode with zero
  failures. Confirmed there is no mailbox-fetch RPC — the inbox is built
  purely from 531 pushes.
- **FIXED wire bug: `aoi_relife_player`(512) push nulled client movement.**
  `h_relife_player` shipped the nested revive blob as a `character`
  (`{id(0), movement(7)}`), but `aoi_relife_player.request` decodes it as
  `character_relife` where movement rides **tag 2**. Field 7 was read as
  unknown data → `character.movement` null → the client's revival placement
  silently broke. Blob now uses `{id(0), movement(2)}`; swept via the
  ORIGINAL client in `relife_flow.json`/`test_relife_flow_scenario`
  (`character.movement.HasPos == true`).
- **Tower ecosystem swept through the ORIGINAL client** (extended
  `tower_flow.json`/`test_tower_flow_scenario`): `enter_tower_copy_info`
  (204), free `tower_wipe_out`(208→607), `grant_tower_reward`
  (203→625 type/items/tower_info) and `tower_reset`(230→626 state bool) all
  decode via the client's dedicated ret_* classes; `stop_leave_copy`(250) is
  empty + reply-free.
- **Mission dialog + skill bar swept via the ORIGINAL client.**
  `mission_flow.json` drives the count=2 dialog mission through
  `update_misison_parm`(178)/`update_misison_complete`(182) with
  `sync_mission`(519) `map<string,ownmission>` pushes; `skill_flow.json`
  drives `skill_level_up`(130, skillId STRING) + `change_skill_position`
  (192) with `sync_skill_info`(540) pushes. 0 wire issues.

## 2026-12-13 (server) — request-only tags ack as STRINGS; full-flow wire sweep

- **Exhaustive audit** of every `s.respond(msg, {0: <int>})` at a tag that
  registers ONLY a request class (no client response class): 30+ reply sites
  were returning `{0: <int>}` where the request class's field 0 is a
  string/bool, which the original client decodes with that REQUEST class
  (NetReceiver `SetRequest`) and throws `read_string()` on — desyncing the
  session. All switched to `_ack` (`{0: str(status)}`), field echoes, or
  empty native streams:
  `skill_level_up`(130), `change_skill_position`(192), `copy_swipe_out`(232),
  `enter_scuffle_battle`(273), `enter_survive_batttle`(246),
  `enter_wild_boss`(201), `sign_bar_fight`(282), `enter_bar_fight`(207),
  `use_dance`(229), `buy_big_pack`(272), `enter_empty_scene`(451),
  `require_daily_active_reward`(265), `buy_invest_pack`(271),
  `require_invest_reward`(263), `req_guild_notice`(169), `mount_equip`(236),
  `mount_unequip`(237), `enter_multi_copy_scene_confirm`(222),
  `car_chase_result`(193, bool). (`use_skill_buff`'s field 0 is
  `read_unknow_data`, so int acks there are safe.)
- **RESPONSE_SPECS aligned** to the client request classes for those tags, so
  the harness decode mirrors the real client.
- `send_mail_box`(284) confirmed as the GM feedback form: reply `{0:""}`;
  mailbox content rides `mail_update`(531) pushes only.
- **Full sim sweep**: all 36 `tools/sim_client/scenarios/*.json` run through
  the ORIGINAL Mono client with `FAILURES=0`; `tests/test_sim_client.py`
  40 passed; full pytest 302 passed; `check_protocol_specs.py` 0 issues.

## 2026-12-10 (server) — Car shop & mount flow verified against the original Mono client

- New `tools/sim_client/scenarios/mount_flow.json` +
  `test_mount_flow_scenario`: the ORIGINAL assembly buys North Star, lists its
  mount_info, selects the default color and rides it — decoding
  `ret_buy_car_shop` (691), `ret_mount_info` (630) and `ret_mount_use_color`
  (632) with its own request classes.
- **Wire bug fixed in `h_buy_car_shop`**: the handler resolved the buy
  request as the shop GOODS id, but the real client sends the MOUNT id —
  `PlayerCarRootLogic.OnClickBuyBtn` sets `request.mountId = mCurMountData.ID`
  (CarData row id, e.g. "1001"); every real purchase was silently rejected
  (`state:0`). The handler now resolves by `car_id` first, keeping the
  goods-id match as a harness fallback. Regression tests updated to send the
  real mount-id wire (`{0:"1001"}` / `{0:"1002"}`) + a goods-id fallback case.
- **Default color persistence**: a mount's default color
  (MountData.DefaultColorId) is now persisted as owned/selected at purchase,
  so the car UI's first color click selects it without charging ingots (the
  blob already showed it as owned, so the client expected it free).
- **`unuse_mount(239)` get-off bug fixed**: the handler reused `set_using_car`,
  which kept `using_car == car_id` (and `set_using_car(None)` would even drop
  ownership), so the player could never dismount. New `db.clear_using_car`
  clears only `using_car`. `mount_flow.json` now rides (`use_mount(238)`,
  session-less `Send<Protocol.use_mount>()`) and dismounts through the ORIGINAL
  client; verified the two RPCs carry no session in NetLogic/NetSender and the
  server's responded `{0:0}` frame is silently dropped (no client crash).

## 2026-12-10 (server) — Map lines (update_line_state 568) wire bug fixed + verified

- **Real client confirmed `update_line_state(568)` is the reply shape.** The map
  UI opens with a session-less `request_line_state(219, EMPTY body)` and
  expects a `update_line_state` PUSH `{mapInfoId(s,0), line_count(i,1),
  line_states(il,2)}` — update_line_state_handler gates on
  `RunningMapIdStr == mapInfoId`. The old handler answered with the counts blob
  at TAG 0, which the client read as the mapInfoId STRING (garbage) and the
  line switcher never refreshed. Specs: `REQUEST_LINE_STATE: {}`,
  `UPDATE_LINE_STATE: {0:"s",1:"i",2:"ia"}`; `tools/check_protocol_specs.py` 0.
- **`config.LINE_COUNT` (default 3)** now rides enter_map so PlayerData.LineCount
  matches the line push; `change_scene_line(155)` moves the world player and
  repopulates AOI on both lines.
- `tools/sim_client/scenarios/line_state.json` (31 checks, 0 failures): the
  ORIGINAL assembly sends request_line_state, decodes update_line_state with its
  own class, then switches lines. Regression tests:
  `test_line_state_scenario`, `tests/test_game_systems.py::test_request_line_state_wire`,
  `::test_change_scene_line_moves_world_player`.

## 2026-12-10 (server) — First-buy (request_first_buy 259 / require_first_buy_reward 264) state machine verified

- `ret_request_first_buy (647)` now reports all THREE panel states: 0 (not
  purchased), 1 (eligible to claim after the first-buy pack IAP), 2 (claimed —
  was colliding with the claimable state after `require_first_buy_reward`).
- `tools/sim_client/scenarios/first_buy.json` (43 checks, 0 failures) drives
  the ORIGINAL client: fresh open (state 0) → `check_purchase(266)`
  `new_user_pack_999` (650 type 3 BIGSALE grants + eligibility) → re-open
  (state 1) → `require_first_buy_reward {ID:"1"}` → `ret_commercail_reward(650)`
  type 2 FIRSTBUY state 0 parm2="1" (ret_commercail_reward_handler closes the
  wait box, FirstBuyRootLogic.UpdateInfo, hides the sale button) → re-open
  (state 2). Regression tests: `test_first_buy_scenario` and
  `test_game_systems.py::test_first_buy_state_progression`.

## 2026-12-10 (server) — Enemy revenge (update_player_map_info 324 / gather_other_player 321) state semantics fixed + verified

- `update_player_map_info(324)` is sent WITH a callback (EnemyItemLogic
  OnClickRevengeBtn) and the response `{state(0), mapid(1 string), pos(2
  position)}` gates the revenge UI: EnemyRevengeRootLogic unlocks Trace/Warp
  on `state == 1` and shows #{103318} "not in big world" otherwise. The
  server now returns state 1 ONLY when the target is on a `MAPTYPE.BIG_WORLD`
  (MapInfoData Type=1) map — it previously always answered 0, so the revenge
  buttons stayed locked for every enemy.
- `gather_other_player(321)` (session-less, no response class) consumes the
  warp tool (5025) and warps the caller to the enemy via fresh enter_map +
  main_player_create; it now ALSO mirrors the client's own BIG_WORLD gate
  (a nobody-to-town warp is refused, tool kept).
- `economy.is_big_world_map(map_id)` added (reuses MapInfoData). Regression
  tests: `tests/test_gather_other_player.py` (5, incl. non-big-world denial +
  state semantics) and `test_enemy_revenge_scenario` — the ORIGINAL client
  decodes the 324 response (`state 0, mapid 11`) and fires a clean 321.

## 2026-12-10 (server) — PK mode (request_change_pk_mode 226) verified against the original Mono client

- New `tools/sim_client/scenarios/pk_flow.json` + `test_pk_flow_scenario`: the
  ORIGINAL assembly toggles PK mode 1 then 3 and decodes the server's
  `aoi_update_attribute`(510) repaint with its own class
  (`character.attribute_other.pkMode`, tag 16). 25 checks, 0 failures.
- Confirmed the request is session-less: DialogUILogic/TouXiangKuangLogic send
  `Send<Protocol.request_change_pk_mode>` with no callback; `h_request_change_pk_mode`
  persists `characters.pk_mode` (clamped 0..3) and pushes the 510 to the
  requesting + nearby sessions (no echoed-session reply). Regression test
  `tests/test_game_systems.py::test_request_change_pk_mode` pins the clamp.

## 2026-12-10 (server) — Storage pack flow verified against the original Mono client

- New `tools/sim_client/scenarios/storage_flow.json` +
  `test_storage_flow_scenario`: the ORIGINAL assembly logs in, buys a stack,
  `request_update_storagepack`s (139 → 550 push), `put_item_storagepack`s
  (140) and `take_item_storagepack`s (141), decoding every 550 refresh with
  the client's own `ret_request_update_storagepack.request` (`read_map` on
  `gameitem.indexId`).
- `REQUEST_SPECS`: `PUT_ITEM_STORAGEPACK`/`TAKE_ITEM_STORAGEPACK` now `{0:"i"}`
  (single `indexId`, the real request class has no count field). PUT resolves
  the backpack row index to its item id; TAKE uses the storage row's indexId
  (= item id) directly. Handler state `{0:0}` ok / `{0:2}` rejected; each
  mutation pushes the 4-container sync + a fresh 550.
- `run_sim_client.py`: a failing scenario now dumps the server's last 8 KB of
  stderr (server terminated first so the stdout pipe drains).

## 2026-12-10 (server) — Leaderboard (ret_top_rank_list 598) verified against the original Mono client

- New `tools/sim_client/scenarios/rank_list.json` + `test_rank_list_scenario`:
  the ORIGINAL assembly fire-and-forgets `request_top_rank_list` (191, the
  protocol registers NO response — PlayerRankInfoRootLogic.OnClickRankType
  uses `Send<Protocol.request_top_rank_list>`); the server's type-only
  `ret_top_rank_list` (598) push decodes through the client's own
  `sort_items`/`sortType` request class. FIGHT/LEVEL boards carry the fresh
  character; LADDER is a well-formed empty list.

## 2026-12-10 (server) — Damage board verified against the original Mono client

- New `tools/sim_client/scenarios/damage_board.json` + `test_damage_board_scenario`
  in `tests/test_sim_client.py`: the ORIGINAL Assembly-CSharp.dll logs in,
  `map_ready`s, decodes the `npc_create` burst (learning the NPC's server id
  — 9001+, not the kind row id), sends `attack_local_npc` and decodes the
  server's `show_damage_board` (511) object-array reply. Proves the 111→511
  fix produces bytes the real client handles.
- Sim page: scen requires `map_ready` first when `ATG_GATE_HANDOFF=0`; the
  player object only joins the world on `h_map_ready`.

## 2026-12-10 (server) — Damage-board wire fix (111 -> 511)

- **Every server-authored damage popup was broadcast at tag 111
  (`accept_damge`) — which the v235 NetReceiver has NO handler for.** The
  client only wires `show_damage_board` (511); tag 111 is a client→server
  batch report (SkillLogic sends it each hit loop). So on a real client the
  PvP hit popup, the NPC counter-hit popup and the 111-batch rebroadcast
  were all decoded-then-dropped — no damage numbers ever rendered.
- All three now broadcast `SHOW_DAMAGE_BOARD` (511) with an object array of
  `acceptdamge` at tag 0 (`encode_damage_board`). Tests:
  `test_player_vs_player_attack_syncs_hp` asserts the board's acceptdamge
  (target id/damage) and that 111 is never emitted;
  `test_npc_counter_attack_uses_damage_board_push`; 
  `test_accept_damage_batch_rebroadcast_as_damage_board`.

## 2026-12-10 (server) — Team random/PVP matching sweep (138/548/549/610)

- **`real_pvp_register` (138) is no longer a no-op.** The handler toggles the
  live 1v1 queue (`server.real_pvp_queue`, FIFO per `{state}`) and, when a
  second player joins, pairs them immediately, pushing the empty
  `real_pvp_state`(548) + `real_pvp_start`(549) to each. Those are the two
  pushes the v235 NetReceiver wires for live PVP (`real_pvp_start_handler`
  calls `SceneManager.StartGame`); they were never exercised before. Dropped
  sockets are removed from the queue in `on_disconnect`.
- **`random_select_ok` (610) fires on every successful auto-match.** The
  random-select team matcher formed/joined teams but never pushed 610 — whose
  handler closes the matching wait and opens `TeamRootNew` — so on a real
  client a matched player stayed stuck in "searching". Emitted now for a
  teamless player placed into a matching team, for both partners of a solo
  pair, and for every solo player drained by a leader's active match, with
  the goal `{id(str), type1(int)}`.
- Tests: new `test_real_pvp_register_matches_pair` (FIFO pairing, empty
  548/549 bodies, leave without matching); `random_select_ok` assertions
  added to the solo-pair and leader-drain team tests.

## 2026-12-10 (server) — AOI in-world broadcast wire fixes (505/506/507/513)

- **Every in-world visibility push was double-encoded and silently dropped by
  the v235 client.** `aoi_add` (505), `aoi_update_move` (507) and
  `aoi_stop_move` (513) take a single object at field 0
  (`read_obj<character_aoi>` / `read_obj<character_aoi_move>`); the server
  called the encoders — which already return the FULL `{0: object}` body —
  and then wrapped the bytes AGAIN as `{0: <bytes>}`. The client's decoder
  met a nested envelope whose tag-0 value was a blob and threw
  "read invalid integer size", aborting the frame. Result: a second client
  on the same map never spawned (505 dropped), never moved (507 dropped),
  and was never removed (506 dropped). `aoi_remove` had the same shape bug in
  `World.leave`: it wrapped a `{0: char_id}` OBJECT, so the client read the
  2-byte object length as `characterId` and removed the wrong id.
- Fix: `server/world.py` gains `broadcast_raw(map_id, tag, body_bytes,
  exclude)` mirroring `Session.push_raw`; all 11 `AOI_ADD` sites in
  `handlers.py`/`handlers_pvp.py` plus `h_move` and `World.leave` now push
  the pre-encoded body verbatim (or a bare integer for 506).
- New `aoi_stop_move` relay: `h_move` broadcasts 507 only while
  `moving=true`; a frame with `moving=false` broadcasts 513 so observers
  interrupt the ghost's movement (507's handler only queues waypoints).
- Tests: `test_world_entry.py` — `test_aoi_add_uses_character_aoi_blob`
  decodes field 0 directly as character_aoi; + `test_aoi_remove_field0_is_bare_integer`,
  + `test_aoi_update_move_body_is_single_wrapped`,
  + `test_move_relays_stop_as_aoi_stop_move`. **270 passed** (247 s).

## 2026-12-10 (server) — PVPLog & guild-log wire shapes (one-way 211, 546 push)

- **`request_rank_pvp_history` (211) was replying with an echoed-session
  frame whose field 0 was an OBJECT ARRAY.** The v235 client has NO response
  class for 211 (the coverage doc marked resp `–`); it waits for the
  `rank_pvp_history` (546) PUSH instead (`rank_pvp_history_handler` closes
  the wait box and feeds `PVPLogUIRootLogic.UpdataLogList(request.logs)`).
  The handler now PUSHES 546 with `{0: "sa"}` — a string list of
  `"<text>^<unix-sec>"` lines (PVPLog `GetLogs` splits on `^` and parses the
  LAST field as `LongToDateTimeLocal` seconds). History is stored as plain
  log lines (`append_pvp_history` no longer stores wire objects); the
  `^<sec>` suffix is appended on read from `created_at`. `RESPONSE_SPECS[211]
  = None` + a `RESPONSE_ALIASES` entry, matching the `enter_copy_scene`
  one-way convention.
- **Guild log entries were missing the required `^<sec>^` tail.**
  `GuildLogUIRootLogic` reads the timestamp from `array[Length-2]` after
  splitting on `^` (and the text from `array[0]`), so a bare `"Bob founded
  the guild"` line rendered NOTHING (every entry is dropped by `GetLogs`).
  `h_guild_log` now emits `"<text>^<sec>^"` per row (still human-readable,
  still passes the existing substrings in `test_guild_economy.py`).
- Tests: `test_pvp_dungeons.py` history assertion now waits for the 546 push
  and checks the `text^stamp` layout; guild-log test pins the 3-part line.
  `check_protocol_specs` 0 issues; coverage doc regenerated.

## 2026-12-10 (server) — concurrent-login cap (`login_max_count`/578)

- **`config.MAX_ONLINE` login gate.** The original server pushed
  `login_max_count` (578, empty body) when it was at login capacity; the
  client's handler shows the `#{200063}` "too many players on this server,
  please wait" notice. The server now counts live TCP connections
  (`GameServer.online_count`) and, when `online_count > MAX_ONLINE` at
  `h_login`, pushes `login_max_count` and drops the session without
  answering the login (the login never completes). Default
  `MAX_ONLINE=None` = unlimited so ordinary operation is unchanged.
  `check_protocol_specs` uncovered types 157→156; new test
  `test_login_max_count_caps_concurrent_logins`.

## 2026-12-10 (server) — server announcement (notice/529)

- **`notice` (529) push wired.** The v235 client registers it in NetReceiver
  and feeds `{notice(0): string, repeate(1): bool}` into
  `NoticeLogic.AddNotifyData` — the same scrolling-announcement UI as the
  unlock-level prompts. The server now has `NOTICE=529` in
  `server/protocol.py` (response spec `{0:"s",1:"b"}`) and
  `world.broadcast_notice(text, repeate)` pushes it to every online player.
  Wire test pins the round-trip against the client's `notice.request` shape
  plus an end-to-end broadcast to an in-world player. The audit's
  "uncovered client types" drops 158→157.

## 2026-12-10 (server) — real BaseLvData EXP curve

- **Level-ups now follow the APK's `BaseLvData.Exp` per-level curve instead
  of the placeholder `1000 * level`.** `ExpLineRootLogic.UpdateExpVal` divides
  `CurEXP` by `DataManager.GetLevelDataByLevel(Level).Exp`, so each level's
  threshold is the table row's `Exp` value (1→2 = 400, 2→3 = 720, …, capped at
  the table's 80 rows via new `config.MAX_LEVEL`). `db.add_exp` returns the
  residual exp, moves the character's base HP to the new level's real
  `BaseLvData` value while preserving the equipment-granted surplus
  (`max_hp - base(level).hp`), and full-heals on each level-up (was +10 hp).
  Env override `ATG_MAX_LEVEL`. New `tests/test_exp_curve.py` pins the curve,
  sub-threshold preservation, gear-surplus HP, and the cap.

## 2026-12-10 (server) — online-mission kill progression actually advances

- **Bug fix: in-world kills now advance the accepted online mission.**
  `_bump_online_mission` returned early while `mrow["state"] != 1`, but
  in-progress mission rows store state **0** (state 1 = COMPLETE), so the
  count never moved and the mission could never complete via play. It now
  skips only `state == 1` (a finished mission). New end-to-end test
  `test_online_mission_kill_advances_in_world`: accept → enter scuffle →
  kill the spawned real 41011/42031 target NPC → `set_mission_param(524)`
  progress push + DB progress bump. `test_online_mission_kill_bump_then_claim`
  seeds state 0 (the in-progress representation).

## 2026-12-10 (server) — battle-info damage board (231/220/627)

- **`request_battle_info(231)` / `start_battle(220)` / `ret_battle_info(627)`
  registered + implemented.** BarFight/GuildBoss/WildBoss scene managers poll
  231 every ~2 s while the fight UI is up and render `ret_battle_info(627)`
  {`battle_info`{`damage_list`, `my_rank`, `my_damage`, `all_damage`,
  `lastKill`, `end_time`}, `type`} in MultiRankSmallRootLogic (type 4 = bar
  fight, where the client sorts/truncates the list and derives the own rank;
  other types read my_rank/my_damage directly). Both requests are empty; 231
  is answered by the 627 push and 220 is a one-way marker with **no** client
  response class (echoing would desync — same rule as 283/slot machine).
- **Server-side battle board** (`server/battle_board.py`, `GameServer.battle`):
  a per-activity in-memory damage ledger. Bar-fight kills confirmed via
  `single_copy_scene_npc_die` credit the killer with the killed NPC's real
  `NpcData` HP; wild/guild boss scenes seed participants on `enter_*` and
  also credit a boss/guard kill (its npc id rides the session's
  `battle_targets`) with the NPC's real HP through the `attack_local_npc`
  kill path. The board serves `my_rank/my_damage/all_damage/lastKill/end_time`
  — scored-kill data is real; per-kill boss damage (the client never reports
  PvE damage on the wire) is documented as a reconstruction.
- Tests: `test_bar_fight_battle_info_board` (bar fight) +
  `test_wild_boss_info_and_enter` extended (wild boss board + boss-kill
  credit).

## 2026-12-10 (server) — multi-tower floor reward claim (283)

- **`open_multi_tower_reward(283)` upgraded from an empty ack to a real
  handler.** It claims one multi-tower floor's reward box straight from the
  client's own `MultiTowerData` table: `index` 0/1/2 select `DropIDBox1/2/3`
  and index 3 the `SpecialDropId` of the `floor` row; the box's ShowRewardData
  is granted exactly once (claim persisted as `mtower_box_<floor>_<index>`)
  and pushed via `SHOW_REWARD_ITEMS_TIPS(638)`. No session reply is ever sent
  (283 has no client response class — any echo would desync the client, same
  rule as the slot machine). Invalid floors/empty boxes grant nothing.
  `test_multi_tower_reward_claims`.

## 2026-12-10 (server) — tower wipe-out + copy-scene reward frames

- **Tower (终极挑战) end-to-end** from the real `TowerData` table (80 floors,
  every-5th special floor): `request_tower_copy_info(202)`/`enter_tower_copy_info(204)`
  → push `ret_request_tower_copy_info(606)`; `continue_tower_copy(205)` deploys
  the next floor; `tower_wipe_out(208)` free (state 2) or diamond-paid with a
  countdown (state 1, Σ ExistTime/60 = the client's curNeedDiamond); 
  `grant_tower_reward(203)` pays the real per-floor ShowRewardData (type 0 = block
  aggregate `[paid_floor..floor)`, type 1 = special floor) via `ret_grant_tower_reward(625)`;
  `tower_reset(230)` diamonds once/day. Test: `test_tower_climb_and_rewards`.
- **`copy_scene_result(552)` now pushed** — was missing entirely, so a real
  daily-copy clear left the client wait box open. Manual clears push `{subType,
  id, win, gradeFlag, grade, items}` (→ StarRewardPage); `copy_swipe_out` pushes
  it with the swipe flag + items (→ equip-dungeon MissionPassShow). The 552 spec
  was corrected to the client REQUEST class `{id string, win bool, items List<item>}`
  (was int/int/int). Tests: `test_copy_scene_full_dungeon_run`,
  `test_copy_swipe_out`.

## 2026-12-10 (server) — online missions (scuffle pane, Class-7 kill missions)

- **Online missions end-to-end**, driven by the REAL OnlineMissionData /
  MissionData / MissionRequireData / ShowRewardData tables and the decompiled
  scuffle pane flow (`NewActivityInfoRootLogic.UpdateScuffleInfo`). The scuffle
  copy scene 1201 now carries the day's rolled mission in its copyscene_info
  `str` (OnlineMissionData id) + `state` (0 idle / 1 accepted / 2 complete);
  `economy.roll_online_mission(level)` does the weighted pick by level band
  (74 rows), `MISSION_REQUIRE` supplies the RequireNum kill count.
- **accept_mission{missionId, onlineId}** routes the onlineId (field 1) to the
  online-mission state machine: it accepts the Class-7 mission, flips copy
  state to 1, and pushes `ret_accept_mission` **with field 3 = ownmission**
  whose `parm[1]` carries the numeric OnlineMissionData id — the v235 handler
  `AcceptMissionSuccess(request.mission)` copies parm into the mission and
  `CompleteMissionSuccess` reads parm[1] back for the MissionPass reward
  popup. The regular accept path now sends the same field-3 blob (previously
  it would NRE the client at accept on dataVersion >= 184).
- **Kill progression + auto-claim**: `h_attack_local_npc` bumps the accepted
  mission when the killed NPC's NpcData row id equals the Class-7 Target,
  pushing `set_mission_param` progress and, at RequireNum,
  `set_mission_state`=COMPLETE. Class-7 missions auto-send `complete_mission`;
  `h_complete_mission` pays the real ShowRewardData reward and finishes the
  row.
- **refresh_online_misison(309)** re-rolls for `HangupMissionCost` GOLD (=
  ingots), dropping the accepted mission and pushing a fresh
  sync_copyscenes_info list. `abandon_mission` on an active online mission
  flips the pane back to idle.
- **The scuffle map now spawns the mission target.** `h_enter_scuffle_batttle`
  registers a WorldNpc kind per real NpcData row (`economy.npc_kind_for_row`)
  and spawns the accepted mission's Target NPC (41011 Jorro on map 1201,
  42031 Lord Blake on 1202) so the Class-7 kill count advances in-world;
  corpses lazily respawn on the next attack for multi-kill missions.
- Specs: `REFRESH_ONLINE_MISISON=309` (request `{}`, no response class);
  `RET_ACCEPT_MISSION` += `3:"o"`. `MissionRequireData` joined the
  extraction set. 9 new/integrated scuffle+online tests (roll visibility,
  accept/abandon parm wiring, ingot-costed refresh, kill-bump + claim payout,
  per-character isolation, target spawn in the scuffle); full suite 223
  passed.

## 2026-12-10 (server) — slot machine faithful to v235 + storage-pack push fix

- **Slot machine now matches the real client semantics.** Spins cost
  DIAMONDS (SlotAutoData ID 1 = 100 diamonds, `MONEY_TYPE.DIAMOND`); every
  spin rolls a SlotData outcome whose ShowRewardID resolves to the real
  ShowRewardData items, grants them immediately, and replays them in the
  ret_spin_slot(634) `slot_items` map (uuid -> {uuid, ID, items}). Free spins
  bank in `slot_free_spins` and cover tier-1 rolls first. The pity sum reward
  grants `slot_sum_bonus_items` every `SumMaxLimit` (10) spins via
  ret_slot_sum_reward(635), and `SlotData` rows 1-3 are jackpot-weight rows.
  `tools/extract_data_tables.py` now extracts `SlotData` + `WildBossData`
  into `game_tables.json`.
- **Retag wire model enforced for slot/other one-way tags.** The v235 client's
  NetReceiver registers ONLY 633/634/635 ret handlers; `request_slot_info`,
  `spin_slot`, `request_slot_sum_reward` and `request_slot_reward` have NO
  response class, so the handlers answer with pushes only and never echo a
  session (a bare request-tag frame would be dropped/error). Verified by the
  Mono sim-slot scenario (37 steps, `PASSED=53 FAILURES=0`) and the rewritten
  `test_slot_machine_spin_and_pool`.
- **`request_update_storagepack(139)` now pushes `ret_request_update_storagepack
  (550)`** (gameitems map keyed by indexId) instead of an undecodable echo on
  139 — the client only decodes the 550 push (no response class at 139), so
  the storage panel previously stayed empty. Dead `s.respond` echoes removed
  from `h_req_level_reward`, `h_request_retrieve_info`, `h_request_sign_week/
  30_day_info` (all push-answered tags). New test
  `test_request_storagepack_pushes_ret`.

## 2026-12-10 (2nd, device) — second boot-stuck failure mode: live-server DB clobbering

- **A second "stuck at boot/login" failure mode found and fixed.** The
  published (device-facing) server was started WITHOUT `ATG_DB_PATH`, so it
  shared the repo-root `atg_server.db` with every test/sim run. Each
  `run_sim_client.py` spawn sets `ATG_FRESH_DB=1`, which `unlink()`s that DB
  out from under the live server's open sqlite handle → the handle goes
  **read-only** (`sqlite3.OperationalError: attempt to write a readonly
  database` inside `verify_account`'s `last_login` UPDATE) → the phone's
  `verfiy` never gets a reply → stuck at login. The live server now runs with
  an isolated DB (`ATG_DB_PATH=/tmp/atg_live.db`) and the full
  visitor→verfiy→login cycle was verified BOTH locally and through the public
  tunnel (`FULL LOGIN OK`, `state=0`, `dataVersionCode=235`).
- Documented in AGENTS.md as a CRITICAL operational rule for any published
  server.

## 2026-12-10 (device) — boot-stuck fix + slot machine scenario

- **Device boot-stuck fixed (root cause: dead pinggy ingress).** Free pinggy
  round-robins ingress IPs; the DNS answer (`free.pinggy.io`) often resolves
  to a blackholed IP (e.g. `172.235.48.89` drops SYN), so the client's first
  `ConnectToServer` hangs forever on the boot/update screen. `tools/
  publish_server.sh` now probes reachable ingress IPs (resolved + known-good
  fallbacks), creates the tunnel on the first working one, and AUTO-PATCHES
  `tools/frida/atg_redirect.js` `TARGET_IP/TARGET_PORT` to the live endpoint
  so a re-push always points at the current tunnel. `openssh-client` is now a
  hard requirement of the publish step.
- **atg_redirect.js now fails rewritten connects fast.** `connect()` is
  replaced with a non-blocking connect + `select()` wait bounded by
  `CONNECT_TIMEOUT_MS` (15 s): a dead ingress returns ETIMEDOUT instead of an
  infinite hang, so the client shows the offline dialog and lets the user
  retry instead of freezing on the first screen. TARGET updated to the current
  live endpoint `104.128.228.141:34027`.
- **Slot machine scenario + test** (`tools/sim_client/scenarios/slot.json`,
  `test_slot_scenario`): request_slot_info(242)→633, spin_slot(243)→634,
  request_slot_sum_reward(244)→635 decoded by the ORIGINAL client — the
  machine-state `slot_info`, the 31-row `slot_datas` map (keyed by row ID,
  last row "9999"), the reel map and the sum-reward items list.
- **Slot handler fix (was the "flake"):** `h_request_slot_sum_reward` returned
  `{state:2}` WITHOUT pushing ret_slot_sum_reward(635) when the pool was 0 —
  but the real client opens a 10 s wait box tagged 244 that ONLY closes on the
  635 push (NetReceiver registers 633/634/635; there is NO response class for
  242/243/244/249). A random pair/triple win left the pool at 0 (`max(0,
  cost-payout)//10`), so the claim UI would hang and the original-client sim
  failed ~10% of runs. The handler now ALWAYS pushes 635. `h_request_slot_reward`
  (249) is fire-and-forget with no client decoder, so it no longer replies at
  all. The slot scenario is deterministic now (15/15 runs pass; full suite
  227 passed, 0 skipped).

## 2026-12-10 (night) — original-client sim harness fully wired; rank-PvP wire bug fixed

- **Mono harness now runs in this environment** (`mono` installed, pre-built
  `tools/sim_client/bin/` used). All 9 `tests/test_sim_client.py` tests that
  were skipped (real `Assembly-CSharp.dll` under Mono) now PASS, so the entire
  suite is green **without skips**.
- **Six existing scenario files were not wired into pytest** (friends,
  login_and_spawn, signin, team, welfare, guild) — now each has a dedicated
  test asserting the specific original-client decode lines (friend
  map/list pushes, the spawn burst, sign-in reward + info pushes, team
  lifecycle pushes, welfare/activity/vip maps, guild city/domin/boss maps).
- **New `rank_pvp.json` scenario + `test_rank_pvp_scenario`**: the full ladder
  round-trip (133→542 picker cards + rankPos, 210→541 ladder data,
  134→543 top list, 135→547 start, 136→545/551 win resolution) driven through
  the ORIGINAL client request/decode classes.
- **Real wire bug fixed** (`rank_pvp_player_attack`): the handler read field 0
  as the damage value, but the client's `SprotoType.rank_pvp_player_attack`
  is `{characterId(0), damage(1)}`. The real client's attacks used the target
  id as damage (instantly one-shotting opponents) while 99999-damage sim
  attacks never killed level-80 rivals. Now field 1 is read (fallback to
  field 0 for legacy tests). `test_rank_pvp_ladder_flow` updated to send the
  client-faithful `{0: target, 1: damage}`.
- **Full pytest suite: 226 passed, 0 skipped** (~5 min incl. Mono runs).

## 2026-12-10 (evening) — one-way ret_* reply model, full suite green

- **One-way requests are answered ONLY by their ret_*/sync_* push, never an
  echoed session frame** (the v235 client silently drops echoes for tags that
  have no `response` class). `Session.respond` now defers the reply body and:
  - a handler that pushes its real ret_* reply this cycle wins (no duplicate
    frame — fixes the double-send that previously emitted a blank ret ahead of
    the real one, e.g. `RET_BUY_GUILD_GOODS`);
  - a bare error-state ack is flushed as the ret push only when its field 0
    matches the ret's field-0 wire kind (an int errno is never templated onto an
    object/array-first ret, which would desync the client sproto decode);
  - an empty ack emits nothing (safe for no-op paths — the client wait box
    times out instead of decoding a blank object).
- **Test harness `Client.rpc()` race-resolves aliases**: when
  `RESPONSE_ALIASES[tag]` exists it waits for that ret push instead of a
  session echo, so every one-way request test now drives the real reply shape.
- **Handlers audited against the client ret classes** (guild create/join/donate/
  shop/skill/star, guild battle/city/map, pvp tower/slot/spin, wild,
  title/daily-active/activity/vip/dance/invest/retrieve/sign, shop, line
  state): each pushes the schema-exact ret (state + payload fields) on success
  AND error paths.
- **Milestone-7 wire-type audit (0 issues) still passes**; full pytest suite:
  **210 passed, 9 skipped**.

## 2026-12-10 — Inherit system + full client-tag handler coverage

- **Equipment "inherit" (transplant attribute) system** from the decompiled
  `GameItem.InhertAttribute`/`GetInhertPrice` + `EquipInhertRootLogic.cs`:
  - `equip_inhert` (184), `attribute_inhert` (302), `weapon_inhert` (305)
    implemented. `attribute_inhert` is the real in-game path (choose a
    random attribute, move it to the target piece, pay the gold fee);
    `weapon_inhert` enforces weapon-only recipients.
  - `game_data.inherit_price()` replicates `GameItem.GetInhertPrice`
    (QualityData.EquipInherit / WeaponInherit by tier).
  - Attribute slots are validated BEFORE the gold check (fixes the "insufficient
    gold" reply race: state 2 = bad slot, state 3 = not enough gold).
  - Tests: `tests/test_inhert_attrs.py` (valid move + fee, bad slot, no gold).
- **Audit: every client→server request tag now has a handler.** After the
  inherit work the audit showed 7 residual tags; each investigated against the
  decompiled client and disposed of:
  - `enter_empty_scene` (451) — REAL: `ActivityPoint.cs` SHOP_GATE interiors.
    Implements `h_enter_empty_scene` (map switch like `enter_new_map`,
    validated against the real `MapInfoData` id set, reply `{0:state}`).
  - `real_pvp_register` (138), `open_multi_tower_reward` (283),
    `request_guild_reward` (196), `equip_inlay` (304),
    `enter_single_exp_scene` (276), `use_dance_sound_box` (314) — registered
    in the v235 client's protocol table but have NO decompiled call site. They
    are bound to `h_noop` (empty ack) so an errant send can never drop the
    session, with REQUEST_SPECS added so the wire decode never raises.
  - `tools/audit_protocol_coverage.py` now also prints the no-body/no-handler
    tag list (12 tags, all server→client pushes).
- `tools/check_protocol_specs.py`: 0 issues. Audit: **0** client→server
  request tags missing a handler (was 9). Full suite: 208 passed, 9 skipped.

## 2026-12-10 — Big-pack shop flow (big sale / mystery shop)

Wired the big-pack shop end-to-end from the decompiled `BigPackPageLogic.cs`
/ `ShopBigSaleRootLogic.cs` / `MysteryShopRootLogic.cs` + `BigPackageData`
(39 rows):

- `request_big_pack` (260) and `request_special_big_pack` (274) now fire the
  `ret_request_big_pack` (648) / `ret_special_big_pack` (656) pushes. The
  client opens a 10 s wait box (tags 260/274) BEFORE sending and only closes
  it from those pushes, so the handlers answer with the pushes, no reply
  frame. Each push carries one `special_big_pack` blob per eligible
  `BigPackageData` row (`{ID,state,remain_times,end_time}`); the panels
  filter by their own SellType and `state != 0` (see `WelfareData.SetBigPack`
  / `BigPackRootLogic.Reset`).
- `buy_big_pack` (272) now purchases the real `BigPackageData` pack: deducts
  `PriceType`/`PriceCost` currency (1 = gold bars, 2 = diamond; never the
  IAP-only SellType 0 rows, which have no currency price and ride billing
  instead), marks the pack bought (progress `bigpack_bought_<id>`), grants the
  profession-specific XD/QJ/NQ item set + ItemID5 via
  `SHOW_REWARD_ITEMS_TIPS` + `SYNC_BACKPACK_ITEM`, then re-pushes 648/656 so
  the panel greys out the sold pack. Repeated buys return errno 3.
- `economy.big_package`/`big_package_items`/`big_package_eligible` replicate
  the table transform (SellType, PriceType/PriceCost, LevelMin/Max, the XD/QJ/NQ
  reward columns); recharge-gated packs are withheld (no billing in the sandbox).
- `economy.big_package_shippable` drops the corrupt designer-note rows whose
  grant items don't resolve in `ItemData` (`紫装备` has no items, `蓝装备`/
  `卖时装！` reference ids 1000/10000) — the client renders pack icons via
  `DataManager.GetItemDataByID` and crashes on a null row. `_special_big_pack_blobs`
  only ships shippable rows (36 of 39); level-1 eligible pushes are
  `2,3,7,1,4,601,606`.
- Original-client proof: `scenarios/big_pack_flow.json` (runs its server at
  `ATG_START_LEVEL=1` via the scenario `env` override) walks a fresh account
  through both list pushes, funds 100 diamonds via 16 rewarded ads, and buys
  pack 601 for 99 diamonds — the ORIGINAL client decodes every `special_big_pack`
  (ID as STRING field 0, so multi-byte ids 601/606 work) and sees `state` flip
  to 1 in the re-pushed lists. `tests/test_sim_client.py::test_big_pack_scenario`.

IAP (`check_purchase` 266) and the first-buy gift flow were wired on top:

- `check_purchase` (266) — posted by `GameManager.PurchaseInfoToServerToVerify`
  after a successful store billing with the
  `productId#packageName#token#payload` four-string body. The sandbox has no
  billing, so a matching `BigPackageData` `ProductId` SKU pays out immediately:
  mark bought, grant the profession XD/QJ/NQ set + ItemID5, re-fire the 648/656
  pack lists, and ack via the `ret_commercail_reward` (650) push
  (`CommercailTYPE.BIGSALE`, items List<item> with quality) that
  `ret_commercail_reward_handler` uses to close the 266 wait box and consume
  the store token. Re-posting a consumed SKU acks state 0 without re-granting.
- `request_first_buy` (259) → `ret_request_first_buy` (647) `{ID, state}`
  (state 1 once any IAP/diamond pack was bought; gates FirstBuyRootLogic).
  `require_first_buy_reward` (264) → `ret_commercail_reward` (650) with
  `CommercailTYPE.FIRSTBUY`, granting the real `FirstBuyData` row 1
  profession set + shared slots (gold 1001 x88888, ingot 1002 x666, 5012 x3,
  9002 x20), one-shot.

Coverage: handlers **215**, request specs **183**, response specs **166**,
`check_protocol_specs.py` 0 issues. New tests:
`test_check_purchase_iap_grant`, `test_first_buy_request_and_claim`
(tests/test_pvp_dungeons.py). Full suite **197 passed, 9 skipped**.

## 2026-12-10 — Bar-fight time activity (M19)

Wired the bar-fight time activity end-to-end from the decompiled
`DailyActivityUIRootLogic` flow + `TimerActivityData` row 1:

- `activity_info` (type 4, ID "1") is now pushed with `ret_request_activity_info`
  in addition to the four existing dev rows. Its per-player State renders
  0 (countdown) → 1 (sign-up open) → 2 (fight open / signed today).
- `sign_bar_fight` (282): persists the daily enrollment
  (`progress` key `bf_sign_1` = day); the client's local flag and the next
  619 push agree.
- `enter_bar_fight` (207): starts the bar brawl via the survive wave
  machinery — `NPC_CREATE` + `COUNT_DOWN`; kills ride
  `single_copy_scene_npc_die`; the run ends client-side via
  `leave_copy_scene` (no `bar_fight_finish` tag exists).
- `request_bar_fight` (206) registered (never sent) and `bar_fight_notify`
  (659) added as a server-push spec the server never emits.

Coverage after: handlers **210**, request specs **173**, response specs **163**,
unhandled client→server (<500) **15**; `check_protocol_specs.py` 0 issues;
test suite **193 passed, 9 skipped**. New test: `test_sign_and_enter_bar_fight`
(tests/test_welfare.py); `test_activity_info_panel` now expects 5 activity rows.

## 2026-12-10 — Welfare/minigame handlers (M18)

Wired five more unhandled client→server tags (22 → 17) with real handlers,
specs, tests and docs:

- `copy_swipe_out` (232): daily-copy wipe — cleared-copy gate, same payout as
  a manual clear, refreshes the client via the `sync_copyscenes_info` push.
- `use_skill_buff` (209): accepts the `List<buff>` `{serverId, effinfoId}`
  report; buffs are client-rendered so no relay push.
- `car_chase_result` (193): persists the best chase time (`car_chase_best`).
- `watch_video_info` (452): rewarded-ad diamonds, daily-capped via
  `progress` (`ad_day`/`ad_watched`); payout is a documented assumption
  (no VideoData table ships in the APK).
- `buy_big_pack` (272): purchases a real `DailyBuyData` row for `Value`
  diamonds once per day (`economy.big_pack`), mapping 1001/1002 currency rows.

Coverage after: handlers **208**, request specs **170**, response specs **159**,
unhandled client→server (<500) **17**; `check_protocol_specs.py` 0 issues;
test suite **192 passed, 9 skipped**. New tests:
`test_copy_swipe_out`, `test_use_skill_buff`, `test_car_chase_result_persists_best`,
`test_watch_video_info_reward`, `test_buy_big_pack` (tests/test_pvp_dungeons.py).

## 2026-12-10 — Rank-PvP ladder wire rework (M17)

- **`request_random_rank_pvp_opponent(133)`** is now a fire-and-forget push
  trigger: it PUSHES `ret_request_random_rank_pvp_opponent(542)` =
  `{opponentNum, characters: List<character_look>, rankPos: List<int>}` (the
  "Change Person" picker cards, `RankPVPUIRootLogic.ResetOtherPlayer`).
  Opponents are the closest real ladder peers by score, padded with synthetic
  fillers to 3. New `world.encode_character_look` builds thin picker cards
  (general/attribute/attribute_other/visual + zero-length map streams).
- **`select_pk_character(135) is handled** — the Fight button (wait box 135)
  picks a served card; the server opens the battle and pushes the EMPTY
  `rank_pvp_start(547)` (its handler only calls `SceneManager.StartGame`).
- **`syn_rank_pvp_data(541)`** pushed from `request_rank_pvp_data(210)`
  with the real 8-field schema `{combValue, times, rankPos, bestRankPos,
  rewards, preRankPos, winCount, winRewards}`. `times` = max_times (10) −
  battles today (new `pvp_day`/`pvp_day_battles` progress keys); `combValue`
  = computed combat power.
- **`tiantti_result(551)`** now rides `{win(b), items(oa),
  rankPos1, rankPos2, bestRankPos}`; `items` = `encode_reward_item` rows.
  Ladder positions come from new `db.pvp_rank` (count-above), and
  `pvp_best_rank`/`pvp_prev_rank` persist per battle.
- **`tianti_req_win_count_rewards(157)`** ack spec is now its own
  `{0:"i",1:"i"}` (the client registers no response class for it — it was
  being mis-decoded through the tiantti_result alias).
- `RANK_PVP_START` response spec is `{}` (empty client request class).
- **Tests**: `test_rank_pvp_ladder_flow` rewritten to drive 133 → ret 542 →
  135 → rank_pvp_start → attack → tiantti_result → 210 → syn_rank_pvp_data.
- Full suite 187 passed; `tools/check_protocol_specs.py` 0 issues.

## 2026-12-10 — Mission dialogs / surveys (`update_misison_parm`/`update_misison_complete`, 178/182)

- **Handlers** `h_update_misison_parm` + `h_update_misison_complete` in
  `server/handlers.py`, dispatched at `P.UPDATE_MISISON_PARM` /
  `P.UPDATE_MISISON_COMPLETE`. Both are **fire-and-forget** (no response
  class in the decompiled client — verified in
  `analysis/SprotoType/update_misison_parm.cs` and
  `update_misison_complete.cs`): the server pushes state updates, never
  replies with a session.
- **Dialog OK = one sub-step.** `DialogMissionUIRoot.DialogUILogic.
  OnClickOkBtn` (multi-delivery missions before the last step) and
  `SurveyItemManager.FinishSurveyItem` send `update_misison_parm
  {missionId string, paramType, paramValue}` to advance one sub-step;
  `h_update_misison_parm` bumps `missions.progress` toward the
  `MissionData` target count, flipping `state` to 1 (complete) only once
  the count is met, then pushes `sync_mission` (540).
- **`update_misison_complete` pays out.** The dialog's Complete/OK button
  and `StoryDialogRootLogic` send `{missionId string}`; the server only
  completes missions whose objectives are actually met (state 1,
  progress ≥ count), then runs the same reward pipeline as
  `h_complete_mission` (gold/diamond/items from the `MissionData` reward,
  `show_reward_items_tips`(638) push, backpack sync) and auto-accepts the
  chain's `next` mission. Unknown or objective-missing missions are logged
  and ignored — the server is authoritative, the client cannot pay itself.
- **Request specs** `UPDATE_MISISON_PARM: {0:"s",1:"i",2:"i"}` and
  `UPDATE_MISISON_COMPLETE: {0:"s"}` (mission ids travel as strings, per
  the SprouteType classes). Also discovered: the existing `ACCEPT/COMPLETE/
  ABANDON_MISSION` (112/113/114) request specs are **string** mission ids
  (`{0:"s",...}`), not `{0:"i"}` — the legacy tests were sending ints and
  the string spec already coerced them; the new tests send the real string
  wire form.
- **Tests**: `tests/test_mission_dialog.py` (5 cases) — sub-step advance
  (progress 1→2, state flips only at the target, no premature payout),
  dialog complete pays + chains to 1002, incomplete-mission completion is
  ignored, unknown mission is a no-op, and the legacy
  `complete_mission(113)` path still works with a string mission id.
- **Coverage**: unhandled client→server request tags drop 25 → **23**
  (`tools/audit_protocol_coverage.py`). Full suite **187 passed,
  9 skipped**.

## 2026-12-10 — Enemy-revenge warp (`gather_other_player`, 321)

- **Handler** `h_gather_other_player` in `server/handlers_pvp.py`
  (`PvpHandlersMixin`), dispatched at `P.GATHER_OTHER_PLAYER`. The
  decompiled `SprotoType.gather_other_player` has **no response class**, so
  the flow is fire-and-forget: the server consumes one
  `GameDefine.EnemyWarpToolItem` (5025, `economy.ENEMY_WARP_TOOL_ITEM`),
  resolves the target's current map/pos (online `world.get_player_anywhere`
  first, then the saved DB row), validates the destination against
  `MapInfoData` (`economy.map_info`), and teleports the caller by pushing a
  fresh `enter_map(503)` + `main_player_create(504)` with the world player
  reparented to the target map (mirrors `_begin_world_entry`); the client's
  `map_ready` re-joins it at the new position.
- **Guards**: missing tool, unknown target, unresolvable map, and missing
  `characterid` all deny the warp silently (no reply, no teleport, no
  consumption) and are logged.
- **`economy.py`**: `ENEMY_WARP_TOOL_ITEM = 5025` + `map_info(map_id)`
  helper (MapInfoData lookup).
- **Tests**: `tests/test_gather_other_player.py` — warp to an *online*
  target in another big-world map (tool consumed, caller relocated to the
  exact target pos, `enter_map`/`main_player_create` pushed, `map_ready`
  re-joins), and the two negative cases.
- **Coverage**: unhandled client→server request tags drop 30 → **25**
  (`tools/audit_protocol_coverage.py`; server handler tags now 200).
  Full suite **182 passed, 9 skipped**.

## Milestone 15 — Mount customization

### 2026-12-10 — Car list / equip / color buy against the real client

- **Car UI is a wait-box + ret-PUSH flow.** `PlayerCarRootLogic` opens a
  `WaitResponseUIRootLogic` box keyed by the request tag and closes it on the
  matching `ret_*` PUSH; it never receives a session reply. So
  `request_mount_info(235)`, `mount_equip(236)` and `mount_use_color(241)`
  now **push** `ret_mount_info(630)` / `ret_mount_equip(631)` /
  `ret_mount_use_color(632)` instead of `s.respond`. `change_mount_state(267)`
  (the car UI's state-3 re-equip) is fire-and-forget and persists `using_car`.
  Tags verified against `analysis/Protocol.cs`
  (`SetProtocol<mount_use_color>(241)` etc.).
- **Full `mount` object.** `encode_mount(car_id, state, colors, select)`
  emits `SprotoType.mount` = `{ID(0) s, state(1) i, colors(2) map<string,
  color>, select(3) s}` with state 0 unowned / 1 owned / 2 riding and
  `color` = `{ID(0) s, state(1) i}`; both maps use the total-prefixed
  object-array stream the client's `read_map` consumes. The old
  three-integer `encode_mount_info` shape is removed.
- **`MountData` / `ColorData` tables** added to the `GAME_TABLES`
  extraction whitelist (`tools/extract_data_tables.py`); re-extracted
  `game_tables.json` (28 cars, 28 colors). `economy.mount_data` /
  `economy.mount_color_ids` (ColorStr split) / `economy.color_data` +
  `CURRENCY_BY_PRICE_TYPE` map the color price to a real currency.
- **Persistence.** New `characters.car_colors` TEXT column (schema +
  ALTER migration) holding `{"<car_id>": {"owned": [...], "select": "..."}}`
  via `db.get_car_colors` / `db.set_car_colors`. `MountData.DefaultColorId`
  is always owned; buying an unowned color charges
  `ColorData.PriceType/PriceCost` and pushes `632` with the bought color
  owned + selected. Handlers re-read the character row because `_require_char`
  returns the pick-time snapshot without `car_id`.
- **Tests**: `tests/test_mount_color.py` (6 e2e tests: 630 push shape,
  buy+select balance math, insufficient-funds no-op, not-owned/unknown color,
  equip 631 + persistence, change_mount_state persistence); updated
  `test_buy_car_and_use_mount` to the new push + mount shape. Suite:
  **179 passed, 9 skipped**; spec audit 0 issues.

## Milestone 14 — Team / multi-copy

### 2026-12-10 — Team lifecycle vs the real client

- Team create / invite / apply / accept / deny / kick / leave / quit, team
  search, goal reconfig, matched-party state pushes and the copy-entry
  confirm handshake, all wired in `server/handlers_team.py` and covered by
  `tests/test_team.py`. Random/pvp matchmaking (`req_random_match`,
  `sync_random_team_state`) remains stubbed.
- Friends + enemy list (apply/approve/refuse/delete, search, random,
  useinfo) covered by `tests/test_friends.py`.

## Milestone 13 — Consign / auction house

### 2026-12-10 — Full trade house against the real client

- **Wire format derived from `ConsignBuyLogic.cs` / `ConsignSellLogic.cs` /
  `ConsignItemLogic.cs` + the ret handlers.** Requests 186–190 and their
  ret pushes 593–597 are registered in `server/protocol.py`
  (`CONSIGN_SALE_ITEM`, `CONSIGN_CANCEL_SALE`, `CONSIGN_ASK_MY_ITEMS`,
  `CONSIGN_ASK_ITEMS_INFO`, `CONSIGN_BUY_ITEM` + `RET_CONSIGN_*`), with
  REQUEST specs matching the client request classes (`consign_ask_items_info`
  = `{type, subType, quality, levelRange, use, curPage, profession?}`).
  `consign_item` object = `{id, characterId, itemId STRING, quality, stack,
  price, time, startTime}` — pushed as a `map<long, consign_item>` (the
  consecutive `u32 len + object` element stream `read_map` expects, keyed by
  each value's `id`).
- **DB:** new `consign` table (`id` PK AUTOINCREMENT, `char_id`, `item_id`,
  `item_count`, `price`, `time_type`, `item_type`, `quality`, `level`,
  `start_time`) + helpers `create_consign` / `get_consign` /
  `delete_consign` / `list_consign_seller` / `list_consign_market`.
- **`consign_sale_item(186)`**: deducts the stack from the backpack, charges
  the flat CASH commission (`commisions` = [1000, 1500, 2000] by `timeType`),
  creates the listing, and pushes `ret_consign_sale_item(593)` with the
  remaining element (`indexId, success, gameitem, itemType`) so the client's
  `GetItemByIndexId(...).UpdateItem(gameitem)` keeps the bag in sync.
  Insufficient CASH → `success == 3` (client notice "#{101243}").
- **`consign_cancel_sale(187)`**: removes the listing, returns the full stack
  to the backpack, pushes `ret_consign_cancel_sale(594)` `{id, success}`.
- **`consign_ask_my_items(188)`**: auto-cancels expired listings (duration =
  `(1 << timeType) * 12h`, the client's `CountDownTimeLogic` formula),
  refills returns, and pushes `ret_consign_ask_my_items(595)` `{consign_items
  map, success, count, maxConsign}`.
- **`consign_ask_items_info(189)`**: server-side filters (type/subType/
  quality/levelRange/profession) + `curPage` paging of 10 (client
  `PageCount`), pushes `ret_consign_ask_items_info(596)` `{consign_items,
  curPage, maxPage, success, count}`. Filter misses default `curPage`→1 and
  `maxPage`→1 so the client's page clamp never under/overflows.
- **`consign_buy_item(190)`**: validates the listing (missing → `success ==
  2`), charges `price * stack` DIAMOND (`CURRENCY_DIAMOND`) to the buyer,
  delivers the stack via `SYNC_BACKPACK_ITEM`, credits the seller the
  proceeds directly (a live-session seller is notified with a fresh
  `ret_consign_ask_my_items` so the client clears the sold row), removes the
  listing, pushes `ret_consign_buy_item(597)` `{id, success, itemId}`.
  Insufficient DIAMOND → `success == 1`.
- **Account isolation preserved**: listings store `char_id`; the market only
  ever shows other players' items and buy/sell/cancel are author-checks on
  the seller; proceeds land on the seller's DB row regardless of connection
  state.
- Tests: `tests/test_consign.py` (7 cases) — sale+commission, insufficient
  commission, ask-my-items shape, expiry auto-cancel, market browse+buy
  round-trip, cancel-refund, buy failure states. Full suite 161 passed.
- **Verified against the ORIGINAL client (Mono sim harness)**: new
  `tools/sim_client/scenarios/consign.json` + two pytest wrappers in
  `tests/test_sim_client.py`. `test_consign_scenario` drives 186–190 with a
  fresh account: the client's own `deserialize.read_map((v) => v.id)`
  decodes the empty `consign_items` map and all failure pushes (buy
  success==2, cancel success==2). `test_consign_populated_market_original_client`
  seeds a REAL listing on the server DB, then the original client decodes the
  populated `consign_item` fields (`itemId`/`stack`/`price`/`time`/`quality`),
  completes a buy (success==0), and the DB proves the listing is removed and
  the stack/diamonds moved. Full suite 163 passed (9 sim-client tests,
  all green).

## Milestone 12 — Guild star chart + guild skills

### 2026-12-10 — Star chart activation + skill research against the real client

- **`GuildSkillData` is now real.** The raw `Data.bundle` text asset holds 70
  rows (7 skill types × 10 levels: 攻击强化 / 生命强化 / 会心强化 / …), but the
  generic table parser dropped every row — the table has no `ID` column and
  the English header sits at row index 2 under a Chinese label + type row.
  `tools/extract_data_tables.py` gained `_build_guild_skill`
  (`_build_named_rows(..., require_id=False)`) and `server/data/game_tables.json`
  now ships the full table (re-running the extractor is the only change to
  the JSON).
- **`req_guild_skill(212) → ret_req_guild_skill(609)` PUSH.** `{0: oa
  guild_skill}` map keyed by `skillType`; each `guild_skill` = `{skillType(0),
  level(1)}`. Returns all 7 types at their current guild level (0 for a fresh
  guild).
- **`guild_skill_level(151) → ret_guild_skill_level(564)` PUSH.**
  `{guildSkillType}` spends the next level's `SkillCost` (equal parts CASH +
  CONTRIBUTION, e.g. Lv1 = 10000/10000) and pushes `{state, guildSkillType,
  contribute, level}`. Level is capped by the guild level (`g["level"] <
  level` and the row's `LevelLimit`); error states: 1 no guild/member,
  2 max level, 3 guild-level cap, 4 insufficient funds.
- **`req_guild_star(293) → ret_guild_star(671)` PUSH.** `{0: oa guild_star}`
  map keyed by `ID` over all 102 stars (12 maps × ~10 lv), state 0/1 per
  guild's `guild_star` table (fresh = all 0).
- **`update_guild_star(294) → ret_update_guild_star(672)` PUSH.** `{ID}`
  activates the star: must be the FIRST inactive star (the client only offers
  `NeedMapIndex`'s star and blocks otherwise), guild level `>= UnlockLevel`,
  then spends `Cost1` (ItemID 1004 → personal contribution) + `Cost2`
  (1001 → gold). Success pushes the refreshed full chart; **failure pushes an
  EMPTY body** because the ret class has NO state field (tag 0 is the whole
  map — an int there would be read as a body length and desync the stream).
  The session response carries the state int for logs/testing.
- **DB:** `guild_skill(guild_id, skill_type, level)` and
  `guild_star(guild_id, star_id, state)` tables (already bootstrapped via
  `CREATE TABLE IF NOT EXISTS`), with `get_guild_skill/set_guild_skill` /
  `get_guild_star_states/set_guild_star_state` helpers.
- **Fixed a latent broadcast bug:** `_push_guild_info` did
  `row["id"]` on its `row` arg; the member-refresh callsites pass a
  `guild_members` row (which has `char_id`, not `id`), so every online-member
  broadcast after donate/star-unlock logged `IndexError`. It now accepts
  either row shape.
- **`guild_invite(247)` → `guild_invite_accept(639)` PUSH.** Any guild
  member can invite a guildless online player; the target receives
  `{name, guildId, guildName}` and accepts by sending `guild_join`. An
  already-guilded or unknown target is answered with a state ack (no invite
  push).
- Tests: `tests/test_guild_economy.py` +3 (`test_guild_skill_list_and_level`,
  `test_guild_star_chart_and_upgrade`, `test_guild_invite`); full suite 154
  passed.

## Milestone 11 — Guild economy (shop, donate, contribution, logs)

### 2026-12-10 — Guild shop / donate / contribution wired against the real client

- **`req_open_guild_shop(171) → ret_open_guild_shop(582)` PUSH.** The client
  registers a NetReceiver handler for `ret_open_guild_shop` (no response class
  is bound to request 171), so the server now pushes `{type:3, shop_list: oa}`
  instead of a session response. `encode_shop_item` matches the real
  `SprotoType.shop_item` (ID(0) string, ItemID(1) string, Quality(2),
  PriceType(3), Price(4), Limit(5), curNum(6), Discount(7), Class(8)).
- **`req_buy_guild_goods(172) → ret_buy_guild_goods(583)` PUSH.** `{itemId,
  buyCount}` spends the matching currency (contribution for PriceType 3,
  diamond for PriceType 2), credits the backpack (`_sync_backpack`), and
  pushes `ret_buy_guild_goods {itemId, buyCount, cost, leftNum}`.
- **`GUILD_SHOP` is rebuilt from the real `ShopData` rows (`Shop == 3`)**:
  12 goods (40001 contribution tier, 5011/5012/5013 diamond exp-packs
  level-gated, 9202/9204 badges). The generic `ask_shop_list(143)`/`buy_shop_item`
  path (shop_type 3) serves the same catalog.
- **`guild_donate(175) → ret_guild_donate` (585 push).** Spends the option's
  currency (ItemID 1001 cash / 1002 gold / 1003 diamond), credits member
  `contribute` + `all_contribute` (guild `all_contribute`), adds guild
  `exp`/`level` from `GuildLevelData` and enforces the per-option daily
  `DonateCount` cap via the new `guild_donate` table. State codes: 0 ok,
  1 no-guild/candidate, 2 unknown option, 3 daily cap, 4 insufficient.
- **`guild_log(174) → ret_guild_log` (584 push)** returns the guild's recorded
  entries (create/join/leave/kick/approve/donate) as a string array.
- **`req_guild_member_info(170) → ret_guild_member_info` (581 push)** now sends
  full member rows {guildId, characterId, name, vip, profession, level,
  contribute, lastLogout, state, job, combValue, all_contribute, battle}.
- **DB/currency changes.** `CURRENCY_CONTRIBUTE = 4` (ItemData 1004);
  `CURRENCY_BY_PRICE_TYPE` maps the client MONEY_TYPE ids; `characters.contribute`
  and per-member/guild `contribute`/`all_contribute`/`exp` columns; new
  `guild_donate` daily-counter table. `_guild_blob` fixed for `sqlite3.Row`
  (no `.get`).
- **Tests.** New `tests/test_guild_economy.py` (4 tests: dedicated handlers,
  generic shop type-3 path, donate+limits, member-info+logs) + the guild
  economy flow added to `tests/test_game_systems.py`. Full suite 151 pass.

## Milestone 9 — Guild activity panes (city map, domination, boss, damage, reward)

### 2026-12-10 — Guild activity panes wired from `h_info_burst` stubs, verified via the original client

- **`request_guild_map_info(319) → ret(689)`**: one `guild_map_info`
  {id/guildId/guildName/guildIcon/requireState/state} per real
  `GuildCaptureData` row (IDs 101-105). Node ownership now persists in the
  new `guild_capture` table; a fresh DB reports every node unowned so the
  client's WorldMapRoot renders five unconquered cities.
- **`request_domin_info(310) → ret(684)`**: one `domin_info` per real
  `DominData` building (rows 1-6), all `state 0` on a fresh DB; ownership
  persists in the new `dominium` table (state, guild, resource timers).
- **`request_guild_boss(195) → ret(599)`**: the `guild_boss` map (all 7
  `GuildBossData` rows; `state 1` while the row's daily window is open), the
  player's guild `level` (0 without a guild) and the guild city map.
  `guild_battle_info` is omitted until a guild enters the weekly war so the
  client only adds that line when it is meaningful.
- **`request_guild_map_domine_top(318) → ret(688)`**: CityDamageRoot
  ranking; lists empty + ranks -1 until a capture fight produces damage.
- **`request_guild_map_reward(320) → ret(690)`**: grants the node's
  `ShowRewardID` (ShowRewardData) to a guild member whose guild captured the
  node and flips `requireState 1 → 2`, with a reward toast + backpack sync.
- New protocol constants/specs/tag names for 318/320/688/690; `game_data`
  guild-table accessors; DB migration tables `guild_capture` + `dominium`.
- Tests `tests/test_guild_city.py` + Mono scenario
  `tools/sim_client/scenarios/guild.json` driven through the ORIGINAL
  `Assembly-CSharp.dll`: **39 PASS, 0 FAIL** (all five panes decode and
  populate on the real client).

## Milestone 10 — Guild active interactions (boss, domin PK, rewards, dance)

### 2026-12-10 — Active guild interactions implemented, verified via the original client

- **`open_guild_boss(233) → ret_open_guild_boss(628)`**: resolves the
  requested `GuildBossData` row and pushes `{ok, guild_boss}` — the same
  `guild_boss` element {id, state, time, curNum, sort_item} the activity
  panel uses. `ok=false` for an unknown id (button state stays waning).
- **`enter_guild_boss_scene(194)`** (`{id}`): spawns the boss row's real
  `BossID` NpcData mob (economy `NPC_KINDS` now carries the 7 boss NPCs
  900101-900107) into the world + the client countdown push.
- **`enter_domin_pk_scene(311)`** (`{id}`): spawns the building's real
  `NpcData` guard (per `DominData.MapID` NpcData numbers) + countdown.
- **`require_domin_rewards(312)`** (`{id, index, cost}`): server-owned
  resource accrual. `dominium.res_timeN` drives per-second growth (`SpeedN`,
  capped at `TotalN`); collecting grants `PriceTypeN` currency for the
  accrued amount (or a buy-out of the full remaining cap at
  `ceil(remaining*PriceN/10000)` when `cost`), then resets the timer.
  Non-owners are rejected; the updated `ret_domin_info(684)` broadcasts to
  the map so the panel refreshes.
- **`update_guild_dance_time(315)`** acked (client-local dance timer;
  negative values rejected server-side).
- **`enter_guild_city_scene(322)`** acked as a no-op — owned-city entry is
  client scene streaming the stripped APK cannot source.
- Protocol constants/specs/tag names for 194/233/311/312/315/322/628;
  `dominium.res_timeN/res_countN` reader; `game_data.npc_row()`.
- Tests `tests/test_guild_actions.py` (open boss, domin collect/buy-out,
  scene guard spawns) + extended `tools/sim_client/scenarios/guild.json`:
  **49 PASS, 0 FAIL** against the ORIGINAL `Assembly-CSharp.dll`.

## Milestone 8 — Client→server reconstruction, systems audit & asset integration

### 2026-12-10 — Daily retrieve (找回) welfare flow + client-side test harness

- **Daily retrieve (找回) flow implemented.** The client opens the panel via
  `CommercialUIRootLogic` from the `GIFT_RETRIEVE` function unlock and sends
  the empty `request_retrieve_info(278)`; the server answers with the
  `ret_request_retrieve_info(658)` push — the `retrieve_info` map the client's
  `retrieve_info_handler` feeds into `WelfareData.SetRetrieve` /
  `RetrieveRootLogic.Reset`. Each row's `state` follows the client contract:
  `1` = below `UnlockLevel` (hidden), `2` = already collected today,
  `0` = available. Buying (`request_retrieve(279)` `{ID(string),
  Type(PriceType2=1 normal/ingot or PriceType1=2 perfect/diamond)}`) picks the
  matching price column (`PriceCost/AddCost/MaxCost` pair), deducts the real
  currency, resolves the reward through the per-level `AdaptData` key
  (`GD.retrieve_items` -> `ShowRewardData`), grants it (exp item 2001 becomes
  character exp; currency items hit balances; everything else lands in the
  backpack), records a day-scoped attempt ledger, and re-pushes 658 plus the
  `show_reward_items_tips(638)` reward toast — the push being what closes the
  client's `WaitResponseUIRootLogic` wait box (there is no RPC reply for 279).
- **Currency plumbing complete.** `server/economy.py` now mirrors the
  client's `GameDefine.MONEY_TYPE` enum: cash = ItemData 1001 → `CURRENCY_CASH`
  (db `gold`), gold/ingot = ItemData 1002 → `CURRENCY_INGOT` (db `gold2`,
  new column), diamond = ItemData 1003 → `CURRENCY_DIAMOND` (db `diamond`).
  `_property_blob`/`encode_aoi_update_attribute` emit all three
  (`{13: cash, 14: ingot, 15: diamond}`), `items` 1002/1003 convert to their
  balances via `GD.currency_item_currency`, and the fixed money wire is what
  makes the retrieve (or any money-bearing push) visible to the HUD.
- **Client-side test harness (ported from re-fatima/ATG-TT).**
  `tools/sim_client/` runs the ORIGINAL `Assembly-CSharp.dll` under Mono
  (x86_64) against the live server — the client's own `SocketAPI`/`NetLogic`/
  `SprotoType` encode/decode path, nothing reimplemented. A data-driven
  scenario runner tests any feature with a small JSON file:
  `tools/sim_client/scenarios/retrieve.json` drives the real client through
  login→create→pick→world-entry→`request_retrieve_info`→perfect claim, and
  asserts the 658+638 pushes decode through the original client code.
  `tests/test_sim_client.py` pins golden client-wire frames for
  `unlock_function_complete(268)`/`move(101)`/`chat(120)`. The harness is
  skipped automatically when `mono`/the original assemblies are unavailable
  (they must be extracted from the APK's `assets/bin/Data/Managed`; see
  `tools/sim_client/README.md`).
- **Verification** — `tests/test_retrieve.py` (5 tests): info states follow
  level, normal (ingot) charge+grant, level gate denies, perfect (diamond)
  charge+grant, state persists across reconnect. Full suite:
  **129 passed (~43 s)**; coverage audit regenerated (handlers 148 /
  req specs 105 / resp specs 129).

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