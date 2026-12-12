"""Leaderboard (request_top_rank_list 191 -> ret_top_rank_list 598).

PlayerRankInfoRootLogic.OnClickRankType sends sortType and waits on 191;
the reply carries an object array of sort_item {id, score, name,
profession} plus the echo'd sortType, which ModelRankRootLogic renders as
the rank rows. Every board the client exposes is served from real state:
FIGHT (combat value), LEVEL (character level), GUILD (members),
LADDER (rank-pvp score), TOWER (cleared floors), CAR (best chase time),
SEX (mini-game score); players with no record drop off the board.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick

SORT_ITEM_SCHEMA = {0: "i", 1: "i", 2: "s", 3: "i", 4: "s"}


def _items(resp):
    out = []
    for blob in resp.body[0]:
        out.append(sproto.decode_typed(sproto.as_bytes(blob), SORT_ITEM_SCHEMA))
    return out


@pytest.mark.asyncio
async def test_top_rank_list_level_and_fight(server):
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "RankListA")
    b, b_id = await login_and_pick(game_port, "RankListB",
                                   account=fresh_account(srv))

    # LEVEL board includes every character (id + name + profession pieces)
    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 2})
    assert resp.body[1] == 2
    ids = {it[0]: it for it in _items(resp)}
    assert a_id in ids and b_id in ids
    assert ids[a_id][2] == "RankListA" and ids[b_id][2] == "RankListB"

    # FIGHT board sorts by combat value (stored power after login)
    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 1})
    assert resp.body[1] == 1
    items = _items(resp)
    ids_in_order = [it[0] for it in items]
    assert a_id in ids_in_order and b_id in ids_in_order
    scores = [it[1] for it in items]
    assert scores == sorted(scores, reverse=True)

    # a board with no players ranked yet (LADDER) is empty but well-formed
    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 3})
    assert resp.body[1] == 3
    assert resp.body[0] == []


@pytest.mark.asyncio
async def test_top_rank_list_ladder_tower_car(server):
    """LADDER/TOWER/CAR boards fetch real per-character progress.

    RANK_TYPE values (analysis/RANK_TYPE.cs): 3 LADDER (rank-pvp score desc),
    5 TOWER (cleared floors desc), 7 CAR (best chase time asc). Each board
    drops players with no record and keeps the client's sort_item shape.
    """
    srv, _gate, game_port = server
    a, a_id = await login_and_pick(game_port, "LTC_A")
    b, b_id = await login_and_pick(game_port, "LTC_B",
                                   account=fresh_account(srv))
    db = srv.db
    db.set_progress(a_id, "pvp_score", 900)
    db.set_progress(b_id, "pvp_score", 1200)
    db.set_progress(a_id, "tower_floor", 3)
    db.set_progress(b_id, "tower_floor", 7)
    db.set_progress(a_id, "car_chase_best", 55)   # centiseconds
    db.set_progress(b_id, "car_chase_best", 48)

    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 3})   # LADDER desc
    items = _items(resp)
    ids = [it[0] for it in items]
    assert ids[0] == b_id and ids[1] == a_id
    assert [it[1] for it in items] == [1200, 900]
    assert {it[0]: it[2] for it in items} == {a_id: "LTC_A", b_id: "LTC_B"}

    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 5})   # TOWER desc
    items = _items(resp)
    assert [it[0] for it in items] == [b_id, a_id]
    assert [it[1] for it in items] == [7, 3]

    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 7})   # CAR asc by time
    items = _items(resp)
    assert [it[0] for it in items] == [b_id, a_id]
    assert [it[1] for it in items] == [48, 55]

    await a.close()
    await b.close()