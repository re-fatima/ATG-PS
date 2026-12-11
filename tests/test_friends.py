"""Friends & social system: apply/approve/refuse, search by name, random
online list, friend/enemy useinfo refresh.

These tests drive the REAL client request shapes (SprotoType.add_friend,
approve_resverve_friend, search_online_character_by_name,
req_random_online_character_list, request_update_friend_useinfo) and assert
the server's responses/pushes decode with the client's wire kinds.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)

FRIEND_SCHEMA = {0: "i", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i", 6: "i",
                 8: "i", 9: "i", 10: "s", 11: "i"}


def _friend(body_entry):
    return sproto.decode_typed(sproto.as_bytes(body_entry), FRIEND_SCHEMA)


async def _both_in_world(game_port, srv, a_name, b_name):
    a, a_id = await login_and_pick(game_port, a_name)
    b, b_id = await login_and_pick(game_port, b_name,
                                   account=fresh_account(srv))
    await a.drain(0.3)
    return a, a_id, b, b_id


@pytest.mark.asyncio
async def test_friend_apply_approve_flow(server):
    """A adds B -> A gets a confirmed ret_add_friend push (friendType 3), B
    gets an apply notice (friendType 2); B approves -> both get confirmed
    syn_friend_info pushes."""
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "ApplyA", "ApplyB")

    # no client SetResponse on add_friend: the reply is a PUSH
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    push = await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    assert push is not None
    fr = _friend(push.body[0])
    assert fr[1] == b_id and fr[2] == "ApplyB" and fr[8] == 3
    # the friendship is recorded both ways: A's view confirmed, B's PENDING
    assert {f["friend_id"] for f in srv.db.list_friends(a_id)} == {b_id}
    assert {f["friend_id"] for f in srv.db.list_friends(b_id)} == {a_id}
    assert srv.db.list_friends(a_id)[0]["status"] == 1
    assert srv.db.list_friends(b_id)[0]["status"] == 0

    # B receives the apply notice with friendType 2 (lands in the apply dic)
    push = await b.next_push(P.NOTICE_ADD_FRIEND, timeout=1.5)
    assert push is not None
    nf = _friend(push.body[0])
    assert nf[1] == a_id and nf[2] == "ApplyA" and nf[8] == 2

    # B's OWN friend-list refresh still shows A as a PENDING apply (type 2),
    # so the refresh cannot wipe the apply dic / sneak A in as confirmed
    await b.send_request(P.REQUEST_UPDATE_FRIEND_USEINFO, {0: 0, 1: 0})
    push = await b.next_push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO, timeout=1.5)
    assert push is not None and push.body[1] == 0
    entries = decode_object_array(push.body[0])
    assert len(entries) == 1 and _friend(entries[0])[8] == 2

    # B approves -> confirmed friend entries are pushed to both sides
    await b.send_request(P.APPROVE_RESVERVE_FRIEND, {0: a_id, 1: 1})
    push_b = await b.next_push(P.SYN_FRIEND_INFO, timeout=1.5)
    assert push_b is not None and _friend(push_b.body[0])[8] == 3
    push_a = await a.next_push(P.SYN_FRIEND_INFO, timeout=1.5)
    assert push_a is not None and _friend(push_a.body[0])[8] == 3
    assert srv.db.list_friends(b_id)[0]["status"] == 1

    # re-approving stays idempotent (friendship persists; await the push so
    # the handler has committed before we read the DB)
    await b.send_request(P.APPROVE_RESVERVE_FRIEND, {0: a_id, 1: 1})
    await b.next_push(P.SYN_FRIEND_INFO, timeout=1.5)
    assert {f["friend_id"] for f in srv.db.list_friends(b_id)} == {a_id}
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_friend_refuse_removes_optimistic_friendship(server):
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "RefuseA", "RefuseB")
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    await b.next_push(P.NOTICE_ADD_FRIEND, timeout=1.5)

    await b.send_request(P.APPROVE_RESVERVE_FRIEND, {0: a_id, 1: 0})
    # the requester is told the friendship was dropped (await the push so the
    # server handler has committed before we read the DB)
    push = await a.next_push(P.BE_DELETED_FRIEND, timeout=1.5)
    assert push is not None and push.body[0] == b_id
    # the optimistic friendship is gone both ways
    assert srv.db.list_friends(a_id) == []
    assert srv.db.list_friends(b_id) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_search_online_character_by_name(server):
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "SearchA", "SearchB")

    await a.send_request(P.SEARCH_ONLINE_CHARACTER_BY_NAME, {0: "SearchB"})
    push = await a.next_push(P.RET_SEARCH_ONLINE_CHARACTER_BY_NAME, timeout=1.5)
    assert push is not None
    entries = decode_object_array(push.body[0])
    assert len(entries) == 1
    fr = _friend(entries[0])
    assert fr[1] == b_id and fr[2] == "SearchB"

    # unknown names and the requester themselves return an empty list
    await a.send_request(P.SEARCH_ONLINE_CHARACTER_BY_NAME, {0: "NobodyHere"})
    push = await a.next_push(P.RET_SEARCH_ONLINE_CHARACTER_BY_NAME, timeout=1.5)
    assert push is not None and decode_object_array(push.body[0]) == []
    await a.send_request(P.SEARCH_ONLINE_CHARACTER_BY_NAME, {0: "SearchA"})
    push = await a.next_push(P.RET_SEARCH_ONLINE_CHARACTER_BY_NAME, timeout=1.5)
    assert push is not None and decode_object_array(push.body[0]) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_req_random_online_character_list(server):
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "RandomA", "RandomB")

    # B adds A as a friend first, so A is excluded from A's random list
    await b.send_request(P.ADD_FRIEND, {0: a_id})
    await b.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    await a.next_push(P.NOTICE_ADD_FRIEND, timeout=1.5)

    await a.send_request(P.REQ_RANDOM_ONLINE_CHARACTER_LIST, {0: 0})
    push = await a.next_push(P.RET_RANDOM_ONLINE_CHARACTER_LIST, timeout=1.5)
    assert push is not None
    entries = decode_object_array(push.body[0])
    ids = [_friend(e)[1] for e in entries]
    assert a_id not in ids and b_id not in ids
    for e in entries:
        fr = _friend(e)
        assert fr[8] == 0 and fr[2]
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_request_update_friend_useinfo(server):
    """type 0 returns the friend list, type 1 the enemy list; both arrive as a
    ret_request_update_friend_useinfo PUSH with a map<long, friend_info>
    carrying the friendType on each entry."""
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "UseInfoA", "UseInfoB")
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    await b.next_push(P.NOTICE_ADD_FRIEND, timeout=1.5)
    await b.send_request(P.APPROVE_RESVERVE_FRIEND, {0: a_id, 1: 1})
    await a.next_push(P.SYN_FRIEND_INFO, timeout=1.5)

    await a.send_request(P.REQUEST_UPDATE_FRIEND_USEINFO, {0: 0, 1: 0})
    push = await a.next_push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO, timeout=1.5)
    assert push is not None
    assert push.body[1] == 0
    entries = decode_object_array(push.body[0])
    assert len(entries) == 1
    fr = _friend(entries[0])
    assert fr[1] == b_id and fr[8] == 3

    # enemy list (type 1) is currently empty but still acknowledges the type
    await a.send_request(P.REQUEST_UPDATE_FRIEND_USEINFO, {0: 0, 1: 1})
    push = await a.next_push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO, timeout=1.5)
    assert push is not None and push.body[1] == 1
    assert decode_object_array(push.body[0]) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_add_friend_self_and_missing_rejected(server):
    """Self- and missing-target adds are silently ignored (no ret_add_friend
    push), so the client's optimistic UI removal is the only side effect."""
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "SelfA", "SelfB")
    try:
        await a.send_request(P.ADD_FRIEND, {0: a_id})
        await a.send_request(P.ADD_FRIEND, {0: 999999})
        await asyncio.sleep(0.3)
        assert srv.db.list_friends(a_id) == []
        # no ret_add_friend push was produced for the rejected adds
        push = await a.next_push(P.RET_ADD_FRIEND, timeout=0.4)
        assert push is None
    finally:
        await a.close()
        await b.close()


@pytest.mark.asyncio
async def test_enemy_add_list_delete(server):
    """add_friend type=1 adds an ENEMY (no friendship rows): the ret_add_friend
    push carries friendType 6 with the client-side friendId<->timeInfo SWAP
    wire shape (timeInfo = the other player's id, friendId = stored time_info),
    the enemy list (useinfo type 1) echoes it, and del_friend type=1 removes
    it with ret_del_friend carrying the removed enemy's id."""
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "EnemyA", "EnemyB")

    # add enemy (popup "Add Enemy" / rebirth "Add Foe": add_friend type=1)
    await a.send_request(P.ADD_FRIEND, {0: b_id, 1: 1})
    push = await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    assert push is not None
    fr = _friend(push.body[0])
    assert fr[8] == 6                    # enemy marker
    assert fr[7] == b_id                 # swap source: timeInfo = other's id
    # no FRIENDSHIP rows were created, but the enemy row landed
    assert srv.db.list_friends(a_id) == []
    enemies = srv.db.list_enemies(a_id)
    assert len(enemies) == 1 and enemies[0]["enemy_id"] == b_id

    # wait until the ret_add_friend push settles, then check the lists
    await a.drain(0.2)
    await a.send_request(P.REQUEST_UPDATE_FRIEND_USEINFO, {0: 0, 1: 0})
    push = await a.next_push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO, timeout=1.5)
    assert push is not None and push.body[1] == 0
    assert decode_object_array(push.body[0]) == []   # b is NOT a friend

    await a.send_request(P.REQUEST_UPDATE_FRIEND_USEINFO, {0: 0, 1: 1})
    push = await a.next_push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO, timeout=1.5)
    assert push is not None and push.body[1] == 1
    entries = decode_object_array(push.body[0])
    assert len(entries) == 1
    fr = _friend(entries[0])
    assert fr[8] == 6 and fr[7] == b_id

    # delete enemy (del_friend type=1): one-way, ret_del_friend -> requester
    await a.send_request(P.DEL_FRIEND, {0: b_id, 1: 1})
    push = await a.next_push(P.RET_DEL_FRIEND, timeout=1.5)
    assert push is not None and push.body[0] == b_id
    assert srv.db.list_enemies(a_id) == []
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_del_friend_push_removed_id(server):
    """del_friend (type 0) pushes ret_del_friend with the REMOVED friend's id
    (the client's RemoveFriend(characterId) drops them from the local list),
    and be_deleted_friend to the target carries the deleter's id."""
    srv, gate_port, game_port = server
    a, a_id, b, b_id = await _both_in_world(game_port, srv, "DelA", "DelB")
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    await b.next_push(P.NOTICE_ADD_FRIEND, timeout=1.5)

    await a.send_request(P.DEL_FRIEND, {0: b_id})
    push = await a.next_push(P.RET_DEL_FRIEND, timeout=1.5)
    assert push is not None and push.body[0] == b_id   # the removed friend
    bp = await b.next_push(P.BE_DELETED_FRIEND, timeout=1.5)
    assert bp is not None and bp.body[0] == a_id       # the deleter
    assert srv.db.list_friends(a_id) == []
    assert srv.db.list_friends(b_id) == []
    await a.close()
    await b.close()