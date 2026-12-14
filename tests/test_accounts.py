"""Milestone 8: visitor/multi-account architecture tests.

Verifies that every `visitor` request mints an independent, persistent
account; that accounts are isolated from one another (characters,
inventories, currency, missions); and that a client reconnecting with its
stored id/key (`verfiy`) resumes the SAME account's data instead of getting
a fresh save.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import config
from server import protocol as P
from server import sproto

from tests.test_e2e import CHAR_OVERVIEW_SPEC  # noqa: F401
from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)


async def register_and_login(c, game_port, account=None):
    """(account=None) visitor reg -> else verfiy with given (id,key). Returns
    (account_id_str, key, session_id). Leaves the session logged in."""
    if account is None:
        resp = await c.rpc(P.VISITOR, {})
        account_id = sproto.as_str(resp.body[0])
        key = sproto.as_str(resp.body[1])
    else:
        account_id, key = str(account[0]), account[1]
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    assert resp.body[0] == 0, "verfiy should succeed"
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    return account_id, key, session_id


async def create_character(c, name):
    general = sproto.encode_object({0: name, 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    assert resp.body[1] == 0
    char_overview = sproto.decode_typed(
        sproto.as_bytes(resp.body[0]), CHAR_OVERVIEW_SPEC)
    return char_overview[0]


async def character_list_ids(g):
    resp = await g.rpc(P.CHARACTER_LIST, {})
    # response field 0 is an object array already decoded to a list of raw
    # per-character blobs (no sub-spec is registered on the server side)
    overviews = resp.body[0] or []
    return resp, [sproto.decode_typed(o, CHAR_OVERVIEW_SPEC)[0]
                  for o in overviews]


@pytest.mark.asyncio
async def test_each_visitor_gets_distinct_account(server):
    srv, gate_port, _ = server
    c1 = await _connect(gate_port)
    c2 = await _connect(gate_port)
    try:
        r1 = await c1.rpc(P.VISITOR, {})
        r2 = await c2.rpc(P.VISITOR, {})
        id1, key1 = sproto.as_str(r1.body[0]), sproto.as_str(r1.body[1])
        id2, key2 = sproto.as_str(r2.body[0]), sproto.as_str(r2.body[1])
        assert id1 != id2
        assert key1 != key2
    finally:
        await c1.close()
        await c2.close()


@pytest.mark.asyncio
async def test_stable_visitor_reuses_same_account(server):
    """With STABLE_VISITOR on (the production default) a client that lost its
    save and re-registers must land back on the account holding the most
    characters — never on a brand-new empty save (the "created a gunner,
    relaunched into a boxer" bug)."""
    srv, gate_port, _ = server
    old = config.STABLE_VISITOR
    config.STABLE_VISITOR = True
    try:
        c1 = await _connect(gate_port)
        c2 = await _connect(gate_port)
        try:
            r1 = await c1.rpc(P.VISITOR, {})
            account = (sproto.as_str(r1.body[0]), sproto.as_str(r1.body[1]))
            # first registration has nothing to reuse -> a fresh account
            assert account[0] != "0"

            r2 = await c2.rpc(P.VISITOR, {})
            got = (sproto.as_str(r2.body[0]), sproto.as_str(r2.body[1]))
            assert got == account, "re-registration must reuse the same save"
        finally:
            await c1.close()
            await c2.close()
    finally:
        config.STABLE_VISITOR = old


@pytest.mark.asyncio
async def test_reconnect_with_saved_account_resumes_same_save(server):
    srv, gate_port, game_port = server
    g = await _connect(game_port)
    account_id, key, _ = await register_and_login(g, game_port)
    char_id = await create_character(g, "Resumer")
    await g.close()

    # a fresh connection that presents the saved (id,key) must see the same
    # character list — NOT a brand-new save.
    g2 = await _connect(game_port)
    try:
        _, _, _ = await register_and_login(g2, game_port,
                                           account=(account_id, key))
        resp, ids = await character_list_ids(g2)
        assert resp.body is not None
        assert char_id in ids
    finally:
        await g2.close()


@pytest.mark.asyncio
async def test_account_data_isolation_between_players(server):
    """Two accounts each create a character and gain distinct gold/items;
    neither may observe the other's data through the DB layer."""
    srv, gate_port, game_port = server
    db = srv.db

    acct_a = db.create_account()
    acct_b = db.create_account()
    assert acct_a[0] != acct_b[0]

    char_a = db.create_character(acct_a[0], "IsolAlice",
                                 extra={"data": 1})["id"]
    char_b = db.create_character(acct_b[0], "IsolBob",
                                 extra={"data": 1})["id"]

    # currency isolation (gold = 1, diamond = 2)
    db.add_currency(char_a, 1, 1000)
    db.add_currency(char_b, 1, 7777)
    assert db.get_currency(char_a, 1) == 6000   # default starting gold 5000
    assert db.get_currency(char_b, 1) == 12777
    assert db.get_currency(char_a, 2) == 20     # diamond untouched by Bob
    assert [c["name"] for c in db.list_characters(acct_a[0])] == ["IsolAlice"]
    assert [c["name"] for c in db.list_characters(acct_b[0])] == ["IsolBob"]

    # inventory isolation
    db.add_item(char_a, 40001, 5)      # a gun
    db.add_item(char_b, 40001, 99)
    assert db.get_item_count(char_a, 40001) == 5
    assert db.get_item_count(char_b, 40001) == 99

    db.add_item(char_a, 50002, 1)      # a bullet that only Alice owns
    assert db.get_item_count(char_b, 50002) == 0

    # mission isolation
    assert db.accept_mission(char_a, 3001)
    assert db.accept_mission(char_a, 3002)
    assert len(db.list_missions(char_a)) == 2
    assert len(db.list_missions(char_b)) == 0

    # account rows remain distinct
    assert db.verify_account(*acct_a) is not None
    assert db.verify_account(*acct_b) is not None
    assert db.verify_account(acct_a[0], acct_b[1]) is None  # wrong key


@pytest.mark.asyncio
async def test_full_login_isolation_then_verify(server):
    """End-to-end over the wire: two visitor accounts create different-named
    characters with no cross-account leaks in character_list."""
    srv, gate_port, game_port = server
    g1 = await _connect(game_port)
    g2 = await _connect(game_port)
    try:
        ida, _, _ = await register_and_login(g1, game_port)
        c1 = await create_character(g1, "GateAlpha")
        idb, _, _ = await register_and_login(g2, game_port)
        c2 = await create_character(g2, "GateBeta")
    finally:
        await g1.close()
        await g2.close()

    # both characters exist, each owned by a different account
    char_a = srv.db.get_character(c1)
    char_b = srv.db.get_character(c2)
    assert char_a["name"] == "GateAlpha"
    assert char_b["name"] == "GateBeta"
    chars_of_a = [c["id"] for c in srv.db.list_characters(int(ida))]
    chars_of_b = [c["id"] for c in srv.db.list_characters(int(idb))]
    assert chars_of_a == [c1]
    assert chars_of_b == [c2]
    assert chars_of_a != chars_of_b


@pytest.mark.asyncio
async def test_character_create_makes_a_real_second_character(server):
    """ChooseRoleRootLogic's empty-slot "create" button calls character_create
    expecting a NEW character (the client lists all of them via
    character_list). The server must mint it instead of echoing the current
    one back — that is the reported "create new one still opens the old one"
    bug. Recreating with the SAME name is the idempotent relaunch path and
    keeps returning the existing character."""
    srv, _gate, game_port = server
    c = await _connect(game_port)
    try:
        await register_and_login(c, game_port)
        c1 = await create_character(c, "FirstBorn")

        general = sproto.encode_object({0: "SecondBorn", 2: 0})
        resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
        assert resp.body[1] == 0
        c2 = sproto.decode_typed(
            sproto.as_bytes(resp.body[0]),
            {0: "i", 1: "o", 2: "o", 3: "o", 4: "i", 5: "i"})[0]
        assert c2 != c1

        # character_list now returns BOTH characters
        resp = await c.rpc(P.CHARACTER_LIST, {})
        ids = set()
        for o in resp.body[0] or []:
            ids.add(sproto.decode_typed(o, CHAR_OVERVIEW_SPEC)[0])
        assert {c1, c2} <= ids

        # same-name create is idempotent: returns the existing character
        general = sproto.encode_object({0: "FirstBorn", 2: 0})
        resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
        assert sproto.decode_typed(
            sproto.as_bytes(resp.body[0]),
            {0: "i", 1: "o", 2: "o", 3: "o", 4: "i", 5: "i"})[0] == c1
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_login_max_count_caps_concurrent_logins(server):
    """A MAX_ONLINE=1 gate rejects a second concurrent login with the
    client's login_max_count(578) push (empty body -> '#{200063}'
    too-many-players notice) and never completes the login."""
    srv, _gate_port, game_port = server
    old = config.MAX_ONLINE
    config.MAX_ONLINE = 1
    g1 = await _connect(game_port)
    try:
        # first connection: exactly at capacity -> login allowed
        account_id, key, _ = await register_and_login(g1, game_port)
        assert srv.online_count() == 1

        g2 = await _connect(game_port)
        try:
            assert srv.online_count() == 2
            # hand-register the second device then send a raw login frame;
            # the rejected login never gets a response, only the push.
            await g2.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
            await g2.send_request(P.LOGIN, {0: 1, 1: account_id, 2: 0,
                                            3: "1.012.017", 4: "Unity4.7",
                                            5: 1, 6: 12345})
            push = await g2.next_push(P.LOGIN_MAX_COUNT, timeout=3.0)
            assert push is not None
            assert push.type == P.LOGIN_MAX_COUNT
            assert push.body == {}
            # the session is dropped, so no login response ever arrives
            with pytest.raises(Exception):
                await g2.recv_response(timeout=2.0)
        finally:
            await g2.close()
    finally:
        config.MAX_ONLINE = old
        await g1.close()