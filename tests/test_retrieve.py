"""Daily retrieve (找回) welfare flow (tags 278 / 279 / 658).

Evidence:
  * RetrieveRootLogic/RetrieveLineLogic (analysis/) open on
    request_retrieve_info(278) and fill the list from the
    ret_request_retrieve_info(658) PUSH — a map of `retrieve_info`
    {ID(0,string) state(1) count(2)} decoded via read_map keyed by each
    element's ID. state 0 = buy buttons enabled, 1 = row hidden (below
    UnlockLevel), 2 = "retrieved today" complete flag.
  * OnClickNormalBtn/OnClickPerfectBtn send request_retrieve(279)
    {ID(0,string), Type(1)=PriceType1/2 = GameDefine.MONEY_TYPE (1 gold /
    2 diamond)} and open a wait box; the wait box closes on the FOLLOW-UP
    658 push (there is no request_retrieve.response class). Price =
    PriceCost + AddCost * count  capped at MaxCost (RetrieveLineLogic).
  * The reward is the row's ShowRewardID DorpKeyDic key resolved per player
    level through AdaptData into a ShowRewardData id (DataManager.
    GetAdaptDataByID(level).DorpKeyDic[ShowRewardID]).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import game_data as GD
from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401 (pytest fixture)
from tests.test_accounts import create_character, register_and_login  # noqa
from tests.test_economy import login_and_pick  # noqa: F401

RETRIEVE_INFO_SPEC = {0: "s", 1: "i", 2: "i"}
ITEM_TIPS_SPEC = {0: "s", 1: "i"}


def _retrieve_rows(frame):
    return [sproto.decode_typed(blob, RETRIEVE_INFO_SPEC)
            for blob in frame.body[0]]


def _split_elems(data: bytes) -> list:
    """Split a raw object-array elements stream (u32 len + object, no total)."""
    import struct
    out, i = [], 0
    while i < len(data):
        n = struct.unpack_from("<I", data, i)[0]
        i += 4
        out.append(data[i:i + n])
        i += n
    return out


def _tip_items(frame):
    blobs = frame.body[0]
    if isinstance(blobs, (bytes, bytearray)):
        return [sproto.decode_typed(blob, ITEM_TIPS_SPEC)
                for blob in _split_elems(sproto.as_bytes(blobs))]
    return [sproto.decode_typed(b, ITEM_TIPS_SPEC) for b in blobs]


async def _open_retrieve(c, char_id):
    # request_retrieve_info is one-way: the reply IS the 658 push
    frame = await c.rpc(P.REQUEST_RETRIEVE_INFO, {})
    assert frame is not None, "server must push ret_request_retrieve_info"
    return _retrieve_rows(frame)


@pytest.mark.asyncio
async def test_retrieve_info_states_follow_level(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "Retriever")
        # the server seeds new characters at level 80; drop it to exercise
        # the UnlockLevel gating (every retrieve row unlocks 4..26)
        srv.db._conn.execute(
            "UPDATE characters SET level = 1, exp = 0 WHERE id = ?",
            (char_id,))
        srv.db._conn.commit()

        rows = await _open_retrieve(c, char_id)
        assert [d[0] for d in rows] == [str(i) for i in range(1, 11)]
        # level 1 is below every UnlockLevel -> every row hidden
        assert all(d[1] == 1 for d in rows)

        srv.db.add_exp(char_id, 500_000)   # lvl 13 real curve (> row 1, < row 3)
        rows = await _open_retrieve(c, char_id)
        by_id = {d[0]: d[1] for d in rows}
        assert by_id["1"] == 0                   # unlock 11 -> available
        assert by_id["2"] == 0                   # unlock 6 -> available
        assert by_id["3"] == 1                   # unlock 19 -> hidden
        assert by_id["6"] == 1                   # unlock 26 -> hidden
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_normal_retrieve_charges_and_grants(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "DailyRetry")
        srv.db.add_exp(char_id, 2_000_000)       # past every row's gate
        assert srv.db.get_character(char_id)["level"] > 26

        rows = await _open_retrieve(c, char_id)
        assert all(d[1] == 0 for d in rows), "all rows available high level"

        ingot0 = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)
        gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        exp0 = srv.db.get_character(char_id)["exp"]
        level = srv.db.get_character(char_id)["level"]
        r = GD.retrieve_row(1)
        rewards = GD.retrieve_items(level, r)
        reward_count = {iid: cnt for iid, cnt in rewards}
        item0 = srv.db.get_item_count(char_id, 5026)

        srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 100)
        resp = await c.rpc(P.REQUEST_RETRIEVE, {0: "1", 1: 1})  # normal/gold
        assert resp is not None
        # cost = PriceCost2 (10 ingot); granted state flip + reward tip push
        frame = await c.next_push(P.RET_REQUEST_RETRIEVE_INFO)
        assert frame is not None
        by_id = {d[0]: d[1] for d in _retrieve_rows(frame)}
        assert by_id["1"] == 2, "claimed row must show the complete flag"
        assert by_id["2"] == 0, "other rows stay available"

        assert srv.db.get_currency(char_id, economy.CURRENCY_INGOT) == \
            ingot0 + 100 - 10
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == \
            gold0 + reward_count.get(1001, 0)
        assert srv.db.get_item_count(char_id, 5026) == \
            item0 + reward_count.get(5026, 0)
        # exp reward applied (2001) -> the character gained exp
        assert srv.db.get_character(char_id)["exp"] > exp0
        assert reward_count.get(2001, 0) > 0

        tip = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS)
        assert tip is not None
        items = {d[0]: d[1] for d in _tip_items(tip)}
        for iid, cnt in rewards:
            assert items[str(iid)] == cnt

        # second attempt the same day must be idempotent (no charge, no grant)
        gold_before = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        ingot_before = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)
        await c.rpc(P.REQUEST_RETRIEVE, {0: "1", 1: 1})
        await c.next_push(P.RET_REQUEST_RETRIEVE_INFO)
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == gold_before
        assert srv.db.get_currency(char_id, economy.CURRENCY_INGOT) == \
            ingot_before
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_perfect_retrieve_charges_diamond(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "DiamondRetry")
        srv.db.add_exp(char_id, 2_000_000)
        diamond0 = srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND)
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, 50)

        resp = await c.rpc(P.REQUEST_RETRIEVE, {0: "2", 1: 2})  # perfect/dia
        assert resp is not None
        await c.next_push(P.RET_REQUEST_RETRIEVE_INFO)
        by_id = {d[0]: d[1]
                 for d in (await _open_retrieve(c, char_id))}
        assert by_id["2"] == 2
        # PriceCost1 = 5 diamonds
        assert srv.db.get_currency(char_id, economy.CURRENCY_DIAMOND) == \
            diamond0 + 50 - 5
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_retrieve_insufficient_funds_is_denied(server):
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        char_id = await create_character(c, "PoorRetry")
        srv.db.add_exp(char_id, 2_000_000)
        gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)
        ingot0 = srv.db.get_currency(char_id, economy.CURRENCY_INGOT)

        await c.rpc(P.REQUEST_RETRIEVE, {0: "1", 1: 1})   # 0 ingot on account
        frame = await c.next_push(P.RET_REQUEST_RETRIEVE_INFO)
        by_id = {d[0]: d[1] for d in _retrieve_rows(frame)}
        assert by_id["1"] == 0, "denied row stays available"
        # no rewards, no charge
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) == gold0
        assert srv.db.get_currency(char_id, economy.CURRENCY_INGOT) == ingot0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_retrieve_state_survives_reconnect(server):
    srv, _gate, game_port = server
    c1 = await _connect(game_port)
    try:
        account = await register_and_login(c1, game_port)
        char_id = await create_character(c1, "PersistRetry")
        srv.db.add_exp(char_id, 2_000_000)
        srv.db.add_currency(char_id, economy.CURRENCY_INGOT, 100)
        await c1.rpc(P.REQUEST_RETRIEVE, {0: "1", 1: 1})
        frame = await c1.next_push(P.RET_REQUEST_RETRIEVE_INFO)
        by_id = {d[0]: d[1] for d in _retrieve_rows(frame)}
        assert by_id["1"] == 2
    finally:
        await c1.close()

    c2 = await _connect(game_port)
    try:
        await register_and_login(c2, game_port, account=account)
        frame = await c2.rpc(P.REQUEST_RETRIEVE_INFO, {})
        by_id = {d[0]: d[1] for d in _retrieve_rows(frame)}
        assert by_id["1"] == 2, "claimed state must persist across reconnect"
    finally:
        await c2.close()