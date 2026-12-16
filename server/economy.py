"""Content tables + world simulation config: NPCs, combat, skills, cars.

Item/weapon/car/skill content is merged from `game_data.py`, which holds the
real values recovered from the APK's Data.bundle. Every ITEMS key is a real
ItemData row. See research/server/README.md.
"""

from . import game_data as GD
from .game_data import ARMOR as REAL_ARMOR
from .game_data import CARS as REAL_CARS
from .game_data import ITEMS as REAL_ITEMS
# re-exported: handlers.py references the profession table via economy.
from .game_data import PROFESSIONS
from .game_data import SKILLS as REAL_SKILLS
from .game_data import WEAPONS as REAL_WEAPONS

# The main open-world map the client loads after character pick.
#
# CRITICAL: map ids must match the client's MapInfoData table (recovered from
# the APK's Data.bundle). In that table map 1's scene name is literally
# "LoadingScene" — entering map 1 makes LoadingWindow.LoadScene load the
# loading screen as the game map, so the loading window never finishes.
# The main city (scene DSJ_GTA) is map id 11.
MAIN_CITY_MAP = "11"

# Canonical main-city birth position, in 100th-units, from the dev server's
# my_player_movement.bin template (x=7007, y=100, z=5033, o=0). The client
# places the main player EXACTLY on the movement pos from main_player_create
# (ObjInitPlayerData.mPos = movement.pos / 100), so an all-zero DB position
# (fresh character or a map-"1" teleport reset) resolves through the navmesh
# to an arbitrary spot every login. Valid city positions are honored instead.
MAIN_CITY_SPAWN = {"x": 7007, "y": 100, "z": 5033, "o": 0}

# --- items -----------------------------------------------------------------
# item_id -> {"name", "type", "slot", "price"(gold), "power"}
# type: "consumable" | "equipment" | "badge" | "fashion" | "package"
# slot: 0 weapon, 1 armor, 2 badge, 3 fashion (equipment/badge/fashion only)
# EVERY key is a real ItemData row (the client crashes on any other id via
# DataManager.GetItemDataByID); weapons/fashion/armor are merged below.
ITEMS = {}
ITEMS.update(REAL_ITEMS)

# Real ItemData ids the client can render in a bag container. The Bag's
# sub-tab filters (BackPackRootLogic.OnClickShowEquipItem -> ItemContainerTool
# GetTargetTypeItem) dereference DataManager.GetItemDataByID(id).Type for
# EVERY bag slot, so an item whose id has no ItemData row is a NullReference
# on tab click -> the client freezes. Encode paths are guarded against
# mirroring any non-ItemData id (e.g. stale server-side rows) to the client.
VALID_ITEM_IDS = frozenset(GD.item_table())
# weapons are equipment with slot 0 and `atk` as power; the item subtype is
# the equip slot (0 weapon, 1 head, 2 body, 3 leg, 4 belt, 5 necklace) and
# the weapon class must equal the character's profession.
for _wid, _w in REAL_WEAPONS.items():
    ITEMS[_wid] = {
        "name": _w["name"], "type": "equipment", "slot": 0, "subtype": 0,
        "price": 0, "power": _w["atk"], "weapon_class": _w["class"],
        "job": _w["class"], "tier": _w["tier"], "skills": _w["skills"],
    }
# full armour set (helmet/chest/leggings/belt/necklace) from the real
# EquipData rows — one per class slot so a character can wear a complete set.
for _aid, _a in REAL_ARMOR.items():
    ITEMS[_aid] = {
        "name": _a["name"], "type": "equipment", "slot": _a["slot"],
        "subtype": _a["slot"], "price": 0, "power": 0, "job": _a["job"],
        "tier": _a["tier"],
    }
# real badge / fashion rows (ItemData type 6 and 16) so the BadgePack /
# FashionPack containers have displayable items.
ITEMS[50001] = {"name": "Badge", "type": "badge", "slot": 2, "subtype": 0,
                "price": 0, "power": 50}
ITEMS[40101] = {"name": "Fashion Outfit", "type": "fashion", "slot": 3,
                "subtype": 0, "price": 0, "power": 0}

# --- Milestone 8 asset integration: real ItemData rows ------------------------
# Enrich (or add) every item with its real localized name and vendor price from
# the APK ItemData table (server/data/game_tables.json). ItemData columns:
# ID, Name(#{ref}), ItemType (2=equip, 6=badge, 16=fashion, 5/13/15/19=other),
# Price (vendor/sell value), Stack. The server routes bag items by `type`.
# Mapping mirrors GameDefine.ITEM_TYPE. Types missing from the map (ADD_COIN 7,
# ADD_GOLD 8 handled below, ADD_DIAMOND 9, ADD_HONOR 10, ADD_EXP 11, DKP 12,
# the RENAME 24/25 pseudo-kinds and EMPTY) are server-side currency/exp grants
# and are NEVER bag items, so they are deliberately left unmapped.
_ITEM_TYPE_OF = {
    "2": "equipment",  # EQUIP
    "3": "consumable",  # POTION
    "4": "enhance",     # ENHANCE_ITEM
    "5": "consumable",  # MISSION_ITEM
    "6": "badge",
    "8": "gold",        # ADD_GOLD (gold packs carry a Function amount)
    "13": "consumable",  # SHOW (display/currency items, stored in the bag)
    "14": "resource",   # RES
    "15": "package",    # BOX
    "16": "fashion",    # FASHION_EQUIP
    "17": "consumable",  # SWIPE
    "18": "remaining",  # REMAIN
    "19": "consumable",  # EXCHANGE
    "20": "package",    # LOCK1 (timed/level-locked box)
    "21": "package",    # LOCK2
    "22": "consumable",  # BUFF
    "23": "consumable",  # SCORE
    "26": "consumable",  # RENAME
    "27": "consumable",  # POTION_2
    "28": "dance_tool",  # DANCE_TOOL
}


def _ec_int(value, default=0) -> int:
    """Tolerant int parse for CSV table cells (blank -> default)."""
    value = str(value or "").strip()
    if value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _price_base(value):
    """ItemData Price is sometimes `tier1#tier2#...`; use the base tier."""
    try:
        return int(str(value).split("#")[0])
    except (TypeError, ValueError):
        return None


# Currency/exp pseudo-rows (1001-1004 and the 200x grant-kinds) live in
# ItemData but are NOT bag items — they are routed by
# GD.currency_item_currency / add_exp, never by add_item.
_CURRENCY_ITEM_IDS = frozenset((1001, 1002, 1003, 1004, 2001, 2002, 2003, 2004))


for _iid, _row in GD.item_table().items():
    if _iid in _CURRENCY_ITEM_IDS:
        continue
    _name = GD.localize(_row.get("Name", ""))
    _itype = _row.get("ItemType", "")    # raw client enum number (see below)
    _typ = _ITEM_TYPE_OF.get(_itype, "consumable")
    # Explicitly-mapped rows are baggable regardless of price (reward-packed
    # SHOW/equip/mission rows); unmapped-but-priced rows keep the legacy
    # "consumable" treatment (e.g. 5001..5006 coin/gold packs, ItemType 7).
    _known = _itype in _ITEM_TYPE_OF
    _price = _price_base(_row.get("Price"))
    # The usable/one-shot items carry their granted amount in ItemData
    # Function (5001..5006 = coin/gold packs, 9001..9006 = potions, ...).
    _effect = _ec_int(_row.get("Function"))
    _quality = _ec_int(_row.get("Quality"))
    if _iid in ITEMS:
        _it = ITEMS[_iid]
        if not _it.get("name") or "{#" in str(_it.get("name")):
            _it["name"] = _name or _it["name"]
        if _price:
            _it.setdefault("sell_price", _price)
        _it.setdefault("item_type", _itype)      # 3 potion, 7 add_coin, ...
        if _quality:
            _it.setdefault("quality", _quality)
        if _effect:
            _it.setdefault("use_effect", _effect)
    elif _known or _price:
        # Every real ItemData row is a legal bag item for the client
        # (DataManager.GetItemDataByID), so it gets a definition here even when
        # it has no vendor price (reward-only rows like daily-active 8901-8904
        # or the 60001-60006 outfit equipment).
        ITEMS[_iid] = {"name": _name or str(_iid), "type": _typ,
                       "item_type": _itype}
        if _price:
            ITEMS[_iid].update(price=_price, sell_price=_price)
        if _quality:
            ITEMS[_iid]["quality"] = _quality
        if _effect:
            ITEMS[_iid]["use_effect"] = _effect

# Real equipment rows (ItemType 2) that shipped outside the curated
    # REAL_WEAPONS/REAL_ARMOR sets (e.g. IAP packs grant 10407/20407 weapons)
    # were left without slot/subtype: h_equip_item (idef["slot"]) raised and
    # h_equip_inhert rejected them against same-slot pieces. The client groups
    # inherit candidates by ItemData.SubType (== the EquipData position), so
    # derive the slot from the real row and fall back to ItemData.SubType.
    if _typ == "equipment" and _iid in ITEMS:
        _equip_row = GD.equip_row(_iid) or {}
        _pos = _equip_row.get("position")
        if _pos is None:
            _pos = _ec_int(_row.get("SubType"), None)
        if _pos is None:
            _pos = 0
        _it = ITEMS[_iid]
        _it.setdefault("slot", int(_pos))
        _it.setdefault("subtype", int(_pos))
        if _equip_row.get("job") is not None and int(_equip_row["job"]) >= 0:
            _it.setdefault("job", int(_equip_row["job"]))
        if "power" not in _it and _ec_int(
                _equip_row.get("basestatus")) == 1001:
            _it.setdefault("power", _ec_int(_equip_row.get("bsv")))
        ITEMS[_iid] = _it

# --- cars --------------------------------------------------------------------
# legacy placeholder cars (shop goods 901-903 reference ids 1-3)
LEGACY_CARS = {
    1: {"name": "Sedan", "speed": 14},
    2: {"name": "Muscle Car", "speed": 18},
    3: {"name": "Sports Coupe", "speed": 24},
}
CARS = dict(LEGACY_CARS)
CARS.update(REAL_CARS)

# --- real shops (from the APK ShopData table) --------------------------------
# The client's GameDefine.SHOP_TYPE enum: TOOL_SHOP=0, EQUIP_SHOP=1,
# BIGSALE_SHOP=2, GUILD_SHOP=3, DOLLAR_SHOP=4, VIP_SHOP=5. Normal NPC shops
# (ShopTabRootLogic.EnableReset) send ask_shop_list {type=curType, itemId?}
# with NO subType, so each real ShopData `Shop` column group is served whole.
def _build_real_shop(shop_id: int) -> list:
    """ShopData rows whose `Shop` column equals shop_id, in ID order.
    PriceType maps 1:1 to the server currency constants
    (CURRENCY_BY_PRICE_TYPE: 0=cash, 1=ingot, 2=diamond, 3=guild_contribute).
    """
    rows = GD.game_tables().get("ShopData") or []
    goods = []
    for r in rows:
        if str(r.get("Shop")) != str(shop_id):
            continue
        goods_id = int(r.get("ID") or 0)
        item_id = int(r.get("ItemID") or 0)
        if not goods_id or not item_id:
            continue
        price_type = int(r.get("PriceType") or 0)
        discount = _ec_int(r.get("Discount"))
        goods.append({
            "goods_id": goods_id,
            "item_id": item_id,
            "count": 1,
            "currency": CURRENCY_BY_PRICE_TYPE.get(price_type, CURRENCY_CASH),
            "price": int(r.get("Price") or 0),
            "price_type": price_type,
            "limit": int(r.get("Limit") or 0),
            # ShopData.Quality is the shop's own EQUIP_QUALITY display tier
            # (ShopItemBtnLogic casts item.Quality straight to the sprite).
            "quality": _ec_int(r.get("Quality")),
            "discount": discount if 0 < discount < 100 else 0,
            "min_level": int(r.get("MinLevel") or 0),
            "max_level": int(r.get("MaxLevel") or 0),
        })
    goods.sort(key=lambda g: g["goods_id"])
    return goods


# Server currency ids (db columns): cash = ItemData 1001, ingot = 1002
# (the client's MONEY_TYPE.GOLD, property money2), diamond = 1003.
# They mirror the client's GameDefine.MONEY_TYPE enum (CASH=0, GOLD=1,
# DIAMOND=2) so PriceType columns map 1:1 to these constants.
CURRENCY_CASH = 1      # ItemData 1001 (db column: gold)
CURRENCY_GOLD = 1      # legacy alias for cash (item 1001)
CURRENCY_INGOT = 3     # ItemData 1002 (db column: gold2)
CURRENCY_DIAMOND = 2   # ItemData 1003
CURRENCY_CONTRIBUTE = 4  # ItemData 1004 (db column: contribute)

# Real, non-BOX ItemData row used as the shop_item.ItemID of an error
# ret_buy_shop_item(652): the client handler dereferences shop_item.ItemID
# via DataManager.GetItemDataByID unguarded, so an unknown-goods error frame
# must still reference a row that exists in the APK's Data.bundle (1001 cash)
# or the client null-refs.
SHOP_ERROR_FALLBACK_ITEM = "1001"

# --- title (声望/fame) ladder -----------------------------------------------
# JSShengWangLogic drives on the SERVER's title_level/title_exp
# (attribute_other tags 4/5); the client's local TitleData only renders the
# name/icon/stats per row. The row's EXP column is the honor needed to
# advance FROM that title level up; the LAST row (city legend) has an empty
# EXP and is the cap (CheckTitleTips only boosts below it). Status/Value
# pairs are per-title attribute bonuses (2001=ATK 2002=HP 2003=DEF ...).
def _title_rows() -> list:
    rows = (GD.game_tables().get("TitleData") or [])
    out = []
    for r in rows:
        try:
            i = int(r.get("ID"))
        except (TypeError, ValueError):
            continue
        out.append((i, (r.get("EXP") or "").strip(),
                    str(r.get("Name") or "").strip("#{}"),
                    [(int(r.get("Status%d" % n) or 0), int(r.get("Value%d" % n) or 0))
                     for n in range(1, 11)]))
    return [t[1:] for t in sorted(out, key=lambda x: x[0])]


_TITLE_TABLE = None


def _title_table():
    global _TITLE_TABLE
    if _TITLE_TABLE is None:
        _TITLE_TABLE = _title_rows()
    return _TITLE_TABLE


# threshold to advance level i -> i+1 (row i's EXP column, empty on the cap)
TITLE_LADDER = tuple(int(t[0]) for t in _title_table() if t[0])
TITLE_MAX_LEVEL = len(_title_table()) - 1          # 10 (rows 0..10)
# open-world NPC kills feed the 声望 pool at a small fixed rate so the button
# is reachable without hunting a hidden grant path (no client request ever
# adds honor — it is purely server-pushed).
TITLE_HONOR_PER_KILL = 20


def title_exp_for_level(level: int):
    """Honor needed to advance `level` -> `level + 1`, or None at the cap."""
    if 0 <= level < TITLE_MAX_LEVEL:
        return TITLE_LADDER[level]
    return None


def title_attribute_bonus(level: int):
    """The (attribute_id, value) bonus a title level confers (TitleData rows).

    Client-side GameDefine.GetAttributeName_S maps the attribute id through
    +1000/-1000 into the 200x combat attributes (2001=ATK, 2002=HP,
    2003=DEF, 2004=HIT, 2005=DODGE, 2006=CRI...). The server only mirrors
    level/exp; the CLIENT renders these stats itself from its own TitleData.
    """
    table = _title_table()
    if 0 <= level < len(table):
        return [(s, v) for s, v in table[level][2] if s]
    return []

# client MONEY_TYPE.PriceType column ids -> server currency constant
CURRENCY_BY_PRICE_TYPE = {
    0: CURRENCY_CASH,       # MONEY_TYPE.CASH
    1: CURRENCY_INGOT,      # MONEY_TYPE.GOLD (gold bars)
    2: CURRENCY_DIAMOND,    # MONEY_TYPE.DIAMOND
    3: CURRENCY_CONTRIBUTE, # MONEY_TYPE.GUILD_CONTRIBUTE
}
PRICE_TYPE_BY_CURRENCY = {v: k for k, v in CURRENCY_BY_PRICE_TYPE.items()}

# --- legacy test goods (rebranded BIGSALE, client type 2) ---------------------
# The v200-era placeholder shop entries (items 1..40, 101..304 goods) are NOT
# in the real ItemData/ShopData tables; the sim scenarios and mission table
# still buy them, so they live on as the BIGSALE_SHOP tab (type 2), reachable
# through buy_shop_item's global goods fallback.
# The items are REAL ItemData rows now (9001/9002/9003 potions, 5001 gold
# card, 20003 body armor, 20001/20101/20201 weapons for profession 1 (the
# sim scenarios), 50001/50002 badges, 40101/40201 fashion, 7000 starter pack)
# so bought goods render in the Bag; the fixture ids 1..40 must never be sold
# to the client again.
LEGACY_SHOP_GOODS = [
    {"goods_id": 101, "item_id": 9001, "count": 1, "currency": 1, "price": 250},
    {"goods_id": 102, "item_id": 9002, "count": 5, "currency": 1, "price": 600},
    {"goods_id": 103, "item_id": 20003, "count": 1, "currency": 1, "price": 3000},
    {"goods_id": 104, "item_id": 5001, "count": 1, "currency": 2, "price": 10},
    {"goods_id": 105, "item_id": 9003, "count": 10, "currency": 2, "price": 25},
    {"goods_id": 106, "item_id": 7000, "count": 1, "currency": 1, "price": 1500},
    {"goods_id": 107, "item_id": 9403, "count": 1, "currency": 1, "price": 500},
    {"goods_id": 108, "item_id": 9404, "count": 1, "currency": 1, "price": 100},
    {"goods_id": 201, "item_id": 20001, "count": 1, "currency": 1, "price": 8000},
    {"goods_id": 202, "item_id": 20101, "count": 1, "currency": 1, "price": 15000},
    {"goods_id": 203, "item_id": 20201, "count": 1, "currency": 2, "price": 60},
    {"goods_id": 301, "item_id": 50001, "count": 1, "currency": 1, "price": 5000},
    {"goods_id": 302, "item_id": 50002, "count": 1, "currency": 1, "price": 9000},
    {"goods_id": 303, "item_id": 40101, "count": 1, "currency": 1, "price": 2000},
    {"goods_id": 304, "item_id": 40201, "count": 1, "currency": 2, "price": 20},
]

# shops: shop_id -> goods list (real TOOL/EQUIP + legacy BIGSALE + car shop 9)
SHOPS = {
    0: {"name": "Tool Shop", "goods": _build_real_shop(0)},
    1: {"name": "Equip Shop", "goods": _build_real_shop(1)},
    2: {"name": "Big Sale (legacy test goods)", "goods": LEGACY_SHOP_GOODS},
    9: {
        "name": "Car Shop",
        "car_shop": True,
        # the real car shop sold the car exchange vouchers (ItemData 9301-9307)
        # which the client exchanges into the actual vehicles (CarData 1001-1007)
        "goods": [
            {"goods_id": 901, "item_id": 9301, "count": 1, "car_id": 1001,
             "name": "North Star", "currency": 1, "price": 1888},
            {"goods_id": 902, "item_id": 9303, "count": 1, "car_id": 1002,
             "name": "Thunder", "currency": 1, "price": 5888},
            {"goods_id": 903, "item_id": 9304, "count": 1, "car_id": 1003,
             "name": "Conqueror", "currency": 1, "price": 8888},
            {"goods_id": 904, "item_id": 9302, "count": 1, "car_id": 1004,
             "name": "Bison", "currency": 1, "price": 18888},
            {"goods_id": 905, "item_id": 9305, "count": 1, "car_id": 1005,
             "name": "Night Walker", "currency": 1, "price": 28888},
            {"goods_id": 906, "item_id": 9306, "count": 1, "car_id": 1006,
             "name": "Golden King", "currency": 2, "price": 100},
            {"goods_id": 907, "item_id": 9307, "count": 1, "car_id": 1007,
             "name": "Christmas Sleigh", "currency": 2, "price": 50},
        ],
    },
}


def mount_data(mount_id) -> dict | None:
    """MountData row. (The client's car table CarData is absent from the
    bundle; MountData.ID is the mount/mountId string.)"""
    mid = str(mount_id)
    for r in GD.game_tables().get("MountData") or []:
        if r.get("ID") == mid:
            return r
    return None

def mount_color_ids(mount_id) -> list:
    """MountData.ColorStr split on '#' — the color ids this mount can wear."""
    row = mount_data(mount_id)
    raw = (row or {}).get("ColorStr") or ""
    return [c for c in str(raw).split("#") if c]

def color_data(color_id) -> dict | None:
    """ColorData row: {ID, PriceType, PriceCost, ...}; used by mount_use_color."""
    cid = str(color_id)
    for r in GD.game_tables().get("ColorData") or []:
        if r.get("ID") == cid:
            return r
    return None


# EnemyRevengeRootLogic.OnClickWarpBtn consumes this item to teleport to the
# target (GameDefine.EnemyWarpToolItem). ItemData row 5025 "仇杀传送道具".
ENEMY_WARP_TOOL_ITEM = 5025


def map_info(map_id) -> dict | None:
    """MapInfoData row for a map id (the client's map/scene table)."""
    mid = str(map_id)
    for r in GD.game_tables().get("MapInfoData") or []:
        if r.get("ID") == mid:
            return r
    return None


def is_big_world_map(map_id) -> bool:
    """MAPTYPE.BIG_WORLD = 1: the only maps the enemy-revenge Trace/Warp
    client buttons accept (EnemyRevengeRootLogic gates on MapType ==
    MAPTYPE.BIG_WORLD before auto-move or consuming the warp tool)."""
    info = map_info(map_id)
    return info is not None and str(info.get("Type")) == "1"

# guild shop (SHOP_TYPE.GUILD_SHOP tab, bought with guild contribution — the
# real ShopData Shop=3 rows). Most goods cost GUILD_CONTRIBUTE (PriceType 3);
# the exp-packs 5011/5012/5013 cost DIAMOND (PriceType 2) and are level-gated.
def _build_guild_shop():
    rows = GD.game_tables().get("ShopData") or []
    goods = []
    for r in rows:
        if str(r.get("Shop")) != "3":
            continue
        goods_id = int(r.get("ID") or 0)
        item_id = int(r.get("ItemID") or 0)
        if not goods_id or not item_id:
            continue
        price_type = int(r.get("PriceType") or 0)
        discount = _ec_int(r.get("Discount"))
        goods.append({
            "goods_id": goods_id,
            "item_id": item_id,
            "count": 1,
            "currency": CURRENCY_BY_PRICE_TYPE.get(price_type,
                                                   CURRENCY_CONTRIBUTE),
            "price": int(r.get("Price") or 0),
            "price_type": price_type,
            "limit": int(r.get("Limit") or 0),
            "quality": _ec_int(r.get("Quality")),
            "discount": discount if 0 < discount < 100 else 0,
            "min_level": int(r.get("MinLevel") or 0),
            "max_level": int(r.get("MaxLevel") or 0),
        })
    return goods


GUILD_SHOP = _build_guild_shop()

# SHOP_TYPE.GUILD_SHOP (client ShopTabRootLogic type 3) served by ask_shop_list
SHOPS[3] = {"name": "Guild Store", "goods": GUILD_SHOP}


def find_shop_good(item_id: int):
    """First goods entry across every shop selling the given real item id
    (buy_shop_item falls back to a global goods search the same way)."""
    for sh in SHOPS.values():
        for g in (sh.get("goods") or []):
            if g["item_id"] == item_id:
                return g
    return None


def goods_by_id(goods_id: int):
    """Resolve a goods_id across every shop (used by buy_shop_item's global
    fallback when the client omits or mistypes the shop type)."""
    for sh in SHOPS.values():
        for g in (sh.get("goods") or []):
            if g["goods_id"] == goods_id:
                return g
    return None

# --- missions ---------------------------------------------------------------
MISSIONS = {
    # buy/reward item ids are REAL ItemData rows (9001/9002 potions,
    # 20001 class-1 fist weapon, 20003 class-1 chest) — mission rewards land
    # in the bag, so legacy fixture ids would freeze the client's Bag tabs.
    1001: {
        "name": "Stock Up",
        "type": "buy",
        "item_id": 9001,
        "count": 2,
        "reward": {"gold": 1000, "diamond": 2, "items": {9002: 2}},
        "next": 1002,
    },
    1002: {
        "name": "Armed and Ready",
        "type": "buy",
        "item_id": 20001,
        "count": 1,
        "reward": {"gold": 3000, "diamond": 5, "items": {20003: 1}},
        "next": None,
    },
    2001: {
        "name": "Courier Run",
        "type": "visit",
        "map_id": MAIN_CITY_MAP,
        "count": 1,
        "reward": {"gold": 800, "diamond": 1, "items": {9001: 3}},
        "next": None,
    },
}

# --- daily missions (Class-0 DAILY + DAILY_END board) -----------------------
# DailyMissionData rows 20001..29118 each share the ID of a Class-0
# MissionData row ("DAILY"). A level band (LevelMin..LevelMax) exposes a
# ~24-mission board: 8-11 "Defeat the Enemy", 6 "Visit local residents", a
# 5-row "Looking for..."/vision chain, plus the 29xxx flash rows. The two
# reward tabs (_show_rhdh / _show_rhqh) resolve PER LEVEL through
# AdaptData.DorpKeyDic -> two ShowRewardData rows.
def _daily_mission_rows() -> list:
    out = []
    for r in (GD.game_tables().get("DailyMissionData") or []):
        i = r.get("ID")
        if i and str(i).strip().isdigit():
            out.append(r)
    return sorted(out, key=lambda r: int(r["ID"]))


def daily_mission_ids_for_level(level: int) -> list:
    """The real daily board for a character level (band-matched rows)."""
    out = []
    for r in _daily_mission_rows():
        try:
            lo, hi = int(r.get("LevelMin") or 0), int(r.get("LevelMax") or 0)
        except (TypeError, ValueError):
            continue
        if lo <= level <= hi:
            out.append(int(r["ID"]))
    return out


DAILY_MISSION_IDS = [int(r["ID"]) for r in _daily_mission_rows()]


def _adapt_dorp_key(level: int, key: str) -> str:
    """AdaptData[level].DorpKeyDic[`key`] — the per-level ShowRewardData id a
    reward placeholder (_show_rhdh etc.) resolves to."""
    for r in (GD.game_tables().get("AdaptData") or []):
        if str(r.get("ID")) == str(level):
            return str(r.get(key) or "").strip()
    return ""


def daily_reward_items(level: int, slot: int = 0) -> list:
    """Real per-level daily-mission reward: the ShowRewardData items for the
    AdaptData slot key (`_show_rhdh` tier 0, `_show_rhqh` tier 1)."""
    key = ("_show_rhdh", "_show_rhqh")[slot]
    return GD.show_reward_items(_adapt_dorp_key(level, key))


def _escort_day() -> str:
    """Day key for the escort/robbery pool ledger (UTC)."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def escort_pool(db, char_id: int, aid) -> tuple:
    """(used, remaining) daily escort/robbery plays for an EscortData id.

    The shown `activity_info.CurNum` is `remaining`; `accept_mission` calls
    escrort_pool_consume to draw from the same day-scoped ledger. A stale
    stored day resets the counts so each new day restores MaxPlayNum runs.
    """
    erow = GD.escort_by_id(aid)
    if not erow:
        return 0, 0
    day, counts = db.get_escort_state(char_id)
    if day != _escort_day():
        counts = {}
    used = int(counts.get(str(aid), 0))
    maxn = int(erow.get("MaxPlayNum") or 0)
    return used, max(0, maxn - used)


def escort_pool_consume(db, char_id: int, aid) -> bool:
    """Draw one daily escort/robbery play; False when today's pool is spent."""
    day, counts = db.get_escort_state(char_id)
    if day != _escort_day():
        counts = {}
    erow = GD.escort_by_id(aid)
    maxn = int(erow.get("MaxPlayNum") or 0) if erow else 0
    used = int(counts.get(str(aid), 0))
    if used >= maxn:
        return False
    counts[str(aid)] = used + 1
    db.set_escort_state(char_id, _escort_day(), counts)
    return True


def _escort_mission(erow: dict) -> dict:
    """A real EscortData row as a Class-4/5 mission so escort/robbery runs
    ride the standard accept/complete RPCs. EscortData.Type 1 -> MissionData
    Class 4 (MISSION_CLASS_TYPE.ESCORT), Type 2 -> Class 5 (ROBBERY); the
    reward is resolved at completion time for the PLAYER'S level through the
    row's ShowRewardId DorpKeyDic key ('_drop_hs' -> a per-level
    ShowRewardData row), because the payout scales with level."""
    etype = int(erow.get("Type") or 1)
    return {
        "name": erow.get("Name") or "",
        "type": "escort",
        "class": 3 + etype,
        "count": 1,
        "reward": {"escort": str(erow.get("ID") or "")},
    }


for _erow in GD.escort_rows():
    _mid = _erow.get("MissionId")
    if _mid and str(_mid).isdigit():
        MISSIONS.setdefault(int(_mid), _escort_mission(_erow))
del _erow, _mid

# --- full MissionData coverage ------------------------------------------------
# The curated MISSIONS dict above models only the tutorial pair, a visit
# daily and the escorts. The REAL client's MissionData table holds 622 rows;
# the server must accept/complete any of them or the accept RPC returns
# "mission not found" (ret 2) and the chain stalls. `mission_def` falls back
# to the real row's kill-count Target (MissionRequireData/KillTargetMissionData
# by LogicID) and its ShowRewardId payout (ShowRewardData), which includes
# currency/exp ids (1001/2001...) that `_grant_reward_items` routes to
# balances instead of the bag.

_MISSION_ROWS = None


def mission_rows() -> dict:
    """MissionData rows keyed by their STRING id (numeric ids only; the raw
    export carries a few non-numeric header rows)."""
    global _MISSION_ROWS
    if _MISSION_ROWS is None:
        _MISSION_ROWS = {}
        for r in (GD.game_tables().get("MissionData") or []):
            rid = r.get("ID")
            if rid and str(rid).strip().isdigit():
                _MISSION_ROWS[str(rid)] = r
    return _MISSION_ROWS


def mission_row(mission_id) -> dict:
    return mission_rows().get(str(mission_id))


def _mission_require_count(row: dict) -> int:
    """A MissionData row's objective count: the LogicID's RequireNum in
    KillTargetMissionData (map-scoped kill targets) or MissionRequireData."""
    lid = str(row.get("LogicID") or "").strip()
    for tbl in ("KillTargetMissionData", "MissionRequireData"):
        for r in (GD.game_tables().get(tbl) or []):
            if str(r.get("ID")) == lid and str(r.get("RequireNum") or "").isdigit():
                return int(r["RequireNum"])
    return 0


def mission_target_npcs(row: dict) -> set:
    """NpcData row ids the mission's logic kills: the LogicID target(s)."""
    lid = str(row.get("LogicID") or "").strip()
    out = set()
    for r in (GD.game_tables().get("KillTargetMissionData") or []):
        if str(r.get("ID")) == lid and r.get("NpcID"):
            out.add(str(r["NpcID"]))
    for r in (GD.game_tables().get("MissionRequireData") or []):
        if str(r.get("ID")) == lid and r.get("NPCID"):
            out.add(str(r["NPCID"]))
    return out


def time_limit_mission_bonus(mission_id, star: int) -> list:
    """Class-8 time-limit chain STAR-milestone payout (the base ShowRewardId
    bundle is granted separately via the mission's own reward). star is what
    the client sends in complete_mission.parm (GetTimeLimitMissionStar: rest
    >= Reward3Time -> 3, >= Reward2Time -> 2, >= Reward1Time -> 1, else 0),
    so faster completions stack Reward1/2/3 milestone bundles."""
    row = mission_row(str(mission_id))
    if row is None or str(row.get("Class")) != "8":
        return []
    tlid = str(row.get("TimeLimitId") or "")
    tlr = next((r for r in (GD.game_tables()
                            .get("TimeLimitMissionData") or [])
                if str(r.get("ID")) == tlid), None)
    if tlr is None:
        return []
    items = []
    for col, need in (("Reward1", 1), ("Reward2", 2), ("Reward3", 3)):
        if star < need:
            continue
        rid = str(tlr.get(col) or "")
        if rid.isdigit():
            items.extend(GD.show_reward_items(rid))
    return items


def _mission_show_reward_id(row: dict) -> str:
    """The ShowRewardData id for a mission: explicit ShowRewardId, else the
    XD/QJ/NQS column (the main chain's three difficulty variants all point
    to the same bundle, so the first non-empty is used). Class-8 time-limit
    chain rows carry no direct reward in the export — their payout comes from
    the TimeLimitMissionData row (TimeLimitId -> ShowRewardId), e.g. the
    460xx main line resolves to SRD 70001 (exp + gold)."""
    for k in ("ShowRewardId", "XDShowID", "QJShowID", "NQSShowID"):
        v = str(row.get(k) or "").strip()
        if v.isdigit():
            return v
    tlid = str(row.get("TimeLimitId") or "").strip()
    if tlid.isdigit():
        for tlr in GD.game_tables().get("TimeLimitMissionData") or []:
            if str(tlr.get("ID")) == tlid:
                return str(tlr.get("ShowRewardId") or "").strip()
    return ""


def mission_def(mission_id):
    """Mission definition for a character RPC: the curated MISSIONS override
    (tutorial pair / visit daily / real escorts) or a real MissionData row
    with the kill-count target and ShowRewardId payout."""
    mid = int(mission_id)
    curated = MISSIONS.get(mid)
    if curated is not None:
        return curated
    row = mission_row(mid)
    if row is None:
        return None
    try:
        cls = int(row.get("Class") or 0)
    except (TypeError, ValueError):
        cls = 0
    nxt = row.get("NextID")
    if nxt is not None and str(nxt).strip():
        try:
            nxt = int(nxt)
        except (TypeError, ValueError):
            nxt = None
    else:
        nxt = None
    return {
        "name": row.get("Name") or str(mid),
        "class": cls,
        "count": _mission_require_count(row) or 1,
        "reward": {"_items": GD.show_reward_items(_mission_show_reward_id(row)) or
                              [(1001, 0)]},
        "next": nxt,
    }

# --- online missions (scuffle pane, Class-7 kill missions) -------------------
# The scuffle copy scene 1201 (CopySceneData SubType 20) shows ONE online
# mission rolled once per day from OnlineMissionData. The panel
# (NewActivityInfoRootLogic.UpdateScuffleInfo) renders it when the copy's
# copyscene_info.str holds an OnlineMissionData id. Every row maps to a
# Class-7 MissionData whose LogicID resolves to a MissionRequireData RequireNum
# kill count; the reward preview comes from its ShowReward ShowRewardData row.
# refresh_online_misison(309) re-rolls it for HangupMissionCost GOLD (= ingots,
# see CURRENCY_BY_PRICE_TYPE — MONEY_TYPE.GOLD is the gold-bar currency).
ONLINE_MISSION_COPY_SCENE = 1201      # CopySceneData id of the scuffle
ONLINE_MISSION_STATE = {0: "idle", 1: "accepted", 2: "complete"}


def _load_online_missions() -> dict:
    out = {}
    for r in (GD.game_tables().get("OnlineMissionData") or []):
        oid = str(r.get("ID") or "")
        if not oid or not str(r.get("MissionId") or "").isdigit():
            continue
        try:
            out[oid] = {
                "mission_id": int(r["MissionId"]),
                "level_min": int(r.get("LevelMin") or 1),
                "level_max": int(r.get("LevelMax") or 80),
                "star": int(r.get("MissionStar") or 0),
                "weights": int(r.get("Weights") or 0),
                "drop_id": str(r.get("DropID") or ""),
                "show_reward": str(r.get("ShowReward") or ""),
            }
        except (TypeError, ValueError):
            continue
    return out


ONLINE_MISSIONS = _load_online_missions()


def _load_mission_require() -> dict:
    out = {}
    for r in (GD.game_tables().get("MissionRequireData") or []):
        lid = str(r.get("ID") or "")
        qty = r.get("RequireNum")
        if lid and qty:
            try:
                out[lid] = int(qty)
            except (TypeError, ValueError):
                pass
    return out


MISSION_REQUIRE = _load_mission_require()

# refresh_online_misison cost in GOLD (ingots) — ConfigData HangupMissionCost
# ("刷新挂机任务消耗金条"): the client reads ConfigData by the same key and only
# sends 309 after GameMoneyHelper.BeforeCheckBuy passes client-side.
HANGUP_MISSION_COST = 20
for _cfg in (GD.game_tables().get("ConfigData") or []):
    if str(_cfg.get("Key")) == "HangupMissionCost":
        try:
            HANGUP_MISSION_COST = int(_cfg.get("ContentValue"))
        except (TypeError, ValueError):
            pass
        break


def roll_online_mission(level: int):
    """Weighted OnlineMissionData pick for a player's level band (Weights)."""
    import random
    pool = [(oid, om) for oid, om in ONLINE_MISSIONS.items()
            if om["level_min"] <= level <= om["level_max"]]
    if not pool:
        return None
    total = sum(om["weights"] for _, om in pool)
    if total <= 0:
        return pool[random.randrange(len(pool))][0]
    draw = random.randint(1, total)
    for oid, om in pool:
        draw -= om["weights"]
        if draw <= 0:
            return oid
    return pool[-1][0]


def online_mission_require(online_id: str) -> int:
    """Kill count the client renders as 'progress/RequireNum'."""
    om = ONLINE_MISSIONS.get(str(online_id))
    if not om:
        return 1
    mdef = None
    for r in (GD.game_tables().get("MissionData") or []):
        if str(r.get("ID")) == str(om["mission_id"]):
            mdef = r
            break
    if not mdef:
        return 1
    return int(MISSION_REQUIRE.get(str(mdef.get("LogicID")), 1))


def online_mission_target(online_id: str):
    """The NpcData id the Class-7 mission asks the player to kill."""
    om = ONLINE_MISSIONS.get(str(online_id))
    if not om:
        return None
    for r in (GD.game_tables().get("MissionData") or []):
        if str(r.get("ID")) == str(om["mission_id"]):
            return str(r.get("Target")) if r.get("Target") else None
    return None


def online_mission_map(online_id: str):
    """The scene/copy map the mission's target NPC lives on (TargetMapId)."""
    om = ONLINE_MISSIONS.get(str(online_id))
    if not om:
        return ""
    for r in (GD.game_tables().get("MissionData") or []):
        if str(r.get("ID")) == str(om["mission_id"]):
            return str(r.get("TargetMapId") or "")
    return ""


# --- combat / npcs ------------------------------------------------------------
# skills: real per-class skill groups from SkillData merged over the legacy
# generic set
SKILLS = {
    1: {"name": "Basic Attack", "damage": 5},
    2: {"name": "Heavy Strike", "damage": 15},
    3: {"name": "Power Blow", "damage": 30},
}
SKILLS.update(REAL_SKILLS)

# NPC kinds per map: kind -> (name, level, max_hp, damage, exp, loot table)
# loot: {item_id: (drop chance 0..1, count)}
#
# npcdataid/atk/def are REAL NpcData rows recovered from the APK's
# Data.bundle (server/game_data.py-style extraction): the client's
# npc_create_handler -> ObjInitNpcData.InitData hard-looks-up
# DataManager.GetNpcDataByID(npc_attribute.npcdataid) — an id that is not in
# the client's NpcData table returns null and crashes the client (loading
# window freezes at 90%). Rows used (NpcData CSV):
#   21131 RepairMan  Lv.1 Atk 20 Hp 2800 Def 100  (model NPC_Nan_009)
#   21132 Horro      Lv.2 Atk 25 Hp 3640 Def 110  (model NPC_Nan_006)
#   21133 Punk       Lv.3 Atk 30 Hp 4480 Def 120  (model NPC_Nan_015)
#   61101 Office lady Lv.6 Atk 90 Hp 2500 Def 150 (model NPC_Nv_002)  (boss)
NPC_KINDS = {
    # loot ids are REAL ItemData rows (9001/9002/9003 = heal potions, 5001 =
    # gold card) — a bag item with no ItemData row freezes the Bag subtabs.
    1: {"name": "RepairMan", "npcdataid": "21131", "level": 1, "max_hp": 60,
        "damage": 6, "exp": 40, "gold": 80,
        "loot": {9001: (0.5, 1), 9002: (0.4, 2)}},
    2: {"name": "Horro", "npcdataid": "21132", "level": 2, "max_hp": 120,
        "damage": 12, "exp": 90, "gold": 200,
        "loot": {9002: (0.15, 1), 9001: (0.6, 2)}},
    3: {"name": "Punk", "npcdataid": "21133", "level": 3, "max_hp": 300,
        "damage": 25, "exp": 300, "gold": 800,
        "loot": {9003: (0.08, 1), 5001: (0.2, 1)}},
}

# guild boss guardians (enter_guild_boss_scene): real NpcData rows 9001xx
# (e.g. 900101 "Jerry the Ripper"); WorldNpc/encode_npc look these up by kind.
for _boss in ("900101", "900102", "900103", "900104", "900105", "900106",
              "900107"):
    NPC_KINDS[int(_boss)] = {"name": "GuildBoss", "npcdataid": _boss,
                             "level": 30, "max_hp": 50000, "atk": 900}


def npc_kind_for_row(npcdataid) -> dict:
    """Register (and return) a WorldNpc kind for a real NpcData row.

    Online-mission targets (41011 etc.) and other copy NPCs come from the APK
    NpcData table; the client's ObjInitNpcData dereferences the row by the
    npcdataid we send, so a target with no row would desync the scene.
    """
    npcdataid = str(npcdataid)
    key = int(npcdataid)
    kind = NPC_KINDS.get(key)
    if kind is not None:
        return kind
    row = GD.npc_row(npcdataid)
    if not row:
        raise KeyError("no NpcData row for %s" % npcdataid)
    level = int(row.get("Lv") or 1)
    hp = int(row.get("Hp") or 100)
    atk = int(row.get("Atk") or 0)
    kind = {
        "name": row.get("Name") or npcdataid,
        "npcdataid": npcdataid,
        "level": level,
        "max_hp": hp,
        "damage": max(1, (atk * level) // 100),
        "exp": hp // 10 + level * 30,
        "gold": hp // 12 + level * 20,
        "loot": {},
    }
    NPC_KINDS[key] = kind
    return kind

def _mission_npc_spawns() -> dict:
    """Spawn entries for the REAL daily "Defeat the Enemy"/"Visit local
    residents" monsters (NpcData row ids) on their mission maps.

    Each DailyMissionData Class-0 row's MissionData TargetMapId names the map
    and its LogicID's NPC target is the monster to kill. Registering + seeding
    those monsters makes the pushed daily board actually completable: The
    client reports their deaths via local_npc_die, which the server routes to
    _bump_kill_missions -> _bump_daily_mission. Positions are deterministic
    (hashed by npc row + map) so tests and sessions are stable.
    """
    spawns: dict = {}
    seen = set()
    _hash = __import__("hashlib").md5
    for r in _daily_mission_rows():
        mid = int(r["ID"])
        mrow = mission_row(mid)
        if mrow is None:
            continue
        tmap = str(mrow.get("TargetMapId") or "").strip()
        if not tmap.isdigit():
            continue
        for npcid in sorted(mission_target_npcs(mrow)):
            key = (tmap, npcid)
            if key in seen:
                continue
            seen.add(key)
            try:
                kind = npc_kind_for_row(npcid)
            except (KeyError, TypeError, ValueError):
                continue
            h = _hash(("%s:%s" % key).encode()).digest()
            for j in range(2):          # two members of the gang per map
                x = 300 + (h[0] + h[1] * j) % 1400
                z = 300 + (h[2] + h[3] * j) % 1400
                spawns.setdefault(tmap, []).append((int(npcid), x, 0, z))
    return spawns


# The main open-world map the client loads after character pick.
# npc spawn tables: map_id -> [(kind, x, y, z)]
NPC_SPAWNS = {
    MAIN_CITY_MAP: [(1, 300, 0, 300), (1, 320, 0, 310), (2, 500, 0, 500),
                    (3, 900, 0, 900)],
}
for _map_id, _spawns in _mission_npc_spawns().items():
    NPC_SPAWNS.setdefault(_map_id, []).extend(_spawns)
del _map_id, _spawns

# player base combat values (a weapon's `power` is added to attack)
PLAYER_BASE_ATTACK = 12
PLAYER_BASE_HP = 100
RESPAWN_HP_FRACTION = 1.0

# skills: real per-class skill groups from SkillData merged over the legacy
# generic set
SKILLS = {
    1: {"name": "Basic Attack", "damage": 5},
    2: {"name": "Heavy Strike", "damage": 15},
    3: {"name": "Power Blow", "damage": 30},
}
SKILLS.update(REAL_SKILLS)

# --- copy scenes / dungeons -------------------------------------------------
# Wave-based PvE instances entered from the open world (client flow:
# enter_copy_scene -> npc_create per wave -> single_copy_scene_npc_die ->
# next_wave -> copy_scene_result). The client drives combat; the server
# validates reports and pays rewards on success.
#
# copy_id -> {"name", "waves": [[npc kind, ...], ...], "reward": {...},
#             "countdown": seconds per wave}
COPY_SCENES = {
    1: {
        "name": "Back Alley Brawl",
        "waves": [[1, 1], [1, 1, 2]],
        "countdown": 60,
        "reward": {"gold": 1500, "diamond": 1, "items": {9001: 2}, "exp": 120},
    },
    2: {
        "name": "Docks Raid",
        "waves": [[2, 1], [2, 2], [3]],
        "countdown": 90,
        "reward": {"gold": 5000, "diamond": 3, "items": {50001: 1}, "exp": 400},
    },
}

# --- daily challenge copies (real CopySceneData) ----------------------------
# The client's NewDailyCopyUIRootLogic renders the daily-copy panel from
# sync_copyscenes_info and looks each copy up in CopySceneData (row names,
# SubType tabs: 7 car / 11 gold / 12 exp / 16 equip / 20 scuffle); the loot
# preview comes from ShowRewardId. Rows whose ShowRewardId is a numeric
# ShowRewardData id resolve to the REAL item list; `_`-prefixed ids compose
# rewards through the AdaptData/DorpKeyDic level key and don't survive in the
# bundle, so those fall back to the per-type XP/gold defaults below.

def _show_reward(reward_id):
    """Resolve a numeric ShowRewardData id to {items, gold, diamond}."""
    rid = str(reward_id)
    for r in (GD.game_tables().get("ShowRewardData") or []):
        if str(r.get("ID")) != rid or not rid.isdigit():
            continue
        items = {}
        for slot in range(1, 9):
            iid = r.get("Item%d" % slot)
            qty = r.get("ItemCount%d" % slot)
            if iid:
                try:
                    items[int(iid)] = int(qty or 1)
                except (TypeError, ValueError):
                    pass
        gold = items.pop(CURRENCY_CASH, 0) or 0
        diamond = items.pop(CURRENCY_DIAMOND, 0) or 0
        return {"items": items, "gold": gold, "diamond": diamond}
    return None


def _copy_default_reward(sub_type):
    """Type-1 daily copy fallback payout keyed by the panel tab."""
    # Item grants must be REAL ItemData rows (client Bag tabs NullReference
    # on unknown ids): 9001 紧急止血药 potion, 3001 零散配件 enhance material.
    base = {"gold": 1500, "diamond": 1, "items": {9001: 2}, "exp": 120}
    by_sub = {
        7: {"gold": 1500, "exp": 120},        # car copies
        11: {"gold": 3000, "exp": 100},       # gold copies
        12: {"gold": 500, "exp": 400},        # exp copies
        16: {"gold": 1000, "items": {3001: 1}, "exp": 200},  # equip copies
        20: {"gold": 2500, "diamond": 1, "exp": 300},        # scuffle
    }
    return by_sub.get(int(sub_type) if sub_type else 0, base)


def _exp_waves(map_id):
    """Real daily-EXP wave ladder from the DailyExpData row (sub_type 12).

    An EXP stage is GroupCount groups of WaveCount waves each; wave w inside
    a group carries GroupNpcCount[w] monsters whose NpcData id is Monsters[w]
    (e.g. map 223 = 7 groups x 4 waves of 5/10/15/20 thugs 2231-2234, 350
    kills total). Our extracted NpcData lacks the specific 223x rows, so
    unknown ids fall back to the generic kind so the waves stay spawnable.
    Returns None when the row is absent (no ladder override).
    """
    drow = next((r for r in (GD.game_tables().get("DailyExpData") or [])
                 if r.get("ID") == str(map_id)), None)
    if drow is None:
        return None
    try:
        wc = max(1, int(drow.get("WaveCount") or 1))
        gc = max(1, int(drow.get("GroupCount") or 1))
        counts = [int(x) for x in str(drow.get("GroupNpcCount") or "").split("#") if x]
        kinds = [int(x) for x in str(drow.get("Monsters") or "").split("#") if x]
    except ValueError:
        return None
    if not counts:
        return None

    def _kind(monster_id: int) -> int:
        try:
            kind = npc_kind_for_row(monster_id)
        except KeyError:
            return 1
        # a brand-new registered kind carries its own id; an existing kind
        # dict is keyed by its monster id already.
        return int(kind.get("id", monster_id))

    waves = []
    for _ in range(gc):
        for w in range(wc):
            n = counts[w] if w < len(counts) else counts[-1]
            raw = kinds[w] if w < len(kinds) else (kinds[-1] if kinds else 1)
            waves.append([_kind(raw)] * n)
    return waves


def _build_copy_scene_table():
    table = {}
    for r in (GD.game_tables().get("CopySceneData") or []):
        cid = str(r.get("ID") or "")
        if not cid.isdigit():
            continue
        cid = int(cid)
        reward_id = r.get("ShowRewardId") or ""
        reward = (_show_reward(reward_id)
                  if reward_id.isdigit() else None)
        if reward is None:
            reward = _copy_default_reward(r.get("SubType"))
        wave_count = max(2, int(r.get("Parm1") or 2))
        map_id = str(r.get("MapId") or cid)
        waves = [[1, 1], [1, 1, 2]] + [[1] * 3] * (wave_count - 2)
        if int(r.get("SubType") or 0) == 12:
            exp_waves = _exp_waves(map_id)
            if exp_waves:
                waves = exp_waves
        table[cid] = {
            "name": GD.localize(r.get("Name") or ""),
            "map_id": map_id,
            "sub_type": int(r.get("SubType") or 0),
            "min_level": int(r.get("MinLevel") or 0),
            "max_level": int(r.get("MaxLevel") or 80),
            "max_players": int(r.get("MaxPlayNum") or 3),
            "can_wipe": bool(r.get("CanWipeOut")),
            "countdown": max(30, int(r.get("WaitTime") or 5) * 60),
            "waves": waves,
            "reward": reward,
        }
    return table

# Real CopySceneData rows back the panel when the bundle table parses; the
# two legacy dev rows (1, 2) stay in as test fixtures so the legacy flows
# keep working alongside the real copy set.
COPY_SCENE_TABLE = _build_copy_scene_table()
if COPY_SCENE_TABLE:
    COPY_SCENES.update(COPY_SCENE_TABLE)


def copy_reward(copy_id) -> dict | None:
    """Real reward for a daily copy, or None when the row lacks a numeric
    ShowRewardId (composed `_`-key rewards ride the table fallback)."""
    cdef = COPY_SCENES.get(copy_id)
    if not cdef:
        return None
    rid = None
    for r in (GD.game_tables().get("CopySceneData") or []):
        if str(r.get("ID")) == str(copy_id):
            rid = r.get("ShowRewardId") or ""
            break
    return _show_reward(rid) if rid and rid.isdigit() else None


# --- tower (climb endless npc floors) ----------------------------------------
# client flow: request_tower_copy_info(202) -> enter_tower_copy_info(204)
# {floorID} -> fight -> continue_tower_copy(205) -> ... -> tower_wipe_out(208)
# {wipeType} -> grant_tower_reward(203) {type, id} -> tower_reset(230).
# The real floor table is TowerData (80 rows): every floor carries its own
# MapID (701+), ShowRewardID/DropID and ExistTime; the ShowRewardData of the
# per-floor ShowRewardID is what `grant` pays out. Floors whose SpecialRewardId
# is non-empty (e.g. every 5th) ride `tower_special_reward {floor, state}`.
TOWER = {
    "max_floor": 0,
    "floors_per_reward_block": 5,
    "reset_diamond_cost": 20,
    "per_floor": {},          # floor_id -> TowerData row (ints)
}


def _load_tower() -> dict:
    cfg = {
        "max_floor": 0,
        "floors_per_reward_block": 5,
        "reset_diamond_cost": 20,       # ConfigData TowerResetCost falls back
        "per_floor": {},
    }
    for r in (GD.game_tables().get("TowerData") or []):
        fid = str(r.get("FloorID") or "")
        if not fid.isdigit():
            continue
        if not r.get("ShowRewardID"):
            continue          # some rows are pure placeholders
        try:
            cfg["per_floor"][int(fid)] = {
                "map_id": str(r.get("MapID") or ""),
                "show_reward": int(r["ShowRewardID"]),
                "drop": str(r.get("DropID") or ""),
                "wait_time": _ec_int(r.get("WaitTime")),
                "exist_time": _ec_int(r.get("ExistTime")),
                "special_reward": str(r.get("SpecialRewardId") or ""),
                "need_combo": _ec_int(r.get("NeedComboVal")),
            }
        except (TypeError, ValueError):
            continue
    cfg["max_floor"] = len(cfg["per_floor"])
    for _cfg in (GD.game_tables().get("ConfigData") or []):
        if str(_cfg.get("Key")) in ("TowerResetCost", "ResetTowerDiamondCost"):
            try:
                cfg["reset_diamond_cost"] = int(_cfg.get("ContentValue"))
            except (TypeError, ValueError):
                pass
    return cfg


TOWER = _load_tower()


def tower_floor_row(floor_id: int):
    """TowerData row for a 0-based floor index, or {} past the top."""
    return TOWER["per_floor"].get(int(floor_id)) or {}


def tower_special_rewards(cleared_floor: int, claimed) -> list:
    """[(floor, state)] for every floor with a SpecialRewardId.

    `claimed` is a callable(fid) -> bool (DB progress lookup); the client
    shows a tip when an unclaimed (state 0) special floor is <= cleared.
    """
    out = []
    for fid in sorted(TOWER["per_floor"]):
        row = TOWER["per_floor"][fid]
        if not row["special_reward"]:
            continue
        out.append((fid, 1 if claimed(fid) else 0))
    return out

# --- rank pvp (tianTi ladder) ------------------------------------------------
# client flow: request_random_rank_pvp_opponent -> rank_pvp_start ->
# simulated 1v1 resolved server-side from reported attacks
# (rank_pvp_player_attack / rank_pvp_other_player_die) -> tiantti_result
RANK_PVP = {
    "base_score": 1000,
    "win_score": 25,
    "lose_score": -15,
    "win_gold": 1200,
    "win_diamond": 2,
    "win_count_reward": 500,     # gold per 5 cumulative wins
    "max_times": 10,             # ladder fights per day (PlayerRankPVPData.MaxRankTimes)
}

# --- rewarded video ads (watch_video_info 452) -------------------------------
# No VideoData config survives in the shipped Data.bundle, so the per-ad
# payout is a server-side assumption (documented, not client-sourced).
VIDEO_REWARD = {
    "diamond_per_ad": 5,
    "daily_cap": 20,
}


def day_key() -> str:
    """Local calendar day key (YYYY-MM-DD) for daily-reset progress keys."""
    import time
    return time.strftime("%Y-%m-%d")


def shop_purchase_key(goods_id: int) -> str:
    """Day-scoped purchase-ledger key for a shop goods (ShopData items with a
    Limit + ResetCycle). The client shows `remainCount = Limit - curNum` and
    caps its buy box on it, so the server must recount per cycle."""
    return "shop_bought_%s_%s" % (goods_id, day_key())


# --- big packs / daily buy (buy_big_pack 272) --------------------------------
# Rewards come from the real DailyBuyData table (ContentValues are strings).
# `value` = the diamond cost; items 1001/1002 are cash/ingot currency rows.
def big_pack(pack_id) -> dict | None:
    rows = GD.game_tables().get("DailyBuyData") or []
    for r in rows:
        if str(r.get("ID")) != str(pack_id):
            continue
        items = []
        for slot in range(1, 6):
            iid = r.get("ItemID%d" % slot)
            cnt = r.get("ItemCount%d" % slot)
            if iid:
                try:
                    items.append((int(iid), int(cnt)))
                except (TypeError, ValueError):
                    pass
        return {
            "id": str(pack_id),
            "items": items,
            "value": int(r.get("Value") or 0),
        }
    return None


try:
    BIG_PACK_IDS = [str(r.get("ID")) for r in
                    (GD.game_tables().get("DailyBuyData") or [])]
except Exception:
    BIG_PACK_IDS = []

# --- welfare / mystery / big-sale packs (BigPackageData) ----------------------
# `request_big_pack` (260) / `request_special_big_pack` (274) -> the server
# pushes `special_big_pack` objects keyed by ID; each panel filters by SellType
# (0 = BigPackRoot, 1 = MysteryShop, 2 = ShopBigSale) and state == 0. Buy goes
# through `buy_big_pack` (272) with PriceType/PriceCost currency, granting the
# profession-specific reward set (XD/QJ/NQ columns) plus ItemID5.
_PACK_PREFIX = {0: "XD", 1: "QJ", 2: "NQ"}


def big_package(pack_id) -> dict | None:
    """BigPackageData row transform: id, sell_type, price, items per prof."""
    rows = GD.game_tables().get("BigPackageData") or []
    for r in rows:
        if str(r.get("ID")) != str(pack_id):
            continue
        return _big_package_row(r)
    return None


def _big_package_row(r: dict) -> dict:
    return {
        "id": str(r.get("ID")),
        "sell_type": int(r.get("SellType") or 0),
        "price_type": int(r.get("PriceType") or 0),
        "price": int(r.get("PriceCost") or 0),
        "min_level": int(r.get("LevelMin") or 0),
        "max_level": int(r.get("LevelMax") or 0) or 9999,
        "recharge_min": int(r.get("RechargeMin") or 0),
        "rows": r,
        "items": {
            prof: [(int(r.get(prefix + "ItemID%d" % i)),
                    int(r.get(prefix + "ItemCount%d" % i) or 0))
                   for i in range(1, 5)
                   if r.get(prefix + "ItemID%d" % i)]
            for prof, prefix in _PACK_PREFIX.items()
        },
    }


def big_package_items(pack: dict, profession: int) -> list:
    """Reward list a player sees for their profession (XD/QJ/NQ) + ItemID5."""
    prefix = _PACK_PREFIX.get(profession, "XD")
    rows = pack["rows"]
    items = []
    for i in range(1, 5):
        iid = rows.get(prefix + "ItemID%d" % i)
        if iid:
            items.append((int(iid), int(rows.get(prefix + "ItemCount%d" % i) or 0)))
    if rows.get("ItemID5"):
        items.append((int(rows["ItemID5"]),
                      int(rows.get("ItemCount5") or 0)))
    return items


def big_package_eligible(pack: dict, level: int) -> bool:
    """Server-side availability: level gate and no recharge prerequisite
    (the sandbox has no billing, so recharge-gated packs are withheld)."""
    return (pack["sell_type"] == 0
            or not pack.get("recharge_min")
            and pack["min_level"] <= level <= pack["max_level"])


_REAL_ITEM_IDS: set | None = None


def _real_item_ids() -> set:
    """Every ItemData row id (the full APK table, 683 rows). The legacy
    `game_data.ITEMS` fixture holds only 24 special ids, so the shippable
    check must read the real table."""
    global _REAL_ITEM_IDS
    if _REAL_ITEM_IDS is None:
        _REAL_ITEM_IDS = {
            str(r.get("ID")) for r in (GD.game_tables().get("ItemData") or [])
        }
    return _REAL_ITEM_IDS


def big_package_shippable(row: dict) -> bool:
    """A BigPackageData row is shippable only when every grant item resolves
    to a real ItemData row. The client renders each pack's item icons via
    DataManager.GetItemDataByID and CRASHES on a null row, so the corrupt
    designer-note rows in the table (紫装备 has no items at all; 蓝装备/卖时装！
    reference item ids 1000/10000 that don't exist) must never be pushed."""
    real = _real_item_ids()
    found = False
    for prefix in ("XD", "QJ", "NQ"):
        for i in range(1, 5):
            iid = row.get(prefix + "ItemID%d" % i)
            if not iid:
                continue
            found = True
            if str(iid) not in real:
                return False
    iid5 = row.get("ItemID5")
    if iid5:
        found = True
        if str(iid5) not in real:
            return False
    return found


def big_package_rewards(pack: dict, profession: int) -> list[tuple]:
    """Reward list for commercial grants: [(itemId, count, quality)].

    Like `big_package_items` but keeps each reward's Quality column (the
    client's SimpleRewardRootLogic colors the grant from it).
    """
    prefix = _PACK_PREFIX.get(profession, "XD")
    rows = pack["rows"]
    items = []
    for i in range(1, 5):
        iid = rows.get(prefix + "ItemID%d" % i)
        if iid:
            items.append((int(iid),
                          int(rows.get(prefix + "ItemCount%d" % i) or 0),
                          int(rows.get(prefix + "Quality%d" % i) or 0)))
    if rows.get("ItemID5"):
        items.append((int(rows["ItemID5"]),
                      int(rows.get("ItemCount5") or 0),
                      int(rows.get("Quality5") or 0)))
    return items


def pack_by_product(product_id) -> dict | None:
    """BigPackageData row whose ProductId matches an IAP store SKU."""
    if not product_id:
        return None
    pid = str(product_id).strip().lower()
    for r in (GD.game_tables().get("BigPackageData") or []):
        if str(r.get("ProductId") or "").strip().lower() == pid:
            return _big_package_row(r)
    return None


def first_buy_data() -> dict | None:
    """FirstBuyData row 1 -> {id, prof{XD: [...], QJ: [...], NQ: [...]},
    items: [(itemId, count, quality)]} shared slots ItemID2..5."""
    rows = GD.game_tables().get("FirstBuyData") or []
    if not rows:
        return None
    r = rows[0]
    prof_items, common = {}, []
    for prof, prefix in _PACK_PREFIX.items():
        entry = []
        for i in range(1, 5):
            iid = r.get(prefix + "ItemID%d" % i)
            if iid:
                entry.append((int(iid),
                              int(r.get(prefix + "ItemCount%d" % i) or 0),
                              int(r.get(prefix + "Quality%d" % i) or 0)))
        prof_items[prof] = entry
    for i in range(2, 6):
        iid = r.get("ItemID%d" % i)
        if iid:
            common.append((int(iid),
                           int(r.get("ItemCount%d" % i) or 0),
                           int(r.get("Quality%d" % i) or 0)))
    return {"id": str(r.get("ID")), "prof": prof_items, "items": common}

# --- slot machine ------------------------------------------------------------
# Slot machine (real v235 tables): a spin COSTS DIAMONDS (SlotAutoData ID 1 =
# 100 diamonds; auto tiers 2/3/4 buy 5/10/20 rolls). Every spin lands on a
# SlotData row whose ShowRewardID resolves to real ShowRewardData items that
# are granted immediately and replayed in ret_spin_slot.slot_items. Row odds
# are the REAL SlotData `Prob`/`Prob_Free` columns (SlotData.cs reads both);
# the pity sum reward pays every `sum_every_spins` spins (client hard-codes
# SumMaxLimit=10).
SLOT = {
    "spin_cost": 100,          # SlotAutoData[1].PriceCost (diamonds)
    "price_type": 2,           # GameDefine.MONEY_TYPE.DIAMOND
    "sum_every_spins": 10,     # client SlotUIRootLogic.SumMaxLimit
    "sum_bonus_items": [(4003, 3), (1003, 50)],   # augment stone (保底) + diamonds
    # row odds come from the REAL SlotData columns (Prob / Prob_Free); the
    # old guessed row_weights/rank4_weight/rank5_weight were removed.
}

# --- wild boss (open-world raid boss) ----------------------------------------
# client flow: request_wild_boss_info(200) -> enter_wild_boss(201) ->
# fight via the standard combat tags -> shared HP pool per map; respawns
# on demand at full strength once killed
WILD_BOSS = {
    "kind": 3,                      # Mob Boss stats
    "spawn": {"x": 1200, "y": 0, "z": 1200, "o": 0},
    "countdown": 120,
}

# --- survive (survival assault) ----------------------------------------------
# client flow: request_survive_top(245) -> enter_survive_batttle(246) ->
# endless escalating npc waves (kills reported via single_copy_scene_npc_die)
# -> survive_battle_finish(637) pays scaled rewards and records the best wave
SURVIVE = {
    "countdown": 90,
    "reward": {"gold": 300, "exp": 100},   # multiplied by the wave reached
}

# --- bar fight (time-activity type 4) -----------------------------------------
# client flow: sign_bar_fight(282) while State==1 enrolls, then
# enter_bar_fight(207) while State==2 starts the bar-scene brawl. The fight
# reuses the survive wave machinery (kills via single_copy_scene_npc_die);
# no bar_fight_finish tag exists in the protocol — the run ends client-side
# with leave_copy_scene. TimerActivityData row 1 ("Battle Event", EventType 1)
# is the scheduling source.
BAR_FIGHT = {
    "countdown": 90,
    "reward": {"gold": 500, "exp": 150},
}
