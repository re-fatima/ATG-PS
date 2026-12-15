"""Consign auction house (M14): consign_sale_item / consign_cancel_sale /
consign_ask_my_items / consign_ask_items_info / consign_buy_item and the
ret_consign_* pushes (593-597) they drive.

Wire facts (from analysis/Consign*.cs + NetReceiver.cs):
- consign_item object fields: id(0), characterId(1), itemId(2 STRING),
  quality(3), stack(4), price(5), time(6), startTime(7).
- ret_consign_ask_my_items / ret_consign_ask_items_info field 0 is a
  map<listingId, consign_item> (consecutive objects keyed by each item's id).
- Selling lists an item stack for a flat CASH commission (commisions =
  [1000, 1500, 2000] by selectTime); buying costs DIAMOND * count and the
  seller is credited the proceeds."""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)

CONSIGN_ITEM_SPEC = {0: "i", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i",
                     6: "i", 7: "i"}
ITEM_ID = 9001       # 紧急止血药 (a REAL ItemData row the client can render)
CONSIGN_TYPE = 0     # client GameDefine.ITEM_TYPE consumed by the sell UI


def _stack_index(srv, char_id, item_id):
    rows = srv.db.list_items(char_id)
    hit = [r["id"] for r in rows if r["item_id"] == item_id]
    assert hit, "item %s not in backpack" % item_id
    return hit[0]


async def _give_money(srv, char_id, cash=0, diamond=0):
    if cash:
        srv.db.add_currency(char_id, economy.CURRENCY_CASH, cash)
    if diamond:
        srv.db.add_currency(char_id, economy.CURRENCY_DIAMOND, diamond)


async def _close(clients):
    for c in clients:
        if c is not None:
            try:
                await c.close()
            except Exception:
                pass


@pytest.mark.asyncio
async def test_consign_sale_removes_stack_pays_commission(server):
    """consign_sale_item takes the item out of the backpack, charges the
    CASH commission and returns the remaining element via the ret push."""
    srv, _gate, game_port = server
    seller = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CSell")
        srv.db.add_item(seller_id, ITEM_ID, 20)
        await _give_money(srv, seller_id, cash=5000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        START_CASH = 5000   # characters table gold DEFAULT
        assert srv.db.get_currency(seller_id, economy.CURRENCY_CASH) == \
            START_CASH + 5000

        resp = await seller.rpc(P.CONSIGN_SALE_ITEM,
                                {0: idx, 1: 5, 2: 60, 3: 1, 4: CONSIGN_TYPE})
        assert resp.body == {}
        ret = await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        assert ret is not None and ret.body[0] == idx
        assert ret.body[1] == 0                      # success
        assert ret.body[3] == CONSIGN_TYPE
        # remaining stack rides the same bag element
        left = sproto.decode_typed(sproto.as_bytes(ret.body[2]),
                                   {0: "i", 1: "s", 5: "i"})
        assert left[1] == str(ITEM_ID) and left[5] == 15
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 15
        assert srv.db.get_currency(seller_id, economy.CURRENCY_CASH) == \
            START_CASH + 5000 - 1500   # commisions[1] = 1500 CASH for 24h
        listings = srv.db.list_consign_seller(seller_id)
        assert len(listings) == 1
        assert listings[0]["item_count"] == 5 and listings[0]["price"] == 60
    finally:
        await _close([seller])


@pytest.mark.asyncio
async def test_consign_sell_insufficient_cash_commission(server):
    """A seller without the CASH commission gets success == 3 and the item
    stays in the backpack."""
    srv, _gate, game_port = server
    seller = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CSellNoCash")
        srv.db.add_item(seller_id, ITEM_ID, 3)
        # drain the starting 5000 cash so the CASH commission cannot be paid
        srv.db.add_currency(seller_id, economy.CURRENCY_CASH, -10000)
        idx = _stack_index(srv, seller_id, ITEM_ID)

        resp = await seller.rpc(P.CONSIGN_SALE_ITEM,
                                {0: idx, 1: 1, 2: 60, 3: 1, 4: CONSIGN_TYPE})
        assert resp.body == {}
        ret = await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        assert ret is not None and ret.body[1] == 3
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 3
        assert srv.db.list_consign_seller(seller_id) == []
    finally:
        await _close([seller])


@pytest.mark.asyncio
async def test_consign_ask_my_items_returns_listings(server):
    """consign_ask_my_items pushes the seller's active listings as a
    map<listingId, consign_item>."""
    srv, _gate, game_port = server
    seller = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CMy")
        srv.db.add_item(seller_id, ITEM_ID, 5)
        await _give_money(srv, seller_id, cash=2000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        await seller.rpc(P.CONSIGN_SALE_ITEM,
                         {0: idx, 1: 2, 2: 50, 3: 0, 4: CONSIGN_TYPE})
        await seller.next_push(P.RET_CONSIGN_SALE_ITEM)

        resp = await seller.rpc(P.CONSIGN_ASK_MY_ITEMS)
        assert resp.body == {}
        ret = await seller.next_push(P.RET_CONSIGN_ASK_MY_ITEMS)
        assert ret is not None and ret.body[1] == 0
        items = [sproto.decode_typed(it, CONSIGN_ITEM_SPEC)
                 for it in decode_object_array(ret.body[0])]
        assert len(items) == 1
        assert items[0][2] == str(ITEM_ID)
        assert items[0][1] == seller_id
        assert items[0][4] == 2 and items[0][5] == 50 and items[0][6] == 0
        assert items[0][7] <= int(time.time())
    finally:
        await _close([seller])


@pytest.mark.asyncio
async def test_consign_expired_listing_auto_cancels(server):
    """A listing past its duration is removed at ask_my_items and the item is
    returned to the backpack."""
    srv, _gate, game_port = server
    seller = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CExp")
        srv.db.add_item(seller_id, ITEM_ID, 4)
        await _give_money(srv, seller_id, cash=1000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        await seller.rpc(P.CONSIGN_SALE_ITEM,
                         {0: idx, 1: 4, 2: 10, 3: 0, 4: CONSIGN_TYPE})
        await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        lid = srv.db.list_consign_seller(seller_id)[0]["id"]
        # 12h duration: backdate the listing start so it is long-expired
        srv.db._conn.execute(
            "UPDATE consign SET start_time = ? WHERE id = ?",
            (int(time.time()) - 13 * 3600, lid))
        srv.db._conn.commit()

        resp = await seller.rpc(P.CONSIGN_ASK_MY_ITEMS)
        assert resp.body == {}
        ret = await seller.next_push(P.RET_CONSIGN_ASK_MY_ITEMS)
        assert ret is not None and ret.body[1] == 0
        assert decode_object_array(ret.body[0]) == []   # nothing left on sale
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 4
        assert srv.db.list_consign_seller(seller_id) == []
    finally:
        await _close([seller])


@pytest.mark.asyncio
async def test_consign_market_browse_and_buy(server):
    """ask_items_info + buy_item complete the auction round-trip: the buyer
    pays DIAMOND, receives the stack, and the seller is credited."""
    srv, _gate, game_port = server
    seller = buyer = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CBuyer-s")
        srv.db.add_item(seller_id, ITEM_ID, 10)
        await _give_money(srv, seller_id, cash=1000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        await seller.rpc(P.CONSIGN_SALE_ITEM,
                         {0: idx, 1: 3, 2: 40, 3: 1, 4: CONSIGN_TYPE})
        await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        lid = srv.db.list_consign_seller(seller_id)[0]["id"]

        buyer, buyer_id = await login_and_pick(
            game_port, "CBuyer", account=fresh_account(srv))
        await _give_money(srv, buyer_id, diamond=500)

        resp = await buyer.rpc(P.CONSIGN_ASK_ITEMS_INFO,
                               {0: CONSIGN_TYPE, 1: -1, 2: -1, 3: -1,
                                4: False, 5: 1})
        assert resp.body == {}
        ret = await buyer.next_push(P.RET_CONSIGN_ASK_ITEMS_INFO)
        assert ret is not None and ret.body[1] == 1     # curPage
        assert ret.body[2] == 1                         # maxPage
        assert ret.body[3] == 0                         # success
        items = [sproto.decode_typed(it, CONSIGN_ITEM_SPEC)
                 for it in decode_object_array(ret.body[0])]
        assert any(it[0] == lid and it[2] == str(ITEM_ID) and it[5] == 40
                   for it in items)

        before = srv.db.get_currency(seller_id, economy.CURRENCY_DIAMOND)
        resp = await buyer.rpc(P.CONSIGN_BUY_ITEM, {0: lid, 1: str(ITEM_ID)})
        assert resp.body == {}
        bought = await buyer.next_push(P.RET_CONSIGN_BUY_ITEM)
        assert bought is not None and bought.body[0] == lid
        assert bought.body[1] == 0 and bought.body[2] == str(ITEM_ID)
        assert srv.db.get_item_count(buyer_id, ITEM_ID) == 3
        assert srv.db.get_currency(buyer_id, economy.CURRENCY_DIAMOND) == \
            20 + 500 - 3 * 40   # characters table diamond DEFAULT 20
        assert srv.db.get_currency(seller_id, economy.CURRENCY_DIAMOND) == \
            before + 3 * 40
        assert srv.db.get_consign(lid) is None
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 7
    finally:
        await _close([seller, buyer])


@pytest.mark.asyncio
async def test_consign_cancel_returns_item(server):
    """consign_cancel_sale removes the listing and returns the full stack."""
    srv, _gate, game_port = server
    seller = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CCancel")
        srv.db.add_item(seller_id, ITEM_ID, 6)
        await _give_money(srv, seller_id, cash=1000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        await seller.rpc(P.CONSIGN_SALE_ITEM,
                         {0: idx, 1: 2, 2: 30, 3: 1, 4: CONSIGN_TYPE})
        await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        lid = srv.db.list_consign_seller(seller_id)[0]["id"]
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 4

        resp = await seller.rpc(P.CONSIGN_CANCEL_SALE, {0: lid})
        assert resp.body == {}
        ret = await seller.next_push(P.RET_CONSIGN_CANCEL_SALE)
        assert ret is not None and ret.body[0] == lid and ret.body[1] == 0
        assert srv.db.get_consign(lid) is None
        assert srv.db.get_item_count(seller_id, ITEM_ID) == 6
    finally:
        await _close([seller])


@pytest.mark.asyncio
async def test_consign_buy_failures(server):
    """Buy errors push a non-zero success state and change nothing."""
    srv, _gate, game_port = server
    seller = buyer = None
    try:
        seller, seller_id = await login_and_pick(game_port, "CBuyFail-s")
        srv.db.add_item(seller_id, ITEM_ID, 2)
        await _give_money(srv, seller_id, cash=1000)
        idx = _stack_index(srv, seller_id, ITEM_ID)
        await seller.rpc(P.CONSIGN_SALE_ITEM,
                         {0: idx, 1: 2, 2: 300, 3: 1, 4: CONSIGN_TYPE})
        await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        lid = srv.db.list_consign_seller(seller_id)[0]["id"]

        buyer, _buyer_id = await login_and_pick(
            game_port, "CBuyFail", account=fresh_account(srv))

        # too poor for the DIAMOND price
        resp = await buyer.rpc(P.CONSIGN_BUY_ITEM, {0: lid, 1: str(ITEM_ID)})
        assert resp.body == {}
        ret = await buyer.next_push(P.RET_CONSIGN_BUY_ITEM)
        assert ret is not None and ret.body[1] == 1
        assert srv.db.get_consign(lid) is not None

        # nonexistent listing
        resp = await buyer.rpc(P.CONSIGN_BUY_ITEM,
                               {0: 999999, 1: str(ITEM_ID)})
        assert resp.body == {}
        ret = await buyer.next_push(P.RET_CONSIGN_BUY_ITEM)
        assert ret is not None and ret.body[0] == 999999 and ret.body[1] == 2
    finally:
        await _close([seller, buyer])

@pytest.mark.asyncio
async def test_consign_ask_filters_subtype_profession_and_level(server):
    """Consign tab sub-type and popup filters actually filter the market."""
    srv, _gate, game_port = server
    seller = buyer = None
    try:
        seller, sid = await login_and_pick(game_port, "CFiltS")
        await _give_money(srv, sid, cash=20000)
        # two equipment subtypes + a class-locked weapon + two badges
        for iid in (10002, 10003, 20001, 50001, 50002):
            srv.db.add_item(sid, iid, 1)
        for iid in (10002, 10003, 20001):
            idx = _stack_index(srv, sid, iid)
            resp = await seller.rpc(P.CONSIGN_SALE_ITEM,
                                    {0: idx, 1: 1, 2: 10, 3: 0, 4: 2})
            assert resp.body == {}
            await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
        for iid in (50001, 50002):
            idx = _stack_index(srv, sid, iid)
            resp = await seller.rpc(P.CONSIGN_SALE_ITEM,
                                    {0: idx, 1: 1, 2: 10, 3: 0, 4: 6})
            assert resp.body == {}
            await seller.next_push(P.RET_CONSIGN_SALE_ITEM)

        buyer, _bid = await login_and_pick(game_port, "CFiltB",
                                           account=fresh_account(srv))

        async def ask(body):
            resp = await buyer.rpc(P.CONSIGN_ASK_ITEMS_INFO, body)
            assert resp.body == {}
            ret = await buyer.next_push(P.RET_CONSIGN_ASK_ITEMS_INFO)
            return [sproto.decode_typed(it, CONSIGN_ITEM_SPEC)
                    for it in decode_object_array(ret.body[0])]

        got = await ask({0: 2, 1: 1, 2: -1, 3: -1, 4: False, 5: 1})
        assert [i[2] for i in got] == ["10002"], got
        got = await ask({0: 2, 1: -1, 2: -1, 3: -1, 4: False, 5: 1,
                        6: 0})
        assert [i[2] for i in got] == ["10002", "10003"], got
        got = await ask({0: 6, 1: 0, 2: -1, 3: 1, 4: False, 5: 1})
        assert [i[2] for i in got] == ["50001"], got
        got = await ask({0: 6, 1: 0, 2: -1, 3: 2, 4: False, 5: 1})
        assert [i[2] for i in got] == ["50002"], got
    finally:
        await _close([seller, buyer])
