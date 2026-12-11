"""Leaderboard (request_top_rank_list 191 -> ret_top_rank_list 598).

PlayerRankInfoRootLogic.OnClickRankType sends sortType and waits on 191;
the reply carries an object array of sort_item {id, score, name,
profession} plus the echo'd sortType, which ModelRankRootLogic renders as
the rank rows. Boards with server-side data (FIGHT/LEVEL/GUILD) are served
from real state; boards we don't track come back empty.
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

    # a board we don't track (LADDER) is empty but still well-formed
    resp = await a.rpc(P.REQUEST_TOP_RANK_LIST, {0: 3})
    assert resp.body[1] == 3
    assert resp.body[0] == []

    await a.close()
    await b.close()