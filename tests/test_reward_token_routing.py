"""Reward-token routing regressions.

The real reward tables encode progress payouts as ItemData rows that are NOT
bag items: 2001 = character EXP, 2002 = honor/title exp, 1001/1002/1003 =
cash/ingot/diamond. Straight add_item grants used to drag the EXP token into
the backpack (and double-grant it via the exp key) for:

- ShowRewardData-derived copy rewards (copies 101/1201/223-229: items carry
  the 2001 EXP line), routed by `_grant_copy_reward`.
- exp/honor course boxes (搏击训练课 5011 / 居民的感谢信 5021), which
  `GD.box_reward` used to return inside `items` alongside the exp/honor key.

These tests pin that tokens land on balances/progress — never on a bag row.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick, decode_object_array
from tests.test_pvp_dungeons import _server_session


def _box_items(resp):
    return {(x[0], x[1]) for x in
            (sproto.decode_typed(e, {0: "s", 1: "i", 3: "i"})
             for e in decode_object_array(resp.body[0]))}


@pytest.mark.asyncio
async def test_exp_course_box_grants_exp_not_bag(server):
    """搏击训练课 (5011): 5K EXP lands on character exp; item 2001 never
    enters the backpack."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TokenBox")
    srv.db.add_item(char_id, 5011, 1)
    idx = srv.db.get_item_index(char_id, 5011)
    before = srv.db.get_character(char_id)

    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    assert _box_items(resp) == {("2001", 5000)}   # win panel still shows EXP

    after = srv.db.get_character(char_id)
    if after["level"] == before["level"]:
        assert after["exp"] - before["exp"] == 5000
    assert srv.db.get_item_count(char_id, 5011) == 0
    assert srv.db.get_item_count(char_id, 2001) == 0, \
        "EXP token must not become a bag item"
    await c.close()


@pytest.mark.asyncio
async def test_honor_cert_box_grants_honor_not_bag(server):
    """居民的感谢信 (5021): 250 honor banks as title exp; item 2002 never
    enters the backpack."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TokenHonor")
    srv.db.add_item(char_id, 5021, 1)
    idx = srv.db.get_item_index(char_id, 5021)
    t = srv.db.get_title(char_id)

    resp = await c.push_rpc(P.OPEN_ITEM_PACKAGE, {0: idx, 2: 1},
                            P.RET_OPEN_ITEM_PACKAGE)
    assert resp is not None
    assert _box_items(resp) == {("2002", 250)}
    t2 = srv.db.get_title(char_id)
    assert (t2["level"], t2["exp"]) == (t["level"], t["exp"] + 250)
    assert srv.db.get_item_count(char_id, 2002) == 0
    await c.close()


@pytest.mark.asyncio
async def test_box_reward_never_exposes_token_ids(server):
    """GD.box_reward must return exp/honor in their dedicated keys, never as
    `items` entries that would bag the 200x token."""
    for item_id, key, amount in ((5011, "exp", 5000), (5013, "exp", 60000),
                                 (5021, "honor", 250), (5023, "honor", 3000)):
        reward = GD.box_reward(item_id)
        assert reward is not None
        assert reward["items"] == []
        assert reward[key] == amount


@pytest.mark.asyncio
async def test_copy_reward_routes_exp_token_to_exp(server):
    """_grant_copy_reward must send a ShowRewardData-style `items` line
    {2001: N} to character EXP instead of the backpack (covers copies
    101/1201/223-229 whose rewards carry the 2001 EXP row)."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TokenCopy")

    # sanity: a real copy's reward really does carry the 2001 EXP token
    rw = economy.COPY_SCENES[223]["reward"]
    assert rw["items"].get(2001) in (1, 2)

    sess = _server_session(srv, char_id)
    assert sess is not None

    before = srv.db.get_character(char_id)
    gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
    exp_before = before["exp"]

    reward = {"items": {2001: 5000, 9001: 2}, "gold": 100, "diamond": 0}
    await srv.handlers._grant_copy_reward(sess, reward)

    after = srv.db.get_character(char_id)
    if after["level"] == before["level"]:
        assert after["exp"] - exp_before == 5000
    assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
        gold_before + 100
    assert srv.db.get_item_count(char_id, 2001) == 0, \
        "EXP token must not be bagged by the copy reward"
    assert srv.db.get_item_count(char_id, 9001) == 2   # real item granted
    await c.close()