"""Chat protocol + new-item parm tests.

Chat is the first multi-player feature where the server must synthesize a
response (ret_chat carries a List<chat_item>, NOT the request body), persist
channel history and queue private messages for offline delivery
(req_offline_chat -> ret_offline_chat).
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P
from server import sproto

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)


def decode_chat_item(blob):
    """ret_chat chat_item: {0 senderId, 1 senderName, 2 tellId, 3 tellName,
    4 chatInfo, 5 chattype, 6 linktype, 9 profession, 10 level}."""
    return sproto.decode_typed(
        sproto.as_bytes(blob),
        {0: "i", 1: "s", 2: "i", 3: "s", 4: "s", 5: "i", 6: "i",
         9: "i", 10: "i"})


@pytest.mark.asyncio
async def test_world_chat_broadcast(server):
    srv, gate_port, game_port = server
    a, a_id = await login_and_pick(game_port, "ChatA")
    b, b_id = await login_and_pick(game_port, "ChatB",
                                   account=fresh_account(srv))
    await a.drain(0.4)   # b's aoi_add burst

    # WORLD (type 2) costs one loudspeaker item 5026 — the client disables
    # the send button at zero, so without a speaker the server must drop it.
    await a.send_request(P.CHAT, {2: "no speaker", 3: 2, 4: -1})
    try:
        await b.next_push(P.RET_CHAT, timeout=1.0)
        raise AssertionError("world chat without a speaker must be dropped")
    except Exception:
        pass

    from server import economy
    srv.db.add_item(a_id, 5026, 3)
    # chat.request fields: 0 tellId, 1 tellName, 2 chatInfo, 3 chattype,
    #                      4 linktype, 5 intdata, 6 stringdata
    await a.send_request(P.CHAT, {2: "hello world", 3: 2, 4: -1})

    frame = await b.next_push(P.RET_CHAT, timeout=3)
    assert frame is not None
    items = decode_object_array(frame.body[0])
    assert len(items) == 1
    item = decode_chat_item(items[0])
    assert item[1] == "ChatA"            # senderName
    assert item[4] == "hello world"      # chatInfo
    assert item[5] == 2                  # chattype WORLD
    # sender sees its own echo too
    echo = await a.next_push(P.RET_CHAT, timeout=3)
    assert echo is not None
    # one loudspeaker consumed per world message
    assert srv.db.get_item_count(a_id, 5026) == 2
    # and the updated stack rides an update_item push so the sender's
    # ChatUIRootLogic send-count label refreshes
    upd = await a.next_push(P.UPDATE_ITEM, timeout=3)
    assert upd is not None and upd.body[0] == P.CONTAINER_ITEM_BACKPACK

    # world history is persisted and re-served via req_offline_chat
    await b.send_request(P.REQ_OFFLINE_CHAT, {})
    off = await b.next_push(P.RET_OFFLINE_CHAT, timeout=3)
    assert off is not None
    off_items = [decode_chat_item(x) for x in decode_object_array(off.body[0])]
    assert any(it[4] == "hello world" and it[5] == 2 for it in off_items)
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_private_chat_live_and_offline(server):
    srv, gate_port, game_port = server
    b_acct = srv.db.create_account()
    b, b_id = await login_and_pick(game_port, "ChatB2", account=b_acct)
    await b.close()

    a, a_id = await login_and_pick(game_port, "ChatA2",
                                   account=fresh_account(srv))

    # private to the OFFLINE b: queued for delivery
    await a.send_request(P.CHAT, {0: b_id, 2: "offline whisper",
                                  3: 5, 4: -1})

    # reconnect as the SAME character (character_create reuses the account's)
    b2, b2_id = await login_and_pick(game_port, "ChatB2", account=b_acct)
    assert b2_id == b_id
    await b2.drain(0.4)

    # client asks once at init for channel history + offline mail
    await b2.send_request(P.REQ_OFFLINE_CHAT, {})
    off = await b2.next_push(P.RET_OFFLINE_CHAT, timeout=3)
    assert off is not None
    items = [decode_chat_item(x) for x in decode_object_array(off.body[0])]
    whisper = [it for it in items if it[5] == 5]
    assert whisper, "offline private message must be delivered"
    assert whisper[0][4] == "offline whisper"
    assert whisper[0][1] == "ChatA2"
    assert whisper[0][2] == b_id          # tellId = recipient character id

    # live private now that both are online: recipient gets it in real time
    await a.send_request(P.CHAT, {0: b_id, 2: "live whisper",
                                  3: 5, 4: -1})
    live = await b2.next_push(P.RET_CHAT, timeout=3)
    assert live is not None
    items = [decode_chat_item(x) for x in decode_object_array(live.body[0])]
    assert items[0][4] == "live whisper" and items[0][5] == 5
    await a.close()
    await b2.close()


@pytest.mark.asyncio
async def test_change_item_state_clears_new_flag(server):
    srv, gate_port, game_port = server
    c, char_id = await login_and_pick(game_port, "NewFlag")
    await c.drain(0.4)

    # grant a bag item that is flagged NEW (parm[5] == 0)
    srv.db.add_item(char_id, 30101, 1)
    srv.db.set_item_attr(char_id, 30101, parm=[0, 0, 0, 0, 0, 0, 0, 0])
    index = srv.db.get_item_index(char_id, 30101)
    assert index > 0
    assert srv.db.get_item_attr(char_id, 30101)["parm"][5] == 0

    # client marks it viewed: change_item_state {0 indexId, 1 type}
    await c.rpc(P.CHANGE_ITEM_STATE, {0: index, 1: 1})
    assert srv.db.get_item_attr(char_id, 30101)["parm"][5] == 1
    await c.close()


@pytest.mark.asyncio
async def test_gameitem_parm_encoded_viewed(server):
    # gameitem.parm (field 7) defaults to viewed: parm[5] == 1 so items
    # re-sent through update_item / backpack sync don't show the "New" badge.
    blob = P.encode_item_stack(30101, 1, 7)
    item = sproto.decode_typed(blob, {7: "ia"})
    assert item[7][5] == 1

    blob2 = P.encode_gameitem(10000 + 2, 30101)
    item2 = sproto.decode_typed(blob2, {7: "ia"})
    assert item2[7][5] == 1