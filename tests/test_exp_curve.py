"""Pin the level/exp curve to the APK BaseLvData table.

`db.add_exp` must level a character on the REAL per-level `Exp` values the
client's ExpBar uses (`ExpLineRootLogic` divides `CurEXP` by
`DataManager.GetLevelDataByLevel(Level).Exp`), preserve the equipment HP
surplus across level-ups, full-heal, and cap at the table's last row.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import config
from server import db as db_mod
from server import game_data as GD


def _fresh_char(db, name="Exp"):
    row = db.create_character(account_id=999, name=name)
    _id = row["id"]
    db._conn.execute(
        "UPDATE characters SET level = 1, exp = 0 WHERE id = ?", (_id,))
    db._conn.commit()
    return _id


def test_levels_follow_real_baselvdata_curve():
    db = db_mod.Database(tempfile.mktemp(suffix=".db"))
    cid = _fresh_char(db)
    assert db.add_exp(cid, 400) == (2, 0)          # BaseLvData.Exp level 1
    assert db.add_exp(cid, 720) == (3, 0)          # level 2 threshold
    assert db.add_exp(cid, 1500) == (4, 0)         # level 3 threshold
    # cumulative 2620 from level 1 lands on level 4 with 0 left over
    cid2 = _fresh_char(db, "Exp2")
    assert db.add_exp(cid2, 2620) == (4, 0)
    assert db.add_exp(cid2, 100) == (4, 100), "no level-up keeps residual exp"


def test_non_leveling_exp_does_not_touch_hp():
    db = db_mod.Database(tempfile.mktemp(suffix=".db"))
    cid = _fresh_char(db)
    hp = db.get_hp(cid)
    db.add_exp(cid, 10)
    assert db.get_hp(cid) == hp, "sub-threshold exp must not heal/alter hp"


def test_level_up_preserves_gear_surplus_and_heals():
    db = db_mod.Database(tempfile.mktemp(suffix=".db"))
    cid = _fresh_char(db)
    base1 = GD.base_stats(1, 0)["hp"]
    db._conn.execute(
        "UPDATE characters SET max_hp = ?, hp = ? WHERE id = ?",
        (base1 + 500, 100, cid))                   # 500 HP from equipment
    db._conn.commit()
    level, _ = db.add_exp(cid, 100_000)            # up several levels
    new_base = GD.base_stats(level, 0)["hp"]
    hp, max_hp = db.get_hp(cid)
    assert max_hp == new_base + 500, "gear surplus rides the new base"
    assert hp == max_hp, "level-up full-heals"


def test_levels_cap_at_table_max():
    db = db_mod.Database(tempfile.mktemp(suffix=".db"))
    cid = _fresh_char(db)
    level, exp = db.add_exp(cid, 10 ** 12)
    assert level == config.MAX_LEVEL
    assert exp > 0, "residual exp is kept at the cap"