# Client ⇄ Server Message Mapping

Every protocol tag the server implements and the decompiled client evidence
behind it. The exhaustive auto-generated tag table lives in
[`PROTOCOL_COVERAGE.md`](PROTOCOL_COVERAGE.md)
(`tools/audit_protocol_coverage.py`). This document maps each *handler group*
to the client file that defines its contract.

| Tag(s) | Message(s) | Server handler(s) | Client evidence |
|--------|------------|-------------------|-----------------|
| 2/3/4/7 | `visitor`, `verfiy`, `login`, `update_game_server` | `h_visitor`, `h_verfiy`, `h_login`, `h_update_game_server` | `AccountVersionCheckRootLogic.cs`, `LoginRootLogic.cs`, `NetReceiver.cs` |
| 5/6 | `facebook_link`, `facebook_unlink` | `h_facebook_link`, `h_facebook_unlink` (no-op ack) | `AccountVersionCheckRootLogic.cs` (859, 942…) |
| 100–108 | `map_ready`, `move`, `skill_use`, `character_*`, `enter_*` | `h_map_ready`, `h_move`, `h_skill_use`, `h_character_list/create/pick` | `LoadingUIRoot.cs`, `MoveRootLogic.cs`, `SkillUIRootLogic.cs`, `CharCreateRootLogic.cs` |
| 111–121 | `accept_damge`, `accept/complete/abandon_mission`, `use_item`, `equip_item`, `unequip_item`, `request_random_name`, `ask_pickup_item`, `chat`, `request_daily_mission` | per-tag handlers | `MissionRootLogic.cs`, `BackPackRootLogicScript.cs`, `ChatRootLogic.cs`, `DailyMissionRootLogic.cs` |
| 122–126 | `send_mail`, `mail_operation`, `add_friend`, `del_friend`, `request_update_friend_useinfo` | `h_send_mail`, `h_mail_operation`, `h_add_friend`, `h_del_friend` | `MailUIRootLogic.cs`, `FriendRootLogic.cs` |
| 129/115 | `sell_item`, `use_item` | `h_sell_item` (real ItemData vendor price), `h_use_item` | `BackPackRootLogicScript.cs`, `ItemUseRootLogic.cs` |
| 139–141 | `request_update_storagepack`, `put/take_item_storagepack` | `h_request_update_storagepack`, `h_put_item_storagepack`, `h_take_item_storagepack` | `WareHouseRootLogic.cs` |
| **167** | `equip_enhance` | `h_equip_enhance` | `EnhanceUIRootLogic.cs` |
| **183/184/303** | `equip_refine`, `equip_inhert`, `equip_appraise` | `h_equip_refine`, `h_equip_inhert`, `h_equip_appraise` | `StrengthenUIRootLogic.cs`, `InhertUIRootLogic.cs`, `AppraiseRootLogic.cs` |
| 185/186 | `equip_badge`, `unequip_badge` | `h_equip_badge`, `h_unequip_badge` | `BadgeRootLogic.cs`, `BackPackRootLogicScript.cs` |
| **199** | `badge_merge` | `h_badge_merge` | `BadgeMergeRootLogic.cs` |
| 200/202 | `equip_fashion_item`, `unequip_fashion_item` | `h_equip_fashion`, `h_unequip_fashion` | `FashionRootLogic.cs` |
| 143–147 | `ask_shop_list`, `buy_item`, etc. | `h_ask_shop_list`, `h_buy_item` | `ShopRootLogic.cs` |
| 150–156 | `equip_item`/skill tree | `h_skill_level_up`, `h_skill_use` | `SkillRootLogic.cs`, `JueseJiNengQuLogic.cs` |
| 230–* | `retrieve_account`, `game_check`, `update_client_state`, `refresh_online_state`, heartbeats | handlers | `NetReceiver.cs`, `PlayerData.cs` |
| 300s | guild create/join/leave/log/... | `server/handlers_guild_battle.py` mixin | `GuildRootLogic.cs`, `GuildBattleRootLogic.cs` |
| 400s | PvP / rank / wild battles | `server/handlers_pvp.py`, `server/handlers_wild.py` mixins | `PVP*RootLogic.cs`, `WildMap*` |
| 500s | world-entry pushes (`enter_map`, `main_player_create`, `aoi_*`, `npc_create`, `refresh_online_state`, …) | `server/world.py` encoders + `_WORLD_ENTRY_PUSHES` | `ObjManager.cs`, `LoadingWindow.cs`, captured dev frames |
| 540 | `sync_skill_info` push + client ack | `h_sync_skill_info` (consumes ack) | `sync_skill_info_handler.cs` |
| 601 | `ask_confirm` (server→client prompt) | none (client-local dialog; never sent by us) | `ask_confirm_handler.cs` |

## Verified handshake (session, live tested)

```
visitor → verfiy ok → login → character_list → request_random_name
→ character_create → character_pick → {world-entry pushes} → gate close
→ fresh connect → verfiy → login → map_ready → refresh_online_state
→ in-game (heartbeats)
```

## Encoding notes

- `character.equip` (field 9), `badge_equip`, `fashion_equip` use
  `map<long, gameitem>` bodies of *consecutive* `u32 len + object` records
  (no leading total) — use `_split_object_array` in `server/world.py`.
- `main_player_create` (504) is pushed verbatim from a 1,453-byte captured
  template (`server/data/my_player_template.bin`) patched for id/name; double
  wrapping it breaks the client's `SprotoType.character.decode`.
- The v235 client only completes scene load on a *fresh* game connection, so
  `h_character_pick` closes the gate ~1.5 s after the world-entry burst.