"""SQLite persistence for accounts, characters, inventory, and missions.

Accounts store the visitor id/key pair the client saves on first launch; the
key acts as the account password for `verfiy`. Characters keep a JSON blob of
the create-request fields plus live world state (position, level).

Economy tables:
  * currency columns on `characters` (gold / diamond)
  * `items`      — backpack: one row per (character, item) stack
  * `missions`   — one row per accepted mission per character
"""

import json
import os
import secrets
import sqlite3
import time

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_key TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    last_login  INTEGER
);

CREATE TABLE IF NOT EXISTS characters (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts(id),
    name        TEXT NOT NULL,
    level       INTEGER NOT NULL DEFAULT 1,
    sex         INTEGER NOT NULL DEFAULT 0,
    profession  INTEGER NOT NULL DEFAULT 0,   -- 0 Batfighter, 1 Boxer, 2 Gunner
    exp         INTEGER NOT NULL DEFAULT 0,
    hp          INTEGER NOT NULL DEFAULT 100,
    max_hp      INTEGER NOT NULL DEFAULT 100,
    gold        INTEGER NOT NULL DEFAULT 5000,   -- cash (ItemData 1001)
    gold2       INTEGER NOT NULL DEFAULT 0,       -- ingot (ItemData 1002)
    car_id      INTEGER,
    using_car   INTEGER NOT NULL DEFAULT 0,
    diamond     INTEGER NOT NULL DEFAULT 20,      -- diamond (ItemData 1003)
    contribute  INTEGER NOT NULL DEFAULT 0,       -- guild contribution (ItemData 1004)
    pk_mode     INTEGER NOT NULL DEFAULT 0,       -- 0 peace, 1 all, 2 guild, 3 team
    potion_index INTEGER NOT NULL DEFAULT 0,    -- selected quick-use potion (change_potion 185)
    car_colors  TEXT NOT NULL DEFAULT '{}',     -- mount colors: {"<mountId>":{"owned":[..],"select":..}}
    -- map 1 is the client's LoadingScene placeholder; the real main city is 11
    map_id      TEXT NOT NULL DEFAULT '11',
    pos_x       INTEGER NOT NULL DEFAULT 0,
    pos_y       INTEGER NOT NULL DEFAULT 0,
    pos_z       INTEGER NOT NULL DEFAULT 0,
    pos_o       INTEGER NOT NULL DEFAULT 0,
    data        TEXT NOT NULL DEFAULT '{}',
    created_at  INTEGER NOT NULL,
    current     INTEGER NOT NULL DEFAULT 0,  -- 1 = this account's picked char
    UNIQUE(name)
);

CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    item_id     INTEGER NOT NULL,
    count       INTEGER NOT NULL DEFAULT 1,
    UNIQUE(char_id, item_id)
);

CREATE TABLE IF NOT EXISTS item_attrs (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    item_id     INTEGER NOT NULL,
    quality     INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 0,
    appraise    INTEGER NOT NULL DEFAULT 0,
    random_attri TEXT       NOT NULL DEFAULT '[]',  -- JSON array of random_attri
    parm        TEXT       NOT NULL DEFAULT '[0,0,0,0,0,1,0,0]',  -- gameitem.parm
    PRIMARY KEY (char_id, item_id)
);

CREATE TABLE IF NOT EXISTS sex_mini_scores (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    activity_id TEXT    NOT NULL,
    day         TEXT    NOT NULL,                   -- YYYY-MM-DD reset key
    score       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (char_id, activity_id, day)
);

CREATE TABLE IF NOT EXISTS consign (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,   -- listing id (consign_item.id)
    char_id    INTEGER NOT NULL REFERENCES characters(id),
    item_id    INTEGER NOT NULL,
    item_count INTEGER NOT NULL,
    price      INTEGER NOT NULL,   -- single-item price (DIAMOND)
    time_type  INTEGER NOT NULL,   -- 0/1/2 -> (1<<t)*12h listing duration
    start_time INTEGER NOT NULL,
    item_type  INTEGER NOT NULL,   -- client GameDefine.ITEM_TYPE (sell remit)
    quality    INTEGER NOT NULL DEFAULT 0,
    level      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id   INTEGER NOT NULL,                 -- character id
    sender_name TEXT NOT NULL,
    profession  INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 1,
    comb_value  INTEGER NOT NULL DEFAULT 0,
    guild_id    INTEGER NOT NULL DEFAULT 0,
    guild_name  TEXT NOT NULL DEFAULT '',
    target_id   INTEGER NOT NULL DEFAULT 0,       -- PRIVATE recipient (0 = public)
    chattype    INTEGER NOT NULL,                 -- CHAT_CHANNEL_TYPE
    linktype    INTEGER NOT NULL DEFAULT -1,
    chat_info   TEXT NOT NULL DEFAULT '',
    intdata     TEXT NOT NULL DEFAULT '[]',       -- JSON <long> list
    stringdata  TEXT NOT NULL DEFAULT '[]',       -- JSON <string> list
    ts          INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS missions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    mission_id  INTEGER NOT NULL,
    progress    INTEGER NOT NULL DEFAULT 0,
    state       INTEGER NOT NULL DEFAULT 0,   -- 0 active, 1 done (claimable), 2 finished
    accepted_at INTEGER NOT NULL,
    UNIQUE(char_id, mission_id)
);

CREATE TABLE IF NOT EXISTS equip_slots (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    slot        INTEGER NOT NULL,             -- 0 weapon, 1 armor, 2 badge, 3 fashion
    item_id     INTEGER NOT NULL,
    UNIQUE(char_id, slot)
);

CREATE TABLE IF NOT EXISTS storagepack (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    item_id     INTEGER NOT NULL,
    count       INTEGER NOT NULL DEFAULT 1,
    UNIQUE(char_id, item_id)
);

CREATE TABLE IF NOT EXISTS guilds (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    leader      TEXT NOT NULL,
    notice      TEXT NOT NULL DEFAULT '',
    gold        INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 1,
    exp         INTEGER NOT NULL DEFAULT 0,        -- guild exp (GuildLevelData thresholds)
    all_contribute INTEGER NOT NULL DEFAULT 0,     -- lifetime guild contribution
    is_need_appro INTEGER NOT NULL DEFAULT 0,      -- 1 = join requires approval
    icon        INTEGER NOT NULL DEFAULT 0,
    dance_index INTEGER NOT NULL DEFAULT 0,        -- guild dance slot (1-based, 0 none)
    dance_tool_end INTEGER NOT NULL DEFAULT 0,     -- guild dance sound-box expiry (unix)
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS guild_donate (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    day         INTEGER NOT NULL,                  -- YYYYMMDD of the donate attempt
    donate_id   TEXT NOT NULL,
    count       INTEGER NOT NULL DEFAULT 0,        -- used this day (GuildDonateData.DonateCount limit)
    PRIMARY KEY (guild_id, day, donate_id)
);

CREATE TABLE IF NOT EXISTS guild_members (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    name        TEXT NOT NULL,
    job         INTEGER NOT NULL DEFAULT 2,   -- 0 leader, 1 officer, 2 member
    contribute  INTEGER NOT NULL DEFAULT 0,   -- spendable guild contribution
    all_contribute INTEGER NOT NULL DEFAULT 0,  -- lifetime contribution
    joined_at   INTEGER NOT NULL,
    UNIQUE(guild_id, char_id)
);

CREATE TABLE IF NOT EXISTS guild_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    name        TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    UNIQUE(guild_id, char_id)
);

CREATE TABLE IF NOT EXISTS guild_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    entry       TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS guild_skill (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    skill_type  INTEGER NOT NULL,               -- GuildSkillData.GuildSkillType
    level       INTEGER NOT NULL DEFAULT 0,     -- current level (log-scaled)
    PRIMARY KEY (guild_id, skill_type)
);

CREATE TABLE IF NOT EXISTS guild_star (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    star_id     TEXT NOT NULL,                  -- GuildStarData.ID
    state       INTEGER NOT NULL DEFAULT 0,     -- 0 locked, 1 active
    PRIMARY KEY (guild_id, star_id)
);

CREATE TABLE IF NOT EXISTS friends (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    friend_id   INTEGER NOT NULL REFERENCES characters(id),
    status      INTEGER NOT NULL DEFAULT 1,  -- 1 confirmed, 0 pending apply
    UNIQUE(char_id, friend_id)
);
CREATE TABLE IF NOT EXISTS enemies (
    char_id      INTEGER NOT NULL REFERENCES characters(id),
    enemy_id     INTEGER NOT NULL REFERENCES characters(id),
    friend_score INTEGER NOT NULL DEFAULT 0,
    time_info    INTEGER NOT NULL DEFAULT 0,
    UNIQUE(char_id, enemy_id)
);

CREATE TABLE IF NOT EXISTS mails (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    sender      TEXT NOT NULL,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    gold        INTEGER NOT NULL DEFAULT 0,
    diamond     INTEGER NOT NULL DEFAULT 0,
    collected   INTEGER NOT NULL DEFAULT 0,
    read        INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sender      TEXT NOT NULL,
    email       TEXT NOT NULL DEFAULT '',
    subject     TEXT NOT NULL DEFAULT '',
    context     TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS progress (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    key         TEXT NOT NULL,
    value       INTEGER NOT NULL DEFAULT 0,
    UNIQUE(char_id, key)
);

-- server-wide flags (round-resolution markers, one-shot events) not owned by
-- any single character.
CREATE TABLE IF NOT EXISTS sys_flags (
    key     TEXT PRIMARY KEY,
    value   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS skills (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    skill_id    INTEGER NOT NULL,
    level       INTEGER NOT NULL DEFAULT 1,
    pos         INTEGER NOT NULL DEFAULT -1,
    UNIQUE(char_id, skill_id)
);

CREATE TABLE IF NOT EXISTS pvp_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    blob        BLOB NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS guild_battle (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    week        INTEGER NOT NULL,
    score       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, week)
);

CREATE TABLE IF NOT EXISTS guild_battle_members (
    guild_id    INTEGER NOT NULL REFERENCES guilds(id),
    week        INTEGER NOT NULL,
    name        TEXT NOT NULL,
    job         INTEGER NOT NULL DEFAULT 2,
    PRIMARY KEY (guild_id, week, name)
);

CREATE TABLE IF NOT EXISTS guild_battle_guess (
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    week        INTEGER NOT NULL,
    guild       TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    settled     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (char_id, week)
);

-- guild city capture state (request_guild_map_info 319/689): one row per
-- GuildCaptureData node; empty until a guild captures the node.
CREATE TABLE IF NOT EXISTS guild_capture (
    map_id        TEXT PRIMARY KEY,
    guild_id      INTEGER NOT NULL DEFAULT 0,
    guild_name    TEXT NOT NULL DEFAULT '',
    guild_icon    INTEGER NOT NULL DEFAULT 0,
    require_state INTEGER NOT NULL DEFAULT 0   -- 0 none/1 claimable/2 claimed
);

-- city domination (request_domin_info 310/684): one row per DominData
-- building; `state` 0 = unowned, 1 = owned by `guild_id`.
CREATE TABLE IF NOT EXISTS dominium (
    id             INTEGER PRIMARY KEY,
    state          INTEGER NOT NULL DEFAULT 0,
    guild_id       INTEGER NOT NULL DEFAULT 0,
    guild_name     TEXT NOT NULL DEFAULT '',
    server_id      INTEGER NOT NULL DEFAULT 0,
    donmin_time    INTEGER NOT NULL DEFAULT 0,
    end_time       INTEGER NOT NULL DEFAULT 0,
    res_time1      INTEGER NOT NULL DEFAULT 0,
    res_count1     INTEGER NOT NULL DEFAULT 0,
    res_time2      INTEGER NOT NULL DEFAULT 0,
    res_count2     INTEGER NOT NULL DEFAULT 0,
    res_end_time1  INTEGER NOT NULL DEFAULT 0,
    res_end_time2  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS teams (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    leader      INTEGER NOT NULL REFERENCES characters(id),
    goal_id     TEXT NOT NULL DEFAULT '',
    min_level   INTEGER NOT NULL DEFAULT 1,
    max_level   INTEGER NOT NULL DEFAULT 99,
    is_verify   INTEGER NOT NULL DEFAULT 0,  -- wire isVerfiy: 0 = verify required
    recruit     INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_members (
    team_id     INTEGER NOT NULL REFERENCES teams(id),
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    member_type INTEGER NOT NULL DEFAULT 1,  -- 0 leader, 1 member
    joined_at   INTEGER NOT NULL,
    UNIQUE(team_id, char_id)
);

CREATE TABLE IF NOT EXISTS team_applies (
    team_id     INTEGER NOT NULL REFERENCES teams(id),
    char_id     INTEGER NOT NULL REFERENCES characters(id),
    apply_time  INTEGER NOT NULL,
    UNIQUE(team_id, char_id)
);

CREATE TABLE IF NOT EXISTS team_copy_sessions (
    session     INTEGER PRIMARY KEY,
    team_id     INTEGER NOT NULL REFERENCES teams(id),
    goal_id     TEXT NOT NULL,
    goal_type   INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_copy_acks (
    session     INTEGER NOT NULL REFERENCES team_copy_sessions(session),
    char_id     INTEGER NOT NULL,
    state       INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (session, char_id)
);
"""


class Database:
    def __init__(self, path: str = "atg_server.db") -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._closed = False
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        # migrate pre-economy databases: add the currency columns if missing
        cols = {r["name"] for r in self._conn.execute(
            "PRAGMA table_info(characters)")}
        if "gold" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN gold INTEGER NOT NULL DEFAULT 5000")
        if "diamond" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN diamond INTEGER NOT NULL DEFAULT 20")
        if "gold2" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN gold2 INTEGER NOT NULL DEFAULT 0")
        if "contribute" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN contribute INTEGER"
                " NOT NULL DEFAULT 0")
        if "pk_mode" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN pk_mode INTEGER"
                " NOT NULL DEFAULT 0")
        if "potion_index" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN potion_index INTEGER"
                " NOT NULL DEFAULT 0")
        if "car_colors" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN car_colors TEXT"
                " NOT NULL DEFAULT '{}'")
        mcols = {r["name"] for r in self._conn.execute(
            "PRAGMA table_info(mails)")}
        if "read" not in mcols:
            self._conn.execute(
                "ALTER TABLE mails ADD COLUMN read INTEGER NOT NULL DEFAULT 0")
        fcols = {r["name"] for r in self._conn.execute(
            "PRAGMA table_info(friends)")}
        if "status" not in fcols:
            self._conn.execute(
                "ALTER TABLE friends ADD COLUMN status INTEGER"
                " NOT NULL DEFAULT 1")
        gcols = {r["name"] for r in self._conn.execute(
            "PRAGMA table_info(guilds)")}
        if "exp" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN exp INTEGER NOT NULL DEFAULT 0")
        if "all_contribute" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN all_contribute INTEGER"
                " NOT NULL DEFAULT 0")
        if "is_need_appro" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN is_need_appro INTEGER"
                " NOT NULL DEFAULT 0")
        if "icon" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN icon INTEGER NOT NULL DEFAULT 0")
        if "dance_index" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN dance_index INTEGER"
                " NOT NULL DEFAULT 0")
        if "dance_tool_end" not in gcols:
            self._conn.execute(
                "ALTER TABLE guilds ADD COLUMN dance_tool_end INTEGER"
                " NOT NULL DEFAULT 0")
        mcols = {r["name"] for r in self._conn.execute(
            "PRAGMA table_info(guild_members)")}
        if "contribute" not in mcols:
            self._conn.execute(
                "ALTER TABLE guild_members ADD COLUMN contribute INTEGER"
                " NOT NULL DEFAULT 0")
        if "all_contribute" not in mcols:
            self._conn.execute(
                "ALTER TABLE guild_members ADD COLUMN all_contribute INTEGER"
                " NOT NULL DEFAULT 0")
        if "profession" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN profession INTEGER"
                " NOT NULL DEFAULT 0")
        if "current" not in cols:
            self._conn.execute(
                "ALTER TABLE characters ADD COLUMN current INTEGER NOT NULL DEFAULT 0")
        if "parm" not in {r["name"] for r in self._conn.execute(
                "PRAGMA table_info(item_attrs)")}:
            self._conn.execute(
                "ALTER TABLE item_attrs ADD COLUMN parm TEXT"
                " NOT NULL DEFAULT '[0,0,0,0,0,1,0,0]'")
        if "pos" not in {r["name"] for r in self._conn.execute(
                "PRAGMA table_info(skills)")}:
            self._conn.execute(
                "ALTER TABLE skills ADD COLUMN pos INTEGER NOT NULL DEFAULT -1")
        # v1: skill-bar positions. v0 stored DEFAULT 10 for "never dragged",
        # which build_skill_positions read as a deliberate move-to-book and
        # emptied every fresh bar; -1 is now the unset sentinel (see
        # build_skill_positions). Converted once so real pool drags (pos 10)
        # survive future restarts.
        if self._conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            self._conn.execute("UPDATE skills SET pos = -1 WHERE pos = 10")
            self._conn.execute("PRAGMA user_version = 1")
        # migrate legacy rows saved with map_id '1' — that id is the client's
        # LoadingScene placeholder and hangs the world-entry loader
        self._conn.execute(
            "UPDATE characters SET map_id = '11' WHERE map_id = '1'")
        self._conn.commit()

    # -- accounts -----------------------------------------------------
    def create_account(self):
        """Create a visitor account, returning (id, key)."""
        key = secrets.token_hex(16)
        now = int(time.time())
        cur = self._conn.execute(
            "INSERT INTO accounts (account_key, created_at) VALUES (?, ?)",
            (key, now),
        )
        self._conn.commit()
        return cur.lastrowid, key

    def get_or_create_account(self):
        """Visitor registration: return a FRESH account (id, key) per call.

        The client only sends `visitor` when it has no saved account
        (LoginRootLogic.ConnectSuccess -> VisitorRequest when
        PlayerData.GetPlayerAccountId() is empty), then stores the returned
        id/key and logs in with `verfiy` on every later launch. So minting a
        new account here is correct: every device/install gets its own
        isolated save, and existing saves keep working via `verfiy`.

        Set config.STABLE_VISITOR to opt back into the legacy heuristic that
        reused the account holding the most characters."""
        if config.STABLE_VISITOR:
            row = self._conn.execute(
                "SELECT a.id AS id, a.account_key AS account_key FROM accounts a"
                " LEFT JOIN characters c ON c.account_id = a.id"
                " GROUP BY a.id ORDER BY COUNT(c.id) DESC, a.id ASC LIMIT 1",
            ).fetchone()
            if row is not None:
                return row["id"], row["account_key"]
        return self.create_account()

    def verify_account(self, account_id: int, key: str):
        """Return the account row if id/key match, else None."""
        row = self._conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND account_key = ?",
            (account_id, key),
        ).fetchone()
        if row is None:
            return None
        self._conn.execute(
            "UPDATE accounts SET last_login = ? WHERE id = ?",
            (int(time.time()), account_id),
        )
        self._conn.commit()
        return row

    # -- characters -----------------------------------------------------
    def list_characters(self, account_id: int):
        return self._conn.execute(
            "SELECT * FROM characters WHERE account_id = ? ORDER BY id",
            (account_id,),
        ).fetchall()

    def get_character(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM characters WHERE id = ?", (char_id,)
        ).fetchone()

    def get_character_by_name(self, name: str):
        return self._conn.execute(
            "SELECT * FROM characters WHERE name = ?", (name,)
        ).fetchone()

    def list_all_characters(self):
        """Every character across accounts (used by the random "add friend"
        list — the dev server returns strangers regardless of account)."""
        return self._conn.execute(
            "SELECT * FROM characters ORDER BY id"
        ).fetchall()

    def set_current_character(self, account_id: int, char_id: int) -> None:
        self._conn.execute(
            "UPDATE characters SET current = CASE WHEN id = ? THEN 1 ELSE 0 END "
            "WHERE account_id = ?", (char_id, account_id))
        self._conn.commit()

    def get_current_character(self, account_id: int):
        return self._conn.execute(
            "SELECT * FROM characters WHERE account_id = ? AND current = 1",
            (account_id,)).fetchone()

    def create_character(self, account_id: int, name: str, sex: int = 0,
                         level: int = 1, profession: int = 0,
                         extra: dict = None, gold: int = None):
        extra = extra or {}
        now = int(time.time())
        try:
            cur = self._conn.execute(
                "INSERT INTO characters (account_id, name, level, sex,"
                " profession, data, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (account_id, name, level, sex, profession,
                 json.dumps(extra), now),
            )
            if gold is not None:
                self._conn.execute(
                    "UPDATE characters SET gold = ? WHERE id = ?",
                    (int(gold), cur.lastrowid))
            self._conn.commit()
        except sqlite3.IntegrityError:
            return None  # duplicate name
        return self.get_character(cur.lastrowid)

    def save_position(self, char_id: int, map_id: str, x: int, y: int,
                      z: int, o: int) -> None:
        self._conn.execute(
            "UPDATE characters SET map_id = ?, pos_x = ?, pos_y = ?, pos_z = ?,"
            " pos_o = ? WHERE id = ?",
            (map_id, x, y, z, o, char_id),
        )
        self._conn.commit()

    def save_level(self, char_id: int, level: int) -> None:
        self._conn.execute(
            "UPDATE characters SET level = ? WHERE id = ?", (level, char_id)
        )
        self._conn.commit()

    # -- currency -------------------------------------------------------
    _CURRENCY_COL = {1: "gold", 2: "diamond", 3: "gold2", 4: "contribute"}

    def get_currency(self, char_id: int, currency: int) -> int:
        col = self._CURRENCY_COL.get(currency, "gold")
        row = self._conn.execute(
            "SELECT %s AS v FROM characters WHERE id = ?" % col, (char_id,)
        ).fetchone()
        return row["v"] if row else 0

    def add_currency(self, char_id: int, currency: int, amount: int) -> int:
        """Add (or spend, negative amount) currency; returns the new balance."""
        col = self._CURRENCY_COL.get(currency, "gold")
        bal = self.get_currency(char_id, currency)
        new_bal = max(0, bal + amount)
        self._conn.execute(
            "UPDATE characters SET %s = ? WHERE id = ?" % col, (new_bal, char_id)
        )
        self._conn.commit()
        return new_bal

    # -- items / backpack -----------------------------------------------
    def list_items(self, char_id: int):
        return self._conn.execute(
            "SELECT id, item_id, count FROM items WHERE char_id = ? ORDER BY item_id",
            (char_id,),
        ).fetchall()

    def get_item_count(self, char_id: int, item_id: int) -> int:
        row = self._conn.execute(
            "SELECT count FROM items WHERE char_id = ? AND item_id = ?",
            (char_id, item_id),
        ).fetchone()
        return row["count"] if row else 0

    def add_item(self, char_id: int, item_id: int, count: int) -> int:
        """Add `count` of `item_id` to the backpack; returns the new count."""
        new = max(0, self.get_item_count(char_id, item_id) + count)
        if new == 0:
            self._conn.execute(
                "DELETE FROM items WHERE char_id = ? AND item_id = ?",
                (char_id, item_id),
            )
        else:
            self._conn.execute(
                "INSERT INTO items (char_id, item_id, count) VALUES (?, ?, ?)"
                " ON CONFLICT(char_id, item_id) DO UPDATE SET count = ?",
                (char_id, item_id, new, new),
            )
        self._conn.commit()
        return new

    def get_item_by_index(self, char_id: int, index_id: int):
        """Container row for an indexId the client sends back in
        equip/use/sell: either a backpack row (`items.id`) or a worn item
        (`10000 + slot`, the EQUIPPACK index / "weapon index" the equip UI
        uses). Returns None when neither matches."""
        if index_id >= 10000:
            slot = index_id - 10000
            row = self._conn.execute(
                "SELECT item_id FROM equip_slots WHERE char_id = ? AND slot = ?",
                (char_id, slot),
            ).fetchone()
            if row is None:
                return None
            return {"id": index_id, "char_id": char_id,
                    "item_id": row["item_id"], "count": 1}
        return self._conn.execute(
            "SELECT * FROM items WHERE char_id = ? AND id = ?",
            (char_id, index_id),
        ).fetchone()

    def get_item_index(self, char_id: int, item_id: int) -> int:
        """Current bag container indexId of a stack (0 when absent)."""
        row = self._conn.execute(
            "SELECT id FROM items WHERE char_id = ? AND item_id = ?",
            (char_id, item_id),
        ).fetchone()
        return row["id"] if row else 0

    # -- per-item attributes (quality / level / appraise / random attrs) -------
    _PARM_VIEWED = [0, 0, 0, 0, 0, 1, 0, 0]

    # -- consign auction house ----------------------------------------------
    def create_consign(self, char_id: int, item_id: int, item_count: int,
                       price: int, time_type: int, item_type: int,
                       quality: int, level: int) -> int:
        cur = self._conn.execute(
            "INSERT INTO consign (char_id, item_id, item_count, price,"
            " time_type, start_time, item_type, quality, level)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (char_id, item_id, item_count, price, time_type,
             int(time.time()), item_type, quality, level),
        )
        self._conn.commit()
        return cur.lastrowid

    def get_consign(self, listing_id: int):
        return self._conn.execute(
            "SELECT * FROM consign WHERE id = ?", (listing_id,),
        ).fetchone()

    def delete_consign(self, listing_id: int) -> None:
        self._conn.execute("DELETE FROM consign WHERE id = ?", (listing_id,))
        self._conn.commit()

    def list_consign_seller(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM consign WHERE char_id = ? ORDER BY id",
            (char_id,),
        ).fetchall()

    def list_consign_market(self):
        return self._conn.execute(
            "SELECT * FROM consign ORDER BY id", ()).fetchall()

    def copy_item_attrs(self, src_char: int, dst_char: int,
                        item_id: int) -> None:
        """Replicate a seller's stored item attributes (quality/level/...
        random attrs) onto the buyer's copy of the same item id."""
        a = self.get_item_attr(src_char, item_id)
        self.set_item_attr(dst_char, item_id, **a)

    def get_item_attr(self, char_id: int, item_id: int) -> dict:
        row = self._conn.execute(
            "SELECT quality, level, appraise, random_attri, parm FROM item_attrs"
            " WHERE char_id = ? AND item_id = ?", (char_id, item_id),
        ).fetchone()
        if row is None:
            return {"quality": 0, "level": 0, "appraise": 0,
                    "random_attri": [], "parm": list(self._PARM_VIEWED)}
        try:
            ra = json.loads(row["random_attri"] or "[]")
        except ValueError:
            ra = []
        try:
            parm = json.loads(row["parm"] or "[]")
        except ValueError:
            parm = []
        if not isinstance(parm, list):
            parm = []
        return {"quality": row["quality"], "level": row["level"],
                "appraise": row["appraise"], "random_attri": ra, "parm": parm}

    def set_item_attr(self, char_id: int, item_id: int, **attrs) -> None:
        cur = self.get_item_attr(char_id, item_id)
        for k, v in attrs.items():
            cur[k] = v
        self._conn.execute(
            "INSERT INTO item_attrs (char_id, item_id, quality, level,"
            " appraise, random_attri, parm) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(char_id, item_id) DO UPDATE SET"
            " quality = excluded.quality, level = excluded.level,"
            " appraise = excluded.appraise, random_attri = excluded.random_attri,"
            " parm = excluded.parm",
            (char_id, item_id, int(cur["quality"]), int(cur["level"]),
             int(cur["appraise"]), json.dumps(cur["random_attri"]),
             json.dumps(cur.get("parm") or self._PARM_VIEWED)),
        )
        self._conn.commit()

    def clear_item_attr(self, char_id: int, item_id: int) -> None:
        self._conn.execute(
            "DELETE FROM item_attrs WHERE char_id = ? AND item_id = ?",
            (char_id, item_id),
        )
        self._conn.commit()

    def list_item_attrs(self, char_id: int) -> dict:
        rows = self._conn.execute(
            "SELECT item_id, quality, level, appraise, random_attri, parm"
            " FROM item_attrs WHERE char_id = ?", (char_id,),
        ).fetchall()
        out = {}
        for r in rows:
            try:
                ra = json.loads(r["random_attri"] or "[]")
            except ValueError:
                ra = []
            try:
                parm = json.loads(r["parm"] or "[]")
            except ValueError:
                parm = []
            if not isinstance(parm, list):
                parm = []
            out[r["item_id"]] = {"quality": r["quality"], "level": r["level"],
                                 "appraise": r["appraise"], "random_attri": ra,
                                 "parm": parm}
        return out

    def mark_item_viewed(self, char_id: int, index_id: int) -> None:
        """Set gameitem.parm[5] (new-item flag) to viewed for a bag item."""
        row = self.get_item_by_index(char_id, index_id)
        if row is None or index_id >= 10000:
            return
        attr = self.get_item_attr(char_id, row["item_id"])
        parm = attr.get("parm") or list(self._PARM_VIEWED)
        if len(parm) <= 5:
            parm = list(self._PARM_VIEWED)
        if parm[5] == 0:
            parm[5] = 1
            self.set_item_attr(char_id, row["item_id"], parm=parm)

    # -- chat persistence --------------------------------------------------
    def add_chat(self, sender_id: int, sender_name: str, profession: int,
                 level: int, comb_value: int, guild_id: int, guild_name: str,
                 chattype: int, linktype: int, chat_info: str,
                 intdata: list, stringdata: list,
                 target_id: int = 0) -> int:
        cur = self._conn.execute(
            "INSERT INTO chat_messages (sender_id, sender_name, profession,"
            " level, comb_value, guild_id, guild_name, target_id, chattype,"
            " linktype, chat_info, intdata, stringdata, ts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sender_id, sender_name, profession, level, comb_value,
             guild_id, guild_name, target_id, chattype, linktype, chat_info,
             json.dumps(list(intdata or [])), json.dumps(list(stringdata or [])),
             int(time.time())),
        )
        self._conn.commit()
        return cur.lastrowid

    def recent_chat(self, chattype: int, guild_id: int = 0, limit: int = 20):
        """Recent public (WORLD) or GUILD channel messages, oldest-last up to
        `limit`. World history is global; guild history is scoped to the guild."""
        if chattype == 4:   # GUILD
            rows = self._conn.execute(
                "SELECT * FROM chat_messages WHERE chattype = 4"
                " AND guild_id = ? ORDER BY id DESC LIMIT ?",
                (guild_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM chat_messages WHERE chattype = ?"
                " ORDER BY id DESC LIMIT ?", (chattype, limit),
            ).fetchall()
        return list(reversed(rows))

    def pending_private_chat(self, char_id: int, limit: int = 50):
        """Undelivered PRIVATE messages addressed to `char_id`."""
        return self._conn.execute(
            "SELECT * FROM chat_messages WHERE chattype = 5"
            " AND target_id = ? ORDER BY id ASC LIMIT ?", (char_id, limit),
        ).fetchall()

    def clear_private_chat(self, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM chat_messages WHERE chattype = 5 AND target_id = ?",
            (char_id,),
        )
        self._conn.commit()

    # -- missions ---------------------------------------------------------
    def list_missions(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM missions WHERE char_id = ? ORDER BY mission_id",
            (char_id,),
        ).fetchall()

    def get_mission(self, char_id: int, mission_id: int):
        return self._conn.execute(
            "SELECT * FROM missions WHERE char_id = ? AND mission_id = ?",
            (char_id, mission_id),
        ).fetchone()

    def accept_mission(self, char_id: int, mission_id: int) -> bool:
        try:
            self._conn.execute(
                "INSERT INTO missions (char_id, mission_id, accepted_at)"
                " VALUES (?, ?, ?)",
                (char_id, mission_id, int(time.time())),
            )
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False  # already accepted

    def set_mission_progress(self, char_id: int, mission_id: int,
                             progress: int, state: int) -> None:
        self._conn.execute(
            "UPDATE missions SET progress = ?, state = ?"
            " WHERE char_id = ? AND mission_id = ?",
            (progress, state, char_id, mission_id),
        )
        self._conn.commit()

    def finish_mission(self, char_id: int, mission_id: int) -> None:
        self._conn.execute(
            "DELETE FROM missions WHERE char_id = ? AND mission_id = ?",
            (char_id, mission_id),
        )
        self._conn.commit()

    # -- exp / hp --------------------------------------------------------
    def add_exp(self, char_id: int, amount: int) -> int:
        """Add exp and level up on the REAL BaseLvData per-level Exp curve.

        The threshold is `BaseLvData.Exp` for the current level (the client's
        ExpBar divides `CurEXP` by `GetLevelDataByLevel(Level).Exp`). Each
        level-up moves the character's base HP to the new level's BaseLvData
        HP while preserving the equipment-granted surplus, and full-heals.
        Capped at config.MAX_LEVEL (the table's last row).

        Returns (level, exp_left).
        """
        from . import game_data as GD
        self._conn.execute(
            "UPDATE characters SET exp = exp + ? WHERE id = ?",
            (amount, char_id),
        )
        row = self._conn.execute(
            "SELECT level, exp, max_hp, profession FROM characters WHERE id = ?",
            (char_id,),
        ).fetchone()
        level, exp, max_hp, profession = (row["level"], row["exp"],
                                          row["max_hp"], row["profession"])
        leveled = False
        extra_hp = 0
        while level < config.MAX_LEVEL:
            need = GD.base_stats(level, profession).get("exp", 0) or 1000 * level
            if exp < need:
                break
            exp -= need
            if not leveled:
                # capture the gear+refine HP surplus over the old base once
                base_hp = GD.base_stats(level, profession).get("hp", 0)
                extra_hp = max_hp - base_hp
                leveled = True
            level += 1
        if leveled:
            new_base = GD.base_stats(level, profession).get("hp", 0)
            max_hp = max(new_base, new_base + extra_hp)   # full heal
            self._conn.execute(
                "UPDATE characters SET level = ?, exp = ?, max_hp = ?,"
                " hp = ? WHERE id = ?",
                (level, exp, max_hp, max_hp, char_id),
            )
        else:
            self._conn.execute(
                "UPDATE characters SET level = ?, exp = ? WHERE id = ?",
                (level, exp, char_id),
            )
        self._conn.commit()
        return level, exp

    def get_level(self, char_id: int) -> int:
        row = self._conn.execute(
            "SELECT level FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        return row["level"] if row else 0

    def get_hp(self, char_id: int):
        row = self._conn.execute(
            "SELECT hp, max_hp FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        return (row["hp"], row["max_hp"]) if row else (0, 0)

    def set_hp(self, char_id: int, hp: int) -> int:
        row = self._conn.execute(
            "SELECT max_hp FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        max_hp = row["max_hp"] if row else 100
        hp = max(0, min(hp, max_hp))
        self._conn.execute(
            "UPDATE characters SET hp = ? WHERE id = ?", (hp, char_id))
        self._conn.commit()
        return hp

    def set_max_hp(self, char_id: int, max_hp: int) -> None:
        self._conn.execute(
            "UPDATE characters SET max_hp = ? WHERE id = ?", (max_hp, char_id))
        self._conn.commit()

    def set_pk_mode(self, char_id: int, pk_mode: int) -> int:
        pk_mode = max(0, min(int(pk_mode), 3))
        self._conn.execute(
            "UPDATE characters SET pk_mode = ? WHERE id = ?",
            (pk_mode, char_id))
        self._conn.commit()
        return pk_mode

    def set_potion_index(self, char_id: int, potion_index: int) -> int:
        """Persist the quick-use potion the client selected (tag 185)."""
        potion_index = max(0, int(potion_index or 0))
        self._conn.execute(
            "UPDATE characters SET potion_index = ? WHERE id = ?",
            (potion_index, char_id))
        self._conn.commit()
        return potion_index

    # -- equipment / storage ---------------------------------------------
    def get_equipped(self, char_id: int, slot: int):
        row = self._conn.execute(
            "SELECT item_id FROM equip_slots WHERE char_id = ? AND slot = ?",
            (char_id, slot),
        ).fetchone()
        return row["item_id"] if row else None

    def set_equipped(self, char_id: int, slot: int, item_id) -> None:
        self._conn.execute(
            "DELETE FROM equip_slots WHERE char_id = ? AND slot = ?",
            (char_id, slot),
        )
        if item_id is not None:
            self._conn.execute(
                "INSERT INTO equip_slots (char_id, slot, item_id) VALUES (?, ?, ?)",
                (char_id, slot, item_id),
            )
        self._conn.commit()

    def list_equipped(self, char_id: int):
        return self._conn.execute(
            "SELECT slot, item_id FROM equip_slots WHERE char_id = ?", (char_id,)
        ).fetchall()

    def get_char_data(self, char_id: int) -> dict:
        row = self.get_character(char_id)
        if not row:
            return {}
        try:
            return json.loads(row["data"] or "{}")
        except (ValueError, TypeError):
            return {}

    def set_char_data(self, char_id: int, data: dict) -> None:
        self._conn.execute(
            "UPDATE characters SET data = ? WHERE id = ?",
            (json.dumps(data), char_id),
        )
        self._conn.commit()

    # -- title (声望/fame): {level, exp} held in char_data JSON ----------
    def get_title(self, char_id: int) -> dict:
        return dict(self.get_char_data(char_id).get("title") or
                    {"level": 0, "exp": 0})

    def set_title(self, char_id: int, level: int, exp: int) -> None:
        data = self.get_char_data(char_id)
        data["title"] = {"level": max(0, int(level)),
                         "exp": max(0, int(exp))}
        self.set_char_data(char_id, data)

    # -- welfare state (level rewards / level packs) ----------------------
    def _welfare_rewards(self, char_id: int, key: str) -> dict:
        return dict(self.get_char_data(char_id).get(key) or {})

    def get_level_rewards(self, char_id: int) -> dict:
        """{reward ID: claimed-state bitset} for the earn-at-level panel."""
        return self._welfare_rewards(char_id, "level_reward")

    def set_level_reward_state(self, char_id: int, reward_id: str,
                               state: int) -> None:
        data = self.get_char_data(char_id)
        rewards = dict(data.get("level_reward") or {})
        rewards[str(reward_id)] = int(state)
        data["level_reward"] = rewards
        self.set_char_data(char_id, data)

    def get_level_packs(self, char_id: int) -> dict:
        """{pack ID: state (0 locked / 1 claimable / 2 claimed)}."""
        return self._welfare_rewards(char_id, "level_pack")

    def set_level_pack_state(self, char_id: int, pack_id: str,
                             state: int) -> None:
        data = self.get_char_data(char_id)
        packs = dict(data.get("level_pack") or {})
        packs[str(pack_id)] = int(state)
        data["level_pack"] = packs
        self.set_char_data(char_id, data)

    def get_retrieve_state(self, char_id: int) -> tuple:
        """Return (day, {activity id: count}) for the make-up (找回) panel.

        Day-scoped: a stored day that is not today falls back to an empty
        count ledger (fresh daily retrieve allowance).
        """
        data = self.get_char_data(char_id)
        st = data.get("retrieve") or {}
        return str(st.get("day") or ""), dict(st.get("counts") or {})

    def set_retrieve_state(self, char_id: int, day: str,
                           counts: dict) -> None:
        data = self.get_char_data(char_id)
        data["retrieve"] = {"day": day, "counts": counts}
        self.set_char_data(char_id, data)

    def get_escort_state(self, char_id: int) -> tuple:
        """Return (day, {escort id: plays started}) for the daily escort pool.

        Day-scoped like the retrieve ledger: a stored day that is not today
        falls back to an empty count ledger so each day's EscortData.MaxPlayNum
        attempts are fresh. `counts` is what `_escort_cur` subtracts from
        MaxPlayNum to show the remaining pool, and `accept_mission` checks it
        server-side before admitting a Class-4/5 escort/robbery run.
        """
        data = self.get_char_data(char_id)
        st = data.get("escort") or {}
        return str(st.get("day") or ""), dict(st.get("counts") or {})

    def set_escort_state(self, char_id: int, day: str,
                         counts: dict) -> None:
        data = self.get_char_data(char_id)
        data["escort"] = {"day": day, "counts": counts}
        self.set_char_data(char_id, data)

    REFINE_PARTS = (1, 2, 3, 4)  # REFINE_PART: NECK/RING1/RING2/BELT

    def get_refine_levels(self, char_id: int) -> dict:
        """{str(REFINE_PART): level} saved under the character's data JSON."""
        return self.get_char_data(char_id).get("refine", {})

    def set_refine_level(self, char_id: int, part: int, level: int) -> None:
        data = self.get_char_data(char_id)
        refine = dict(data.get("refine", {}))
        refine[str(int(part))] = int(level)
        data["refine"] = refine
        self.set_char_data(char_id, data)

    def list_equipped_quality(self, char_id: int):
        """[(slot, item_id, quality)] for equipped gear; quality lives in the
        character's `data` JSON under equip_quality{slot}."""
        qualities = self.get_char_data(char_id).get("equip_quality", {})
        return [
            (r["slot"], r["item_id"], int(qualities.get(str(r["slot"]), 0)))
            for r in self.list_equipped(char_id)
        ]

    def list_storage(self, char_id: int):
        return self._conn.execute(
            "SELECT item_id, count FROM storagepack WHERE char_id = ?"
            " ORDER BY item_id", (char_id,),
        ).fetchall()

    def get_storage_count(self, char_id: int, item_id: int) -> int:
        row = self._conn.execute(
            "SELECT count FROM storagepack WHERE char_id = ? AND item_id = ?",
            (char_id, item_id),
        ).fetchone()
        return row["count"] if row else 0

    def add_storage(self, char_id: int, item_id: int, count: int) -> int:
        new = max(0, self.get_storage_count(char_id, item_id) + count)
        if new == 0:
            self._conn.execute(
                "DELETE FROM storagepack WHERE char_id = ? AND item_id = ?",
                (char_id, item_id),
            )
        else:
            self._conn.execute(
                "INSERT INTO storagepack (char_id, item_id, count) VALUES (?, ?, ?)"
                " ON CONFLICT(char_id, item_id) DO UPDATE SET count = ?",
                (char_id, item_id, new, new),
            )
        self._conn.commit()
        return new

    # -- guilds ------------------------------------------------------------
    def create_guild(self, name: str, leader_name: str, icon: int = 0,
                     notice: str = ""):
        try:
            cur = self._conn.execute(
                "INSERT INTO guilds (name, leader, icon, notice, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (name, leader_name, icon, notice, int(time.time())),
            )
            self._conn.commit()
        except sqlite3.IntegrityError:
            return None
        return self.get_guild(cur.lastrowid)

    def list_guild_ids_for_char(self, char_id: int) -> list:
        """Guild ids the character is a member of (incl. pending candidates)."""
        rows = self._conn.execute(
            "SELECT guild_id FROM guild_members WHERE char_id = ?",
            (char_id,)).fetchall()
        return [r["guild_id"] for r in rows]

    def get_guild(self, guild_id: int):
        return self._conn.execute(
            "SELECT * FROM guilds WHERE id = ?", (guild_id,)
        ).fetchone()

    def get_guild_by_member(self, char_id: int):
        row = self._conn.execute(
            "SELECT g.* FROM guilds g JOIN guild_members m ON m.guild_id = g.id"
            " WHERE m.char_id = ?", (char_id,),
        ).fetchone()
        return row

    def list_guilds(self):
        return self._conn.execute(
            "SELECT * FROM guilds ORDER BY id").fetchall()

    def search_guilds(self, pattern: str):
        return self._conn.execute(
            "SELECT * FROM guilds WHERE name LIKE ? ORDER BY id",
            ("%" + pattern + "%",),
        ).fetchall()

    def guild_member_count(self, guild_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM guild_members WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        return row["c"] if row else 0

    def list_guild_members(self, guild_id: int):
        return self._conn.execute(
            "SELECT * FROM guild_members WHERE guild_id = ? ORDER BY job, name",
            (guild_id,),
        ).fetchall()

    def get_guild_dance_state(self, guild_id: int) -> dict:
        row = self._conn.execute(
            "SELECT dance_index, dance_tool_end FROM guilds WHERE id = ?",
            (guild_id,),
        ).fetchone()
        if not row:
            return {"dance_index": 0, "dance_tool_end": 0}
        return {"dance_index": int(row["dance_index"] or 0),
                "dance_tool_end": int(row["dance_tool_end"] or 0)}

    def set_guild_dance_index(self, guild_id: int, dance_index: int) -> None:
        self._conn.execute(
            "UPDATE guilds SET dance_index = ? WHERE id = ?",
            (int(dance_index), guild_id))
        self._conn.commit()

    def set_guild_dance_tool_end(self, guild_id: int, end: int) -> None:
        self._conn.execute(
            "UPDATE guilds SET dance_tool_end = ? WHERE id = ?",
            (int(end), guild_id))
        self._conn.commit()

    def get_guild_member(self, guild_id: int, char_id: int):
        return self._conn.execute(
            "SELECT * FROM guild_members WHERE guild_id = ? AND char_id = ?",
            (guild_id, char_id),
        ).fetchone()

    def add_guild_member(self, guild_id: int, char_id: int, name: str,
                         job: int = 3) -> None:
        """Add a member. Guild_JOB: 0 Chief, 1 VicePresident, 2 Elder,
        3 Member, 4 Candidate (pending approval)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO guild_members (guild_id, char_id, name, job,"
            " joined_at) VALUES (?, ?, ?, ?, ?)",
            (guild_id, char_id, name, job, int(time.time())),
        )
        self._conn.commit()

    def remove_guild_member(self, guild_id: int, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM guild_members WHERE guild_id = ? AND char_id = ?",
            (guild_id, char_id),
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # teams (M14): team_members capacity 4 (1 leader + 3 members)
    # ------------------------------------------------------------------
    def create_team(self, leader: int, goal_id: str, min_level: int,
                    max_level: int, is_verify: int, recruit: int):
        now = int(time.time())
        try:
            cur = self._conn.execute(
                "INSERT INTO teams (leader, goal_id, min_level, max_level,"
                " is_verify, recruit, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (leader, goal_id or "", min_level, max_level, is_verify,
                 recruit or 0, now))
            self._conn.execute(
                "INSERT INTO team_members (team_id, char_id, member_type,"
                " joined_at) VALUES (?, ?, 0, ?)",
                (cur.lastrowid, leader, now))
            self._conn.commit()
        except sqlite3.IntegrityError:
            return None
        return self.get_team(cur.lastrowid)

    def get_team(self, team_id: int):
        return self._conn.execute(
            "SELECT * FROM teams WHERE id = ?", (team_id,)
        ).fetchone()

    def get_team_by_member(self, char_id: int):
        return self._conn.execute(
            "SELECT t.* FROM teams t JOIN team_members m ON m.team_id = t.id"
            " WHERE m.char_id = ?", (char_id,),
        ).fetchone()

    def delete_team(self, team_id: int) -> None:
        self._conn.execute("DELETE FROM team_applies WHERE team_id = ?",
                           (team_id,))
        self._conn.execute("DELETE FROM team_members WHERE team_id = ?",
                           (team_id,))
        self._conn.execute("DELETE FROM teams WHERE id = ?", (team_id,))
        self._conn.commit()

    def set_team_goal(self, team_id: int, goal_id: str, min_level: int,
                      max_level: int, is_verify: int, recruit: int) -> None:
        self._conn.execute(
            "UPDATE teams SET goal_id = ?, min_level = ?, max_level = ?,"
            " is_verify = ?, recruit = ? WHERE id = ?",
            (goal_id or "", min_level, max_level, is_verify, recruit or 0,
             team_id))
        self._conn.commit()

    def list_team_members(self, team_id: int):
        return self._conn.execute(
            "SELECT m.*, c.name, c.level, c.profession, c.map_id,"
            " c.gold, c.hp, c.max_hp"
            " FROM team_members m JOIN characters c ON c.id = m.char_id"
            " WHERE m.team_id = ? ORDER BY m.member_type, m.char_id",
            (team_id,),
        ).fetchall()

    def team_member_count(self, team_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM team_members WHERE team_id = ?",
            (team_id,),
        ).fetchone()
        return row["c"] if row else 0

    def get_team_member(self, team_id: int, char_id: int):
        return self._conn.execute(
            "SELECT * FROM team_members WHERE team_id = ? AND char_id = ?",
            (team_id, char_id),
        ).fetchone()

    def add_team_member(self, team_id: int, char_id: int,
                        member_type: int = 1) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO team_members (team_id, char_id,"
            " member_type, joined_at) VALUES (?, ?, ?, ?)",
            (team_id, char_id, member_type, int(time.time())))
        self._conn.commit()

    def remove_team_member(self, team_id: int, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM team_members WHERE team_id = ? AND char_id = ?",
            (team_id, char_id))
        self._conn.commit()

    def search_teams(self, goal_id: str, exclude: int):
        """Open teams (recruit=1) whose goal matches and that are not full."""
        return self._conn.execute(
            "SELECT t.* FROM teams t"
            " WHERE t.goal_id = ? AND t.recruit = 1 AND t.id != ?"
            " AND (SELECT COUNT(*) FROM team_members m"
            "      WHERE m.team_id = t.id) < 4"
            " ORDER BY t.id", (goal_id or "", exclude),
        ).fetchall()

    def add_team_apply(self, team_id: int, char_id: int) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO team_applies (team_id, char_id, apply_time)"
            " VALUES (?, ?, ?)", (team_id, char_id, int(time.time())))
        self._conn.commit()

    def remove_team_apply(self, team_id: int, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM team_applies WHERE team_id = ? AND char_id = ?",
            (team_id, char_id))
        self._conn.commit()

    def list_team_applies(self, team_id: int):
        return self._conn.execute(
            "SELECT a.*, c.name, c.level, c.profession, c.map_id,"
            " c.gold, c.hp, c.max_hp"
            " FROM team_applies a JOIN characters c ON c.id = a.char_id"
            " WHERE a.team_id = ? ORDER BY a.apply_time", (team_id,),
        ).fetchall()

    def has_team_apply(self, team_id: int, char_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 AS x FROM team_applies WHERE team_id = ? AND char_id = ?",
            (team_id, char_id)).fetchone()
        return row is not None

    def team_apply_count(self, team_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM team_applies WHERE team_id = ?",
            (team_id,)).fetchone()
        return row["c"] if row else 0

    # copy-entry confirm sessions (M14): ask -> ack -> enter
    def create_team_copy_session(self, team_id: int, goal_id: str,
                                 goal_type: int) -> int:
        now = int(time.time())
        cur = self._conn.execute(
            "INSERT INTO team_copy_sessions (team_id, goal_id, goal_type,"
            " created_at) VALUES (?, ?, ?, ?)",
            (team_id, goal_id, goal_type, now))
        self._conn.commit()
        return cur.lastrowid

    def get_team_copy_session(self, session: int):
        return self._conn.execute(
            "SELECT * FROM team_copy_sessions WHERE session = ?",
            (session,)).fetchone()

    def record_team_copy_ack(self, session: int, char_id: int,
                             state: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO team_copy_acks (session, char_id, state)"
            " VALUES (?, ?, ?)", (session, char_id, state))
        self._conn.commit()

    def list_team_copy_acks(self, session: int):
        return self._conn.execute(
            "SELECT * FROM team_copy_acks WHERE session = ?", (session,)
        ).fetchall()

    def delete_team_copy_session(self, session: int) -> None:
        self._conn.execute("DELETE FROM team_copy_acks WHERE session = ?",
                           (session,))
        self._conn.execute("DELETE FROM team_copy_sessions WHERE session = ?",
                           (session,))
        self._conn.commit()

    def set_guild_job(self, guild_id: int, char_id: int, job: int) -> None:
        self._conn.execute(
            "UPDATE guild_members SET job = ? WHERE guild_id = ? AND char_id = ?",
            (job, guild_id, char_id),
        )
        self._conn.commit()

    def set_guild_approval(self, guild_id: int, need_appro: bool) -> None:
        self._conn.execute(
            "UPDATE guilds SET is_need_appro = ? WHERE id = ?",
            (1 if need_appro else 0, guild_id))
        self._conn.commit()

    def add_guild_member_contribute(self, guild_id: int, char_id: int,
                                    amount: int) -> int:
        """Credit (or deduct) a member's spendable guild contribution."""
        row = self._conn.execute(
            "SELECT contribute FROM guild_members WHERE guild_id = ?"
            " AND char_id = ?", (guild_id, char_id)).fetchone()
        if row is None:
            return 0
        new = max(0, row["contribute"] + amount)
        self._conn.execute(
            "UPDATE guild_members SET contribute = ? WHERE guild_id = ?"
            " AND char_id = ?", (new, guild_id, char_id))
        self._conn.commit()
        return new

    def add_guild_member_all_contribute(self, guild_id: int, char_id: int,
                                        amount: int) -> int:
        row = self._conn.execute(
            "SELECT all_contribute FROM guild_members WHERE guild_id = ?"
            " AND char_id = ?", (guild_id, char_id)).fetchone()
        if row is None:
            return 0
        new = max(0, row["all_contribute"] + amount)
        self._conn.execute(
            "UPDATE guild_members SET all_contribute = ? WHERE guild_id = ?"
            " AND char_id = ?", (new, guild_id, char_id))
        self._conn.commit()
        return new

    def add_guild_gold(self, guild_id: int, amount: int) -> int:
        row = self._conn.execute(
            "SELECT gold FROM guilds WHERE id = ?", (guild_id,)
        ).fetchone()
        gold = max(0, (row["gold"] if row else 0) + amount)
        self._conn.execute(
            "UPDATE guilds SET gold = ? WHERE id = ?", (gold, guild_id))
        self._conn.commit()
        return gold

    def set_guild_notice(self, guild_id: int, notice: str) -> None:
        self._conn.execute(
            "UPDATE guilds SET notice = ? WHERE id = ?", (notice, guild_id))
        self._conn.commit()

    def add_guild_exp(self, guild_id: int, amount: int) -> int:
        """Add guild exp; returns the new total (level-ups are resolved by the
        caller from GuildLevelData thresholds)."""
        row = self._conn.execute(
            "SELECT exp FROM guilds WHERE id = ?", (guild_id,)).fetchone()
        exp = max(0, (row["exp"] if row else 0) + amount)
        self._conn.execute(
            "UPDATE guilds SET exp = ? WHERE id = ?", (exp, guild_id))
        self._conn.commit()
        return exp

    def add_guild_all_contribute(self, guild_id: int, amount: int) -> int:
        row = self._conn.execute(
            "SELECT all_contribute FROM guilds WHERE id = ?",
            (guild_id,)).fetchone()
        total = max(0, (row["all_contribute"] if row else 0) + amount)
        self._conn.execute(
            "UPDATE guilds SET all_contribute = ? WHERE id = ?",
            (total, guild_id))
        self._conn.commit()
        return total

    def set_guild_level(self, guild_id: int, level: int) -> None:
        self._conn.execute(
            "UPDATE guilds SET level = ? WHERE id = ?", (level, guild_id))
        self._conn.commit()

    def get_guild_skill(self, guild_id: int, skill_type: int) -> int:
        """Current level of a guild skill (0 = unlearned)."""
        row = self._conn.execute(
            "SELECT level FROM guild_skill WHERE guild_id = ?"
            " AND skill_type = ?", (guild_id, skill_type)).fetchone()
        return row["level"] if row else 0

    def set_guild_skill(self, guild_id: int, skill_type: int, level: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO guild_skill (guild_id, skill_type, level)"
            " VALUES (?, ?, ?)", (guild_id, skill_type, level))
        self._conn.commit()

    def get_guild_star_states(self, guild_id: int):
        """{star_id: state} for every star this guild has touched."""
        rows = self._conn.execute(
            "SELECT star_id, state FROM guild_star WHERE guild_id = ?",
            (guild_id,)).fetchall()
        return {r["star_id"]: r["state"] for r in rows}

    def set_guild_star_state(self, guild_id: int, star_id: str,
                             state: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO guild_star (guild_id, star_id, state)"
            " VALUES (?, ?, ?)", (guild_id, star_id, state))
        self._conn.commit()

    def guild_donate_counts(self, guild_id: int):
        """Today's used donate counts per option id for the guild."""
        day = int(time.strftime("%Y%m%d"))
        rows = self._conn.execute(
            "SELECT donate_id, count FROM guild_donate"
            " WHERE guild_id = ? AND day = ?", (guild_id, day)).fetchall()
        return {r["donate_id"]: r["count"] for r in rows}

    def use_guild_donate(self, guild_id: int, donate_id: str) -> int:
        """Increment today's used count for a donate option; returns the new
        used count."""
        day = int(time.strftime("%Y%m%d"))
        cur = self._conn.execute(
            "SELECT count FROM guild_donate WHERE guild_id = ? AND day = ?"
            " AND donate_id = ?", (guild_id, day, donate_id)).fetchone()
        used = (cur["count"] if cur else 0) + 1
        self._conn.execute(
            "INSERT OR REPLACE INTO guild_donate (guild_id, day, donate_id,"
            " count) VALUES (?, ?, ?, ?)",
            (guild_id, day, donate_id, used))
        self._conn.commit()
        return used

    # -- guild city capture + city domination (global map state) -------------
    def guild_capture(self, map_id: str):
        """GuildCaptureData node state, or None when never captured."""
        return self._conn.execute(
            "SELECT * FROM guild_capture WHERE map_id = ?", (map_id,)
        ).fetchone()

    def list_guild_capture(self):
        return self._conn.execute(
            "SELECT * FROM guild_capture ORDER BY map_id").fetchall()

    def set_guild_capture(self, map_id: str, guild_id: int,
                          guild_name: str = "", guild_icon: int = 0,
                          require_state: int = 0) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO guild_capture"
            " (map_id, guild_id, guild_name, guild_icon, require_state)"
            " VALUES (?, ?, ?, ?, ?)",
            (map_id, guild_id, guild_name, guild_icon, require_state))
        self._conn.commit()

    def dominium(self, dom_id: int):
        return self._conn.execute(
            "SELECT * FROM dominium WHERE id = ?", (dom_id,)).fetchone()

    def list_dominium(self):
        return self._conn.execute(
            "SELECT * FROM dominium ORDER BY id").fetchall()

    def set_dominium(self, dom_id: int, state: int = 0, guild_id: int = 0,
                     guild_name: str = "", server_id: int = 0,
                     donmin_time: int = 0, end_time: int = 0,
                     res_count1: int = 0, res_count2: int = 0) -> None:
        now = int(time.time())
        self._conn.execute(
            "INSERT OR REPLACE INTO dominium"
            " (id, state, guild_id, guild_name, server_id, donmin_time,"
            "  end_time, res_time1, res_count1, res_time2, res_count2,"
            "  res_end_time1, res_end_time2)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dom_id, state, guild_id, guild_name, server_id, donmin_time,
             end_time, now, res_count1, now, res_count2,
             now if state else 0, now if state else 0))
        self._conn.commit()

    def add_guild_log(self, guild_id: int, entry: str) -> None:
        self._conn.execute(
            "INSERT INTO guild_log (guild_id, entry, created_at) VALUES (?, ?, ?)",
            (guild_id, entry, int(time.time())),
        )
        self._conn.commit()

    def list_guild_log(self, guild_id: int, limit: int = 20):
        return self._conn.execute(
            "SELECT entry, created_at FROM guild_log WHERE guild_id = ?"
            " ORDER BY id DESC LIMIT ?", (guild_id, limit),
        ).fetchall()

    def add_guild_request(self, guild_id: int, char_id: int, name: str) -> bool:
        try:
            self._conn.execute(
                "INSERT INTO guild_requests (guild_id, char_id, name, created_at)"
                " VALUES (?, ?, ?, ?)",
                (guild_id, char_id, name, int(time.time())),
            )
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def list_guild_requests(self, guild_id: int):
        return self._conn.execute(
            "SELECT * FROM guild_requests WHERE guild_id = ? ORDER BY id",
            (guild_id,),
        ).fetchall()

    def remove_guild_request(self, guild_id: int, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM guild_requests WHERE guild_id = ? AND char_id = ?",
            (guild_id, char_id),
        )
        self._conn.commit()

    # -- friends ------------------------------------------------------------
    def list_friends(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM friends WHERE char_id = ? ORDER BY friend_id",
            (char_id,),
        ).fetchall()

    def add_friend(self, char_id: int, friend_id: int,
                   status: int = 1) -> None:
        # Upsert so the status is never downgraded: a confirmed direction
        # (status 1) stays confirmed, while a pending one is raised to
        # confirmed when either party adds/approves the other.
        self._conn.execute(
            "INSERT INTO friends (char_id, friend_id, status)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT(char_id, friend_id)"
            " DO UPDATE SET status = MAX(status, excluded.status)",
            (char_id, friend_id, status),
        )
        self._conn.commit()

    def remove_friend(self, char_id: int, friend_id: int) -> None:
        self._conn.execute(
            "DELETE FROM friends WHERE char_id = ? AND friend_id = ?",
            (char_id, friend_id),
        )
        self._conn.commit()

    def list_enemies(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM enemies WHERE char_id = ? ORDER BY friend_score DESC",
            (char_id,),
        ).fetchall()

    def add_enemy(self, char_id: int, enemy_id: int,
                  friend_score: int = 0, time_info: int = 0) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO enemies (char_id, enemy_id, friend_score,"
            " time_info) VALUES (?, ?, ?, ?)",
            (char_id, enemy_id, friend_score, time_info),
        )
        self._conn.commit()

    def remove_enemy(self, char_id: int, enemy_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM enemies WHERE char_id = ? AND enemy_id = ?",
            (char_id, enemy_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    # -- mail ---------------------------------------------------------------
    def list_mails(self, char_id: int):
        return self._conn.execute(
            "SELECT * FROM mails WHERE char_id = ? ORDER BY id DESC", (char_id,)
        ).fetchall()

    def get_mail(self, char_id: int, mail_id: int):
        return self._conn.execute(
            "SELECT * FROM mails WHERE char_id = ? AND id = ?",
            (char_id, mail_id),
        ).fetchone()

    def send_mail(self, char_id: int, sender: str, title: str, body: str,
                  gold: int = 0, diamond: int = 0) -> int:
        cur = self._conn.execute(
            "INSERT INTO mails (char_id, sender, title, body, gold, diamond,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (char_id, sender, title, body, gold, diamond, int(time.time())),
        )
        self._conn.commit()
        return cur.lastrowid

    def set_mail_collected(self, mail_id: int) -> None:
        self._conn.execute(
            "UPDATE mails SET collected = 1 WHERE id = ?", (mail_id,))
        self._conn.commit()

    def mark_mail_read(self, char_id: int, mail_id: int) -> None:
        self._conn.execute(
            "UPDATE mails SET read = 1 WHERE id = ? AND char_id = ?",
            (mail_id, char_id))
        self._conn.commit()

    def delete_mail(self, char_id: int, mail_id: int) -> None:
        self._conn.execute(
            "DELETE FROM mails WHERE char_id = ? AND id = ?", (char_id, mail_id))
        self._conn.commit()

    def delete_all_mails(self, char_id: int) -> None:
        self._conn.execute(
            "DELETE FROM mails WHERE char_id = ?", (char_id,))
        self._conn.commit()

    def record_feedback(self, sender: str, email: str, subject: str,
                        context: str) -> None:
        self._conn.execute(
            "INSERT INTO feedback (sender, email, subject, context,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (sender, email, subject, context, int(time.time())),
        )
        self._conn.commit()

    # -- generic progress key/values (sign-in, daily, skills…) --------------
    def get_progress(self, char_id: int, key: str) -> int:
        row = self._conn.execute(
            "SELECT value FROM progress WHERE char_id = ? AND key = ?",
            (char_id, key),
        ).fetchone()
        return row["value"] if row else 0

    def set_progress(self, char_id: int, key: str, value: int) -> None:
        self._conn.execute(
            "INSERT INTO progress (char_id, key, value) VALUES (?, ?, ?)"
            " ON CONFLICT(char_id, key) DO UPDATE SET value = ?",
            (char_id, key, value, value),
        )
        self._conn.commit()

    # -- sex-mini game scores (M19 time-activity type 8) ----------------------
    def set_sex_mini_score(self, char_id: int, activity_id: str,
                           score: int) -> None:
        """Keep the best score reached today for the sexy mini-game.

        The score feeds the SEX leaderboard (request_top_rank_list sortType
        8 → RANK_TYPE.SEX in PlayerRankInfoRootLogic.OnClickSexBtn).
        """
        day = time.strftime("%Y-%m-%d")
        self._conn.execute(
            "INSERT INTO sex_mini_scores (char_id, activity_id, day, score)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(char_id, activity_id, day)"
            " DO UPDATE SET score = MAX(sex_mini_scores.score, ?)",
            (char_id, activity_id, day, score, score),
        )
        self._conn.commit()

    def list_top_sex_mini(self, limit: int = 50):
        """Best single-run sex-mini score per character (fresh day <= now)."""
        today = time.strftime("%Y-%m-%d")
        rows = self._conn.execute(
            "SELECT char_id, MAX(score) AS score FROM sex_mini_scores"
            " WHERE day = ? GROUP BY char_id ORDER BY score DESC, char_id"
            " LIMIT ?", (today, limit),
        ).fetchall()
        return [(r["char_id"], r["score"]) for r in rows]

    # -- skills ---------------------------------------------------------------
    def list_skills(self, char_id: int):
        return self._conn.execute(
            "SELECT skill_id, level, pos FROM skills WHERE char_id = ?"
            " ORDER BY skill_id", (char_id,),
        ).fetchall()

    def get_skill(self, char_id: int, skill_id: int):
        return self._conn.execute(
            "SELECT level, pos FROM skills WHERE char_id = ? AND skill_id = ?",
            (char_id, skill_id),
        ).fetchone()

    def learn_skill(self, char_id: int, skill_id: int) -> int:
        row = self.get_skill(char_id, skill_id)
        level = (row["level"] if row else 0) + 1
        # pos is the -1 "never dragged" sentinel on fresh inserts even when the
        # column predates the sentinel (older columns default it to 10).
        self._conn.execute(
            "INSERT INTO skills (char_id, skill_id, level, pos)"
            " VALUES (?, ?, ?, -1)"
            " ON CONFLICT(char_id, skill_id) DO UPDATE SET level = ?",
            (char_id, skill_id, level, level),
        )
        self._conn.commit()
        return level

    def set_skill_level(self, char_id: int, skill_id: int, level: int) -> None:
        """Set an already-learned skill's level directly (bulk skill level-up).

        Preserves the dragged bar slot: the upsert re-inserts the never-dragged
        -1 sentinel, so a real slot set via change_skill_position is restored.
        """
        row = self.get_skill(char_id, skill_id)
        pos = row["pos"] if row else -1
        self._conn.execute(
            "INSERT INTO skills (char_id, skill_id, level, pos)"
            " VALUES (?, ?, ?, -1)"
            " ON CONFLICT(char_id, skill_id) DO UPDATE SET level = ?",
            (char_id, skill_id, level, level),
        )
        if pos != -1:        # upsert above resets pos; restore a dragged slot
            self._conn.execute(
                "UPDATE skills SET pos = ? WHERE char_id = ? AND skill_id = ?",
                (pos, char_id, skill_id))
        self._conn.commit()

    def set_skill_pos(self, char_id: int, skill_id: int, pos: int) -> None:
        """Persist the skill's bar slot (indexPos) chosen by the client."""
        self._conn.execute(
            "UPDATE skills SET pos = ? WHERE char_id = ? AND skill_id = ?",
            (int(pos), char_id, int(skill_id)),
        )
        self._conn.commit()

    # -- pvp ladder -------------------------------------------------------------
    def append_pvp_history(self, char_id: int, line: str) -> None:
        """Record a ladder battle as a ready log line (no `^<sec>` suffix —
        that is appended on read so the timestamp is the row's created_at)."""
        self._conn.execute(
            "INSERT INTO pvp_history (char_id, blob, created_at)"
            " VALUES (?, ?, ?)", (char_id, line, int(time.time())))
        self._conn.commit()

    def list_pvp_history(self, char_id: int, limit: int = 20):
        return self._conn.execute(
            "SELECT blob, created_at FROM pvp_history WHERE char_id = ?"
            " ORDER BY id DESC LIMIT ?", (char_id, limit)
        ).fetchall()

    def pvp_rank(self, char_id: int) -> int:
        """Ladder rank: 1 + number of characters above this score (1..1000)."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM progress"
            " WHERE key = 'pvp_score' AND value >"
            " (SELECT value FROM progress WHERE char_id = ? AND key='pvp_score')",
            (char_id,),
        ).fetchone()
        return 1 + (row["n"] if row else 0)

    def top_pvp_scores(self, limit: int = 10):
        """Top ladder scores joined with character names/profession."""
        progress = self._conn.execute(
            "SELECT char_id, value FROM progress WHERE key = 'pvp_score'"
            " ORDER BY value DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in progress:
            row = self._conn.execute(
                "SELECT name, profession FROM characters WHERE id = ?",
                (r["char_id"],)
            ).fetchone()
            if row is not None:
                out.append({"char_id": r["char_id"], "name": row["name"],
                            "profession": row["profession"],
                            "score": r["value"]})
        return out

    # -- guild battle (weekly guild-vs-guild war) ----------------------------
    def set_guild_battle_members(self, guild_id: int, week: int,
                                 names: list) -> None:
        self._conn.execute(
            "DELETE FROM guild_battle_members WHERE guild_id = ? AND week = ?",
            (guild_id, week))
        for i, name in enumerate(names):
            self._conn.execute(
                "INSERT OR IGNORE INTO guild_battle_members"
                " (guild_id, week, name, job) VALUES (?, ?, ?, ?)",
                (guild_id, week, name, 0 if i == 0 else 2))
        self._conn.commit()

    def list_guild_battle_members(self, guild_id: int, week: int):
        return self._conn.execute(
            "SELECT name, job FROM guild_battle_members"
            " WHERE guild_id = ? AND week = ? ORDER BY job, rowid",
            (guild_id, week)).fetchall()

    def add_guild_battle_score(self, guild_id: int, week: int,
                               amount: int) -> int:
        self._conn.execute(
            "INSERT INTO guild_battle (guild_id, week, score) VALUES (?, ?, ?)"
            " ON CONFLICT(guild_id, week)"
            " DO UPDATE SET score = score + ?",
            (guild_id, week, amount, amount))
        self._conn.commit()
        return self.get_guild_battle_score(guild_id, week)

    def get_guild_battle_score(self, guild_id: int, week: int) -> int:
        row = self._conn.execute(
            "SELECT score FROM guild_battle WHERE guild_id = ? AND week = ?",
            (guild_id, week)).fetchone()
        return row["score"] if row else 0

    def top_guild_battle_scores(self, week: int, limit: int = 10):
        rows = self._conn.execute(
            "SELECT guild_id, score FROM guild_battle WHERE week = ?"
            " ORDER BY score DESC LIMIT ?", (week, limit)).fetchall()
        out = []
        for r in rows:
            g = self._conn.execute(
                "SELECT name FROM guilds WHERE id = ?", (r["guild_id"],)
            ).fetchone()
            if g is not None:
                out.append({"guild_id": r["guild_id"], "name": g["name"],
                            "score": r["score"]})
        return out

    def set_guild_battle_guess(self, char_id: int, week: int,
                               guild: str, amount: int) -> None:
        self._conn.execute(
            "INSERT INTO guild_battle_guess (char_id, week, guild, amount)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(char_id, week)"
            " DO UPDATE SET guild = ?, amount = ?, settled = 0",
            (char_id, week, guild, amount, guild, amount))
        self._conn.commit()

    def get_guild_battle_guess(self, char_id: int, week: int):
        return self._conn.execute(
            "SELECT guild, amount, settled FROM guild_battle_guess"
            " WHERE char_id = ? AND week = ?", (char_id, week)).fetchone()

    def list_unsettled_guild_battle_guesses(self, week: int):
        """All bets for a week that a round resolution has not paid out."""
        return self._conn.execute(
            "SELECT char_id, guild, amount FROM guild_battle_guess"
            " WHERE week = ? AND settled = 0",
            (week,)).fetchall()

    def settle_guild_battle_guess(self, char_id: int, week: int) -> None:
        self._conn.execute(
            "UPDATE guild_battle_guess SET settled = 1"
            " WHERE char_id = ? AND week = ?", (char_id, week))
        self._conn.commit()

    def get_flag(self, char_id: int, key: str) -> int:
        return self.get_progress(char_id, key)

    def set_flag(self, char_id: int, key: str, value: int) -> None:
        self.set_progress(char_id, key, value)

    def get_sys_flag(self, key: str) -> int:
        row = self._conn.execute(
            "SELECT value FROM sys_flags WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else 0

    def set_sys_flag(self, key: str, value: int = 1) -> None:
        self._conn.execute(
            "INSERT INTO sys_flags (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = ?",
            (key, value, value))
        self._conn.commit()

    def top_survive_scores(self, limit: int = 10):
        """Best survive waves joined with character names."""
        progress = self._conn.execute(
            "SELECT char_id, value FROM progress WHERE key = 'survive_best'"
            " ORDER BY value DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in progress:
            row = self._conn.execute(
                "SELECT name FROM characters WHERE id = ?", (r["char_id"],)
            ).fetchone()
            if row is not None:
                out.append({"char_id": r["char_id"], "name": row["name"],
                            "best": r["value"]})
        return out

    def survive_best_rank(self, char_id: int) -> tuple:
        """(rank, best_wave) of a character in the survive leaderboard,
        or (0, 0) when the character has no recorded score."""
        rows = self._conn.execute(
            "SELECT char_id, value FROM progress"
            " WHERE key = 'survive_best' ORDER BY value DESC"
        ).fetchall()
        for i, r in enumerate(rows):
            if r["char_id"] == char_id:
                return i + 1, r["value"]
        return 0, 0

    # -- cars / mounts ----------------------------------------------------------
    def list_cars(self, char_id: int):
        row = self._conn.execute(
            "SELECT car_id, using_car FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        return [row] if row and row["car_id"] is not None else []

    def buy_car(self, char_id: int, car_id: int) -> None:
        self._conn.execute(
            "UPDATE characters SET car_id = ? WHERE id = ?", (car_id, char_id))
        self._conn.commit()

    def set_using_car(self, char_id: int, car_id) -> None:
        self._conn.execute(
            "UPDATE characters SET car_id = ?, using_car = ? WHERE id = ?",
            (car_id, car_id if car_id is not None else 0, char_id))
        self._conn.commit()

    def clear_using_car(self, char_id: int) -> None:
        """Get off the mount without losing ownership (unuse_mount 239)."""
        self._conn.execute(
            "UPDATE characters SET using_car = 0 WHERE id = ?", (char_id,))
        self._conn.commit()

    # -- mount colors ---------------------------------------------------
    def get_car_colors(self, char_id: int) -> dict:
        """Per-mount color state:
        {mount_id(str): {"owned": [color_id, ...], "select": color_id}}."""
        row = self._conn.execute(
            "SELECT car_colors FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        if not row or not row["car_colors"]:
            return {}
        try:
            data = json.loads(row["car_colors"])
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def set_car_colors(self, char_id: int, state: dict) -> None:
        self._conn.execute(
            "UPDATE characters SET car_colors = ? WHERE id = ?",
            (json.dumps(state), char_id))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
        self._closed = True
