# Database Schema & Persistence

SQLite database managed by `server/db.py` (`Database` class). Path defaults to
`atg_server.db` in the working directory (override with `ATG_DB` env).
`accounts`/`characters` are the two root entities; `characters.current` makes
the picked character survive the game-hop reconnect.

## Tables

### accounts
| column | type | notes |
|--------|------|-------|
| id | INTEGER PK | account id returned by `visitor` |
| account_key | TEXT | 32-hex key echoed by `verfiy`, proves possession |
| created_at / last_login | INTEGER | epoch |

### characters
| column | type | notes |
|--------|------|-------|
| id | INTEGER PK | |
| account_id | INTEGER FK | owner |
| name | TEXT UNIQUE | |
| level / exp / sex / profession | INTEGER | profession: 0 Batfighter, 1 Boxer, 2 Gunner |
| hp / max_hp | INTEGER | |
| gold / gold2 / diamond | INTEGER | currencies mirror `MONEY_TYPE`/ItemData 1001/1002/1003: `gold`=cash (`CURRENCY_CASH`), `gold2`=gold/ingot (`CURRENCY_INGOT`), `diamond`=`CURRENCY_DIAMOND` |
| car_id / using_car | INTEGER | owned/selected car |
| map_id | TEXT | default `'11'` (main city) |
| pos_x/y/z/o | INTEGER | last position |
| data | TEXT JSON | `equip_quality{slot}`, unlock flags, consumables |
| created_at / current | INTEGER | `current=1` ⇒ this account's picked character |

### items / item_attrs / equip_slots / storagepack
| table | columns | notes |
|-------|---------|-------|
| items | id PK, char_id, item_id, count | bag stacks (UNIQUE char_id+item_id) |
| item_attrs | char_id, item_id, quality, level, appraise, random_attri JSON | per-item-id attributes (PK char_id+item_id) |
| equip_slots | char_id, slot, item_id | slot: 0 weapon, 1 armor, 2 badge, 3 fashion |
| storagepack | char_id, item_id, count | warehouse stacks |

Worn gear wire index = `10000 + slot`; bag wire index = the `items.id` row id.

### missions
`id, char_id, mission_id, progress, state (0 active /1 done /2 finished), accepted_at` — UNIQUE(char_id, mission_id).

### guilds / guild_members / guild_requests / guild_log
Guild core: `guilds(id, name UNIQUE, leader, notice, gold, level, created_at)`;
`guild_members(guild_id, char_id, name, job 0 leader/1 officer/2 member, joined_at)`;
`guild_requests` pending joins; `guild_log` activity feed.

### friends / mails
`friends(char_id, friend_id)`; `mails(id, char_id, sender, title, body, gold, diamond, collected, created_at)` — mail attachments pay on claim.

### progress / skills
`progress(char_id, key, value)` — arbitrary flags/key-values (unlocks, one-shot
rewards, merge receipts). `skills(char_id, skill_id, level)`.

### pvp_history / guild_battle*
`pvp_history(id, char_id, blob, created_at)` — fight replays.
`guild_battle(guild_id, week, score)` PK(guild_id, week);
`guild_battle_members(guild_id, week, name, job)`;
`guild_battle_guess(char_id, week, guild, amount, settled)`.

### consign
`consign(id PK AUTOINCREMENT, char_id→characters(id), item_id, item_count,
price, time_type, item_type, quality, level, start_time)` — auction-house
listings; `(1 << time_type) * 12h` duration, sell price per unit.

## Lifecycle

- `ATG_FRESH_DB=1 python -m server.main` or `python3 tools/reset_db.py` drop
  and recreate every table — used by the repeatable test harness.
- All reads go through sqlite3 `Row` (dict-like); writes commit per operation
  (no WAL; single-process server intended).