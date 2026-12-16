# Feature Coverage

Milestone 8 systems audit: which in-game systems are reconstructed on the
server, which remain client-side only, and the explicitly documented gaps.
Per-tag detail lives in [`PROTOCOL_COVERAGE.md`](PROTOCOL_COVERAGE.md).

Legend: **✔ server** = the server implements the authoritative side; **client**
= the client simulates it locally and the server only relays; **partial** =
implemented with a documented simplification; **unsupported** = intentionally
not implemented / no evidence.

## Accounts & progression

| System | Status | Notes |
|--------|--------|-------|
| Visitor registration | ✔ server | Fresh account per first-visit (one install = one save); `config.STABLE_VISITOR` opt-out |
| Login / game-server handoff | ✔ server | `verfiy` returns `dataVersionCode=235`; gate→game hop via `update_game_server(7)` |
| Concurrent-login cap | ✔ server | `config.MAX_ONLINE` (default unlimited) caps live connections; when exceeded `h_login` pushes `login_max_count(578)` (empty body → `#{200063}` "too many players") and drops the session without answering, so the login never completes; `GameServer.online_count()` counts live TCP conns |
| Character create/list/pick | ✔ server | Real `BaseLvData` per profession; picked char persists across the hop reconnect (`characters.current`) |
| Level/exp | ✔ server | Level-ups via `db.add_exp` on the real `BaseLvData.Exp` per-level curve (client's ExpBar divides `CurEXP` by `GetLevelDataByLevel(Level).Exp`); capped at the table's 80 rows (`config.MAX_LEVEL`); level-up moves base HP to the new level's real value while preserving gear surplus and full-heals |
| Level rewards (welfare) | ✔ server | `req_level_reward(296)`/`receive_level_reward(297)` from real `LevelRewardData`; per-character bitset state (line rewards + diamond big reward) persisted in `progress` |
| Level packs (obsolete table) | ✔ server | `request_level_pack(256)`/`require_level_reward(262)` on real `LevelPackageData` (row marked obsolete in v1.19); claim-at-level + paid tiers recorded but not billed |
| Daily missions, sign-in | ✔ server | `request_daily_mission`, mission progress persisted |
| **Online missions (scuffle)** | ✔ server | One real `OnlineMissionData` per day rolled by level band into scuffle copy 1201's `copyscene_info.str/state`; `accept_mission{missionId, onlineId}` accepts the Class-7 kill mission (ret_accept carries `ownmission.parm[1]`=onlineId), NPC kills bump `MissionRequireData` count, completion auto-claims the `ShowRewardData` reward; `refresh_online_misison(309)` re-rolls for `HangupMissionCost` ingots |
| **Story mission chain** | ✔ server | `accept_mission(112)`/`complete_mission(113)`/`abandon_mission(114)` on real `MissionData` (622 missions) with persisted progress/state; completing an objective-met mission pays the `MissionData` reward (gold/diamond/items), auto-accepts the `next` chain mission and pushes `sync_mission`/backpack/reward tips |
| **Escort/robbery missions** | ✔ server + original client | Class-4/5 missions (real `EscortData` rows → `economy.MISSIONS`) accept through `accept_mission(112)` and draw from the SAME day-scoped `MaxPlayNum` pool the activity row shows as `CurNum` (server-side ledger: accept consumes one, exhausted pool rejects ret 4, duplicate-accept ret 3 never drains it). The client submits `complete_mission(113)` after the convoy result is shown → the server flips the row COMPLETE and pays the `EscortData.ShowRewardId` payout resolved per player level (`_drop_hs` DorpKeyDic → exp + gold bars). Accept + pool-decrement round-trip through the ORIGINAL client in `escort_accept_flow.json` (`ret_accept_mission` decodes; activity_info 30001 CurNum 2→1). Tested in `test_escort_mission_pool_and_claim` + `test_escort_accept_scenario` |
| **Mission dialogs / surveys** | ✔ server | `update_misison_parm(178)`/`update_misison_complete(182)` (fire-and-forget, client = source of truth): the dialog OK button bumps one sub-step at a time (multi-delivery missions) until the count is met (state flips to complete), then `update_misison_complete` pays out + chains; unknown/incomplete missions are ignored |
| **Daily retrieve (找回)** | ✔ server | `request_retrieve_info(278)` → `ret_request_retrieve_info(658)` state map; `request_retrieve(279)` charges real price columns (normal ingot / perfect diamond) + grants `ShowRewardData` items per `AdaptData` level key; day-scoped ledger; wait box closed by the 658 push (no 279 reply) |
| Sign-in weekly/30-day | ✔ server | `request_sign_week_info(255)`/`request_sign_30_day_info(254)` from real `SignInWeekData`/`RechargeGiftData`; per-day claim state persisted; wait box closed by the ret push |
| **Daily active (日环)** | ✔ server + original client | `request_daily_active(261)` → `ret_request_daily_active(649)` task map + reward-tier map + score; tasks count from real actions (equip upgrade, refine, skill upgrade, PvP, tower, survive); `require_daily_active_reward(265)` grants `DailyActiveRewardData` tiers. Original-client verified via `scenarios/welfare2_flow.json` `test_welfare2_scenario` (`daily_actives` 21-row + `daily_rewards` 16-row `read_map` by ID decodes clean) |
| **Daily buy (特惠)** | ✔ server + original client | `request_daily_buy(258)` → `ret_request_daily_buy(646)` on real `DailyBuyData` (diamond-priced buys, purchase state persisted per day). Original-client verified via `scenarios/welfare2_flow.json` (`daily_buys` 3-row `read_map` decodes clean) |
| **Invest pack (投资)** | ✔ server + original client | `request_invest_pack(257)`/`buy_invest_pack(271)`/`require_invest_reward(263)` on real `InvestData`; daily return claim ledged per day. Original-client verified via `scenarios/welfare2_flow.json` (`invest_pack` 17-row `read_map` decodes clean, all state -1) |
| **Activity info (活动)** | ✔ server + original client | `request_activity_info(225)` → `ret_request_activity_info(619)` on real activity rows (sign-in/accumulate types) with time-window gating. Escort (30001/30002) rows now seed `CurNum` from `EscortData.MaxPlayNum` each day (2 escort / 1 robbery), so the panel shows a real attempt pool and `MissionManager.CanAcceptMission`'s `CurNum > 0` gate lets Class 4/5 escort/robbery missions through (the client never mints these attempts itself — ActivityData.cs:448). Row layout verified by the ORIGINAL client in `welfare.json` (`activity_info.30001 CurNum == 2`) and the ledger tracks accepts EXACTLY (`MaxPlayNum` minus today's accepted runs, `escort_accept_flow.json`: 30001 CurNum 2→1 through the real client). The run is visible server-side: accepting a Class-4/5 mission spawns the real convoy NPC (NpcData 99999 "护送NPC/ EscortNPC", map = EscortData.MapId) and pushes `send_escort_info(621)` `{npcid, lineIndex, mapInfoId}`; `complete_mission` then pays the payout AND pushes `grant_activity_reward(620)` `{type = EscortData.Type (1/2), state 1, win true, items}` so the client's result box renders the real ItemData blobs — pinned in `test_escort_convoy_spawn_and_activity_result` |
| **VIP / monthly card** | ✔ server + original client | `require_vip_info(299)` → `ret_require_vip_info(678)` nested `vip{id,count,state}` on real `MonthlyCardData`; `require_vip_reward(300)`/679 daily claim. Purchase is platform-IAP (`ProductId`) so cards start unowned; claim machinery dormant until a card is activated. Original-client verified via `scenarios/welfare2_flow.json` (single `vip` obj decodes, id "1", state -1; 300 on an unowned card stays dormant) |
| **City dance** | ✔ server | `request_dance_info(227)` → `ret_request_dance_info(623)` `{curUse, map<ID,dance_info{ID,enable,useType,endTime}>, type}` from real `DanceData` (free 10001 / paid 10002 at 500 gold); `use_dance(229)` charges/persists the special dance (permanent) and pushes `start_participate_dance(624)` to trigger the dance; `pause_participate_dance(228)` clears it. `request_dance_state_info(313)` → `sync_dance_state_info(686)` with the four `CityDanceData` event rows |

## World & combat

| System | Status | Notes |
|--------|--------|-------|
| World entry (scene 11) | ✔ server | `enter_map`/`main_player_create` + ~50 captured dev pushes; `map_ready(100)` fires |
| Movement / AOI / NPCs | ✔ server | Broadcasts + `aoi_update_attribute`; client simulates pathing |
| Skill use / skill level-up | ✔ server + original client | `skill_level_up(130)` charges the REAL `SkillupgradeData` ladder (keyed by the TARGET level: 10k→515.52M for levels 1..79; the table was previously extracted as 0 rows because its key column is `level`, not ID — `tools/extract_data_tables.py` KEY_HEADS now includes it); capped at `GameDefine.SKILL_MAX_LEVEL`/player level − 1; `all=1` bulk-upgrade spends gold into the ladder as far as the purse reaches. Original-client verified via `scenarios/skill_up_flow.json` + `skill_flow.json` (`ATG_STARTING_GOLD` funds the test char) and the client's `GameMoneyHelper.BeforeCheckBuy` gate blocks under-funded single upgrades |
| Damage (accept_damge) | ✔ server | Takes `0:oa` damage list; popups broadcast `show_damage_board`(511) object array (NetReceiver wires ONLY 511; sim-verified via `damage_board.json`) |
| PvP (rank/real) | ✔ server | `handlers_pvp.py`; history in `pvp_history`. Ladder: 133 → ret 542 picker cards (`character_look` list), 135 `select_pk_character` starts the fight, 210 pushes `syn_rank_pvp_data` (8-field), 551 `tiantti_result` rides `{win, items, rankPos1/2, bestRankPos}` |
| PK mode | ✔ server + original client | `request_change_pk_mode(226)` — session-less `Send<Protocol.request_change_pk_mode>` from DialogUILogic/TouXiangKuangLogic carrying `pk` (0 peace, 1 all, 2 guild, 3 team); `characters.pk_mode` persisted (`set_pk_mode` clamps 0..3) and the server repaints the requesting + nearby sessions with an aoi_update_attribute(510) push whose `attribute_other.pkMode` (tag 16) decodes through the client. `scenarios/pk_flow.json` (pk 1 → pk 3) |
| In-world PvP | ✔ server | `local_character_attack(128)`; CampTool-gated damage, authoritative HP sync + relife push |
| Map lines & line switch | ✔ server + original client | `request_line_state(219, EMPTY body)` → `update_line_state(568)` push `{mapInfoId(s,0), line_count(i,1), line_states(il,2)}` (enter_map 503 carries `line_count = config.LINE_COUNT`); `change_scene_line(155)` relocates the world player to the requested line + repopulates AOI on both sides. `scenarios/line_state.json` decodes the push through update_line_state.request (the old tag-0 blob wire desynced `mapInfoId` and the switcher never refreshed) |
| Enemy revenge (trace/warp) | ✔ server + original client | `update_player_map_info(324, WITH callback)` → response `{state(0), mapid(1 string), pos(2 position)}`; state **must be 1 only when the enemy sits on a `MAPTYPE.BIG_WORLD` (Type=1) map** — EnemyRevengeRootLogic unlocks Trace/Warp on state==1 and shows `#{103318}` "not in big world" otherwise (was always 0 before). `gather_other_player(321)` (session-less) consumes 5025 + warps the caller to the target via fresh enter_map/spawn, mirroring the client's own BIG_WORLD gate. `tests/test_gather_other_player.py` + `scenarios/enemy_revenge.json` (self-locate in the type-10 town → state 0, then a clean session-less warp) |
| Leaderboard | ✔ server | `request_top_rank_list(191)`→598; FIGHT/LEVEL/GUILD/LADDER/TOWER/CAR/SEX from real DB state (combat value, level, guild member count, pvp_score, cleared tower floors, best car-chase time (asc), sex-mini score) |
| Quick-use potion | ✔ server | `change_potion(185)` → `character.potionIndex` (tag 12) persisted |
| Daily challenge copies | ✔ server | `enter_copy_scene` (real `CopySceneData` incl. row 906 equip dungeon, level-gated, MaxPlayNum attempts/day) spawns the wave NPCs + countdown; `single_copy_scene_npc_die` pays per kill, advances `NEXT_WAVE`, and on the final wave grants the ShowRewardData payout, pushes `update_copyscene_info` and **`copy_scene_result(552)`** {subType,id,win,gradeFlag,grade,items} so the client closes its wait box and opens the StarRewardPage; `ask_copyscenes_info`→`sync_copyscenes_info` (BestGrade/CurNum/enable per copy); `leave_copy_scene` aborts |

## Items & economy

| System | Status | Notes |
|--------|--------|-------|
| ItemData catalog | ✔ server | 683 real rows → 560 `economy.ITEMS` entries (equipment, badge, fashion, consumable, package, ticket, car voucher, gold); prices parse `#`-separated lists |
| Leaderboards | ✔ original client | `request_top_rank_list(191)` fire-and-forgets; server answers a `ret_top_rank_list(598)` push (FIGHT/LEVEL/GUILD from real state, empty boards well-formed). Decoded by the client via `scenarios/rank_list.json` |
| **Real shops** | ✔ server | `ask_shop_list(143)`/`buy_shop_item(144)` serve the APK `ShopData` table: TOOL_SHOP (type 0, Shop=0 rows), EQUIP_SHOP (type 1, Shop=1 rows), GUILD_SHOP (type 3, Shop=3 rows). `PriceType` maps 0=cash / 1=ingot / 2=diamond to the currency constants; `MinLevel`/`MaxLevel` level windows enforced; v200 test goods live as the BIGSALE_SHOP tab (type 2). Original-client decoded via `shop.json`/`shop_real_flow.json` |
| Backpack / containers | ✔ server | `items`/`storagepack` tables; encode with `encode_gameitem` |
| Sell, buy, use, open package, mail rewards | ✔ server | Vendor price from real `ItemData.Price`; one-shot package grants |
| Storage (warehouse) | ✔ server | put/take/update |
| **Badge merge** | ✔ server | `badge_merge(199)`; consumes `UpgradeCount` copies of badge N + `UpgradeCost` cash → badge N+1 from `BadgeData` |
| Badge equip/unequip | ✔ server | `equip_badge`/`unequip_badge` |
| Fashion equip/unequip | ✔ server | `equip_fashion_item`/`unequip_fashion_item` |
| **Consign / auction house** | ✔ server | 186–190 + ret pushes 593–597; CASH commission listing, DIAMOND * stack buying, filters + paging (10/page), expiry auto-cancel, offline proceeds; `consign` table |

## Mounts & vehicles

The car UI (`PlayerCarRootLogic`) never receives a session reply on
`request_mount_info`/`mount_equip`/`mount_use_color` — it opens a WaitBox keyed
by the tag and is closed by the `ret_*` PUSH (`WaitResponseUIRootLogic`).
`mount`/`color` objects match the decompiled `SprotoType.mount`/`color`.

| System | Status | Notes |
|--------|--------|-------|
| Car shop | ✔ server + original client | `buy_car_shop(323)` on shop type 9; the real client sends the MOUNT id (`request.mountId = MountData.ID`, e.g. "1001"), handler resolves by `car_id` → `ret_buy_car_shop(691)`; grants the car + persists its default color owned. `scenarios/mount_flow.json` verifies the full cycle through the ORIGINAL Mono client |
| Car list | ✔ server + original client | `request_mount_info(235)` → `ret_mount_info(630)` PUSH: full `mount{ID,state,colors,select}` per owned car (state 2 while riding), driven by live `characters.car_id/using_car`; decoded by the original client in `mount_flow.json` (state flips 1→2 after `change_mount_state(267)`) |
| Equip mount | ✔ server | `mount_equip(236)` sets `using_car` + world-model refresh → `ret_mount_equip(631)` PUSH; `change_mount_state(267)` (car-UI state-3 path) persists the same |
| Ride / get off | ✔ server + original client | `use_mount(238)`/`unuse_mount(239)` are session-less `Send<Protocol.use_mount>()` (NetSender attaches a session only when a callback is registered; the server's echoed `{0:0}` frame is dropped silently). `unuse_mount` clears `using_car` without losing ownership (`db.clear_using_car`); `mount_flow.json` asserts ret_mount_info state 2 → 1 |
| **Color buy / select** | ✔ server | `mount_use_color(241)` → `ret_mount_use_color(632)` PUSH `{mount_info, mountId, colorId}`. Buying an unowned color charges `ColorData.PriceType/PriceCost` (currency by type); selecting an owned color is free. Owned-color + select persist per car in `characters.car_colors`; the `MountData.DefaultColorId` is always owned |

## Equipment systems

| System | Status | Notes |
|--------|--------|-------|
| Equip/unequip + worn model | ✔ server | `character.equip` map, `_equip_visual_parts` swappable live meshes |
| **Appraise** | ✔ server | `equip_appraise(303)`: gold fee → random attrs rolled first, quality derived from their score (`EquipQualityScore`/`AttInitialScore`); server-gated to bag items |
| **Refine** | ✔ server | `equip_refine(183)`; cost/extra from real `RefineData` rows (`game_data.refine_data`) |
| **Inherit** | ✔ server | `equip_inhert(184)` now follows the v235 EXP curve: the fee is `costCoinsN=1` gold per EXP point and the levels gained come from `EquipData.GetUpgradeLevelByExp(levelUpItem.ItemLevel, levelDownItem.Parm[0])`. `gameitem.parm[0]` stores the item's accumulated upgrade EXP; legacy items without stored EXP imply it from their level. **Both items survive** — the source keeps its un-transferred EXP (level recomputed from it) and the response updates `item1` AND `item2`, matching the client's `EquipInhertResponse` in-place refresh; the source is never destroyed. |
| **Enhance** | ✔ server | `equip_enhance(167)`: single (indexId only) or batch (indexId + target level); costs `GetUpgradeExpValByLevel` material 3001 + `GetUpgradeMoneyByQualityAndLevel` gold from the real `EquipmentUpgradeData` table; level capped at character level; result delivered via `update_item.gameitem.level` (the client's `update_item` handler calls `SetEquipEnhanceLevel`), parm[0] accumulates EXP for inherit; reflected in `main_player_create` field 14 (`enhance_info` per equip slot); a worn-gear power gain also pushes `comb_value_up_tip(651)` {current, next} (the FightingValUpgradeRoot count-up overlay) |
| Attribute/weapon inherit | ✔ server | `attribute_inhert(302)`/`weapon_inhert(305)`: pick a source random-attr slot and transplant it onto a bag piece, paying `GetInhertPrice` gold (`QualityData.EquipInherit`/`WeaponInherit`); attr slot validated before the gold check; `tests/test_inhert_attrs.py` |
| Inlay | ack | `equip_inlay(304)` has a client spec but no decompiled call site anywhere in v235; bound to a safe empty ack (spec registered) — no gem model exists on either side |

## Social & guilds

| System | Status | Notes |
|--------|--------|-------|
| Chat | ✔ server | channel + whisper + sys broadcast |
| Friends / mail | ✔ server | persisted |
| Guilds | ✔ server | create/join/leave/donate/log in `handlers.py` |
| Guild battle | ✔ server | `handlers_guild_battle.py` + `guild_battle*` tables |
| Guild city map | ✔ server | `request_guild_map_info(319)→689` + `GuildCaptureData`; node ownership in `guild_capture` table |
| City domination | ✔ server | `request_domin_info(310)→684` + `DominData`; ownership in `dominium` table |
| Guild activity panel | ✔ server | `request_guild_boss(195)→599` (boss rows + level + city map) |
| City damage ranking | ✔ server | `request_guild_map_domine_top(318)→688` (empty until a capture fight) |
| City reward claim | ✔ server | `request_guild_map_reward(320)→690` (grants `ShowRewardData` to the claimer) |
| Guild boss sub-panel | ✔ server | `open_guild_boss(233)→628` {ok, guild_boss} |
| Guild boss fight | ✔ server | `enter_guild_boss_scene(194)` spawns the real `BossID` NpcData + countdown |
| Domin PK fight | ✔ server | `enter_domin_pk_scene(311)` spawns the building guard + countdown **and resolves on the guard's death**: the killer's guild captures the building (`dominium` row → state 1, `server_id` = killer), the killer gets the `sample_activity_result(685)` win push and the open panel refreshes via a `_broadcast_domin` re-push. A guildless killer cannot hold a building — the guard respawns and the row stays unowned |
| Domin resource collection | ✔ server | `require_domin_rewards(312)` {id, index, cost} — server-authoritative accrual counted from the `dominium` row (res_count + (now−res_time)/Speed capped at Total), grants the real Resource item (ResourcesN from DominData) and resets. `cost=true` is the buy-out the client's `OnClickReward1Btn`/`2Btn` shows as "item x full Total": the server charges the ingot fee for the missing remainder and grants the WHOLE Total (fixed: it used to grant only what had accrued). `test_domin_rewards_collect_accrued` + `test_domin_rewards_buyout_pays_full_total` |
| Guild dance timer | ✔ server | `update_guild_dance_time(315)` acked (no persistent state) |
| Guild city capture | ✔ server | `enter_guild_city_scene(322)` spawns the node's real defending `GuildCaptureData.NpcID` guard + countdown; killing it grants the city to the killer's guild (`guild_capture` row, require_state 1) so members claim `ShowRewardID` via `request_guild_map_reward(320)→690`. Unowned nodes list as capturable (state 1); owned list state 2. Original event-window gating (`Week/StartTime/DurationTime`) and end-of-window top-5 `Rank1..5` drops are **not** replicated — kill-based capture is the documented reconstruction (no forced map switch to the streamed city scene) |
| Facebook link/unlink | partial | No-op ack (state 0) so the linking UI closes; no FB graph integration on a revival server |

## Welfare & minigames (M18)

| System | Status | Notes |
|--------|--------|-------|
| Copy swipe-out | ✔ server | `copy_swipe_out(232)` requires the copy cleared (BestGrade), grants the same payout, pushes `sync_copyscenes_info` (the client closes its wait box there) **and** `copy_scene_result(552)` with the swipe flag + reward items so the equip-dungeon MissionPassShow panel opens |
| Rewarded video ads | ✔ server | `watch_video_info(452)` credits diamonds per ad capped daily (payout is a server assumption — no VideoData table ships in the APK) |
| Car-chase minigame | ✔ server | `car_chase_result(193)` persists the global + per-copy best time/route; on a win pays the copy's real `ShowRewardData` and pushes `car_copy_result(608)` (rank slots -1/unranked) + a `sync_copyscenes_info` refresh |
| Big packs / daily buy / IAP | ✔ server + original client | `request_big_pack(260)` / `request_special_big_pack(274)` fire the `ret_request_big_pack(648)` / `ret_special_big_pack(656)` pushes (one `special_big_pack` blob per eligible+shippable `BigPackageData` row: ID/state/remain_times/end_time; `big_package_shippable` drops the corrupt designer-note rows whose item refs aren't in `ItemData`); `buy_big_pack(272)` purchases a real `BigPackageData` pack for its `PriceType/PriceCost` (1=gold bars, 2=diamond), grants the profession-specific XD/QJ/NQ set + ItemID5, and re-pushes the lists so the panel greys out sold packs (once per player). Original-client flow verified in `tests/test_sim_client.py::test_big_pack_scenario` (`scenarios/big_pack_flow.json`, level-1 world, ad-funded 601 purchase). `check_purchase(266)` (IAP `productId#packageName#token#payload`) pays out the `ProductId` SKU immediately (no billing in sandbox) and acks via `ret_commercail_reward(650)`; `request_first_buy(259)`→`ret_request_first_buy(647)` + `require_first_buy_reward(264)`→`ret_commercail_reward(650)` claim the real FirstBuyData gift. Original-client verified via `scenarios/first_buy.json`: fresh state 0 → IAP `new_user_pack_999` → state 1 → claim (650 type 2 FIRSTBUY, parm2=id → ret_commercail_reward_handler UpdateInfo) → state 2 (claimed) |
| Skill-buff report | ✔ server | `use_skill_buff(209)` accepts + records `{serverId, effinfoId}` buffs (buffs are client-rendered; no relay tag exists) |

## Time activities (M19)

| System | Status | Notes |
|--------|--------|-------|
| Bar fight | ✔ server | `activity_info` gains the TimerActivityData "Battle Event" row (type 4); `sign_bar_fight(282)` enrolls (state 1→2, persisted per day), `enter_bar_fight(207)` starts the bar brawl reusing the survive wave machinery (NPC_CREATE + COUNT_DOWN); no bar_fight_finish tag exists — the run ends via leave_copy_scene. During the fight `request_battle_info(231)` (2 s poll) serves `ret_battle_info(627)` from a per-fight damage board (`server/battle_board.py`); type 4 makes the client sort/truncate the list itself |
| Battle-info board (bar/wild/guild boss) | ✔ server | `request_battle_info(231)` (empty req) → push `ret_battle_info(627)` {`battle_info`{damage_list, my_rank, my_damage, all_damage, lastKill, end_time}, type}; `start_battle(220)` (empty req, no client response class → one-way) acked silently. Bar-fight kills credit the killer with the killed NPC's real HP; wild/guild boss `enter_*` seed participants (PvE damage is never reported on the wire — documented reconstruction). MultiRankSmallRootLogic renders it (type 4 sorts/truncates to 6; other types read my_rank/my_damage) |
| Server announcements | ✔ server | `notice` (529) push → client `notice_handler` → `NoticeLogic.AddNotifyData(notice, repeate)`; `world.broadcast_notice(text, repeate)` to every online player; spec `{0:"s",1:"b"}` (wire + e2e in `tests/test_notice.py`) |
| Tower (终极挑战) | ✔ server | `request_tower_copy_info(202)`/`enter_tower_copy_info(204)` → push `ret_request_tower_copy_info(606)` {tower_info, specials}; `continue_tower_copy(205)` deploys the next floor's NPC (TowerSceneManager.GoNextLevel/Retry); `tower_wipe_out(208)` wipes a 5-floor block free (state 2) or for diamonds with a countdown (state 1, charge = Σ ExistTime/60 like the client's curNeedDiamond); `grant_tower_reward(203)` pays the real per-floor `ShowRewardData` (type 0 block aggregate `[paid_floor..floor)`, type 1 special-floor reward) via `ret_grant_tower_reward(625)`; `tower_reset(230)` spends diamonds once/day and rewinds. Real TowerData drives everything: 80 floors, special floors every 5th, `wipe_out_state` rides tower_info field 4 |
| Multi-tower reward | ✔ server | `open_multi_tower_reward(283)` claims one floor's box from the real `MultiTowerData` table (index 0/1/2 = DropIDBox1/2/3, 3 = SpecialDropId): grants the box's ShowRewardData once (per-floor+box claim state), pushes `SHOW_REWARD_ITEMS_TIPS(638)`; no session reply (no client response class). No decompiled call site, so it is a defensive real handler rather than a guess |

## Explicitly unsupported registry

Tags the client defines but the server deliberately does not implement, with
the reason. (Current counts from `tools/audit_protocol_coverage.py`:
client tags **409**, server handlers **222**, RPC tags **19**, RPC handlers
**18/19**, unhandled request tags (<500) **0**.)

- **`ask_confirm` (601)** — a *server→client* confirm-prompt push
  (`attachAskHandler("ask_confirm_handler.ask_confirm_request")` returns
  null). Our server never generates a confirm prompt, so it never sends it;
  no client output is produced on the other tags because of it.
- **Facebook graph flows** — token exchange/verification against
  `graph.facebook.com` (dead third party). Ack-only; see above.
- **0 client→server requests (`<500`) left without a handler.** Every tag in
  the v235 protocol table is now served: either a real handler, or (for the
  registered-but-never-sent endpoints `real_pvp_register` (138),
  `request_guild_reward` (196), `enter_single_exp_scene` (276),
  `equip_inlay` (304), `use_dance_sound_box` (314)) a documented empty ack +
  request spec so a stray frame decodes and never drops the connection. The
  ack-only list keeps shrinking: `copy_swipe_out`, `use_skill_buff`,
  `car_chase_result`, `watch_video_info`, `buy_big_pack`,
  `sign_bar_fight`/`enter_bar_fight`, `local_character_attack`,
  `gather_other_player`, the mission-dialog tags, the two inherit tags and
  `open_multi_tower_reward` all moved OUT to real handlers in earlier
  sessions.
- **Rank-PvP ladder opponent zombie (544)** — *now emitted*. `select_pk_character`
  (135) previously pushed only the empty `rank_pvp_start` (547); the client's
  `rank_pvp_create_zombie_user_handler` needs a FULL `SprotoType.character`
  (`ObjInitPlayerData.InitData` + `CreateZombiePlayer` + the `PVPBeforeStartRoot`
  pre-battle page), so the server now pushes 544 with the picked opponent's
  character blob (name/profession/combValue/hp) before 547. Verified by the
  Mono sim scenario (`HasCharacter: true` on the real `character` decoder).
- **`notice_guild_battle_rank` (676)** — *now emitted*. The client handler sets
  `PlayerCommonData.ChampionGuildId` + refreshes the champion-guild crest on
  every player's frame (`RefreshPlayerGuildPic`); `_settle_guild_battle_round`
  now `broadcast_all` the winner's `{guildId}` to every online player (only
  when a winner exists). Asserts: `test_guild_battle_round_resolution`.
- **`equip_inlay`** — the gem-inlay flow would need a gem/inlay model that
  neither the server nor the captured frames define; with no v235 call site it
  is acked empty rather than guessed. (`weapon_inhert` and `attribute_inhert`
  now have real server models, see the equipment table above.)
- **`gather_team` (177)** — *registered but never sent*. `Protocol.cs`
  only registers the tag + an EMPTY `SprotoType.gather_team.request`
  (decodes/encodes nothing); there is no response class and **no call site
  anywhere in the decompiled client** (`strings` on `Assembly-CSharp.dll`
  finds `gather_team` only as metadata — no literal, no `Send<gather_team>`
  caller). It is the team-equivalent of the revenge warp (no body, server
  would summon the team), but the client never invokes it, so the server
  does not guess a behavior. Spec registered `{}` so a stray frame decodes
  cleanly and is logged.
- **`ask_pickup_item` (119)** — *registered but never sent*. Same
  evidence: the v235 client defines `SprotoType.ask_pickup_item.request`
  (`{serverId long}`), but the **only** `ask_pickup_item` occurrences in
  the decompiled tree are `Protocol.cs` + the SprotoType file — there is no
  `Send<Protocol.ask_pickup_item>` call site. Loot pickups are handled
  entirely client-side: the server pushes `drop_item_info` (527, with
  `ownServerId`) when an NPC dies and simultaneously grants the item to the
  killer's bag; `ObjDropItem` then auto-ferries the drop to the player and
  applies `ADD_COIN` rewards locally. No server behavior to guess. Spec
  registered `{0:"i"}` so a stray frame decodes cleanly and is logged.
- **Escort/robbery convoy (620/621)** — accept/complete loop + daily pool +
  the pushes ARE wired server-side. `send_escort_info`
  (621) `{npcid(i,0), lineIndex(i,1), mapInfoId(s,2)}` + `grant_activity_reward`
  (620) are real server→client pushes (no request classes; the client READS
  them with `Protocol.send_escort_info` — the push sets the CurMission
  escort/robbery params 1=npcid 2=line 3=map 4/5=x/z*100, marks the NPC
  friendly, and `grant_activity_reward` completes the ESCORT(4)/ROBBERY(5)
  class missions, type 1/2, to owner+robber). EscortData rows (30001-30010,
  MapId 109-111, Type 1/2, StartTime 73800, DurationTime 3540, MaxPlayNum 1-2)
  drive the daily activity window. Now emitted: **accept** spawns NpcData
  99999 (UN_Export "护送NPC"/"EscortNPC" — the convoy row, from the APK
  table) on `EscortData.MapId` and pushes 621; **complete** pays the payout
  and pushes 620 `{type = EscortData.Type, state 1, win true, items}`.
  Remaining guess: the convoy travel-time / success trigger (the run is
  still client-authoritative — the server has no timed escort window; it
  answers whichever `complete_mission` arrives). Revisit when a live
  multi-client capture
  exists.

### Push tags the server (still) never emits — disposition

Every server-defined push tag was re-audited against its `*_handler.cs` and
the only `Send<>` call sites in the decompiled client. Tags a multi-player or
live-only server would send, with no single-client testable trigger, no
captured wire, or purely client-local effect, are left un-emitted rather than
guessed:

- **`hit_action` (514)** — attack-VFX relay to onlookers (`{targetid,
  senderId, effinfoId}`). `h_local_character_attack` already broadcasts the
  authoritative HP (`aoi_update_attribute`) + damage board; WHICH effinfo a
  swing maps to needs a multi-player capture. Cosmetic relay, no captured
  frame.
- **`mail_delete` (532)** — the client's mailbox-local eviction notice; mail
  here persists until read/deleted client-side. No server expiry model.
- **`update_team_member` (575)** — partial member updates during a live team
  copy (HP/level sync to the `MissionTeamTipLogic` / `TeamUIRootNewLogic`
  widgets). Membership changes already ride full `update_team` (518); the
  server has no ongoing team-copy session to push HP deltas from.
- **`ask_confirm` (601)** — server→client confirm-prompt dialog; the original
  backend never generates prompts on any mapped flow, so emitting one would be
  pretending.
- **`send_dialog_notify` (653)** — server-side dialog-box push (same family as
  601). No original usage.
- **`bar_fight_notify` (659)** — a global "the brawl begins" pop when the
  bar-fight EVENT window opens. Bar fights here start on-demand per signed
  player (solo wave brawl in the missing-bar-scene assets); the time-event
  broadcast would need the bar scene + synchronized start.
- **`notice_copy_scene_info` (683)** — client-side map-transition state
  machine; no server model.
- **`notice_guild_battle_rank` (676)** — *emitted now* (see above).
- **`sample_copy_result` (613) / `sample_activity_result` (685)** — legacy
  end-of-run result pushes; `copy_scene_result` (552) already carries the
  live run's rewards.
- **`send_escort_info` (621) / `grant_activity_reward` (620)** — *emitted
  now* on escort/robbery accept + complete (see the Escort convoy gap bullet
  above).
- **`show_player_damage_board` (687)** — `DAMAGEBOARD_TYPE.PLAYER_HP_UP`
  (+heal) floating text; cosmetic. Healing already rides `aoi_update_attribute`.

As in the rest of this registry, un-emitted = no honest evidence to send it,
not "forgot to wire it"; re-evaluate when a live multi-client capture exists.

This registry is the honest boundary: anything not listed here that carries a
`ReqSpec`/`RespSpec` has a handler with tests derived from the decompiled
classes in `analysis/SprotoType/`.

## Client-flow gap resolutions (GAP-26)

The 26 request tags that had no scenario coverage and `response_reference=None`.
Every tag now has a disposition: a python e2e test (multi-player flows are
covered in the python harness, which spins up N real clients), a Mono scenario
(the tag is single-player-sendable), or a documented reason it cannot be sent
standalone. New mono scenarios: `rob_car_event.json` (307), `guild_social_flow.json`
(146/173), `rank_pvp_zombie_die.json` (137).

| Tag | Name | Disposition |
|----|------|-------------|
| 0 | container_equip_backpack | Backpack RPC; python `test_game_systems.py` (inventory) — session-shaped |
| 1 | container_equippack | Equip-pack RPC; python `test_game_systems.py` (inventory) |
| 110 | ret_invite_join_team | Team invite; multi-player — python `test_team.py` |
| 128 | local_character_attack | In-world PvP attack; python `test_world_entry.py` (server-authoritative HP) |
| 137 | rank_pvp_other_player_die | Ladder force-win {EMPTY}; mono `rank_pvp_zombie_die.json` + python `test_pvp_dungeons.py` |
| 138 | real_pvp_register | Registered-but-never-sent on 138 (real-pvp pair is client-triggered via sim); python `test_pvp_dungeons.py` |
| 147 | guild_join | Guild join; multi-player — python `test_guild_economy.py` |
| 148 | guild_leave | LeaveGuild {characterId}; non-chief only (`CanLeaveGuild` false for JOB_Chief) — python `test_guild_actions.py` |
| 149 | guild_kick | Leader kick; python `test_game_systems.py` |
| 150 | guild_job_change | ChangeMemberJob {characterId, jobId}; python `test_guild_economy.py` |
| 154 | guild_approve_resverve | Agree/DisagreeJoinGuild {characterId, isAgree}; python `test_guild_economy.py` |
| 158 | approve_resverve_friend | Friend-request approve; python `test_friends.py` |
| 161 | req_join_team | Team apply; python `test_team.py` |
| 162 | apply_join_result | Team-apply verdict; python `test_team.py` |
| 164 | team_kick | Team kick; python `test_team.py` |
| 173 | req_seting_guild_appro | SetGuildNeedAppro {guildId, isNeedAppro}; mono `guild_social_flow.json` + python `test_guild_actions.py` |
| 215 | enter_multi_copy_scene_confirm | Team-copy confirm popup; python `test_team.py` |
| 217 | ret_ask_confirm_multi_copy_scene | Team-copy confirm ack; python `test_team.py` |
| 603 | notify_confirm_state | Team-copy confirm relay ({characterId, state} to every member per ack); python `test_team.py` |
| 246 | enter_survive_batttle | Survive wave enter (client typo name); python `test_wild_survive.py` |
| 247 | guild_invite | Guild invite + push 639; python `test_guild_economy.py` |
| 248 | req_other_team | View other team; python `test_team.py` |
| 273 | enter_scuffle_batttle | Scuffle-copy enter (client typo name); python `test_scuffle.py` |
| 276 | enter_single_exp_scene | Registered-but-never-sent; stub ack — python `test_inhert_attrs.py` |
| 292 | req_guild_battle_guess | Guild-battle guess query; python `test_guild_battle.py` |
| 307 | local_npc_die | Rob-car mission event {type} + kill report {npcid}; mono `rob_car_event.json` + python `test_game_systems.py` |
| 320 | request_guild_map_reward | City-capture claim (322 guard kill -> 320/690); python `test_guild_battle.py` |