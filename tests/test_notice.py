"""Server announcement (notice/529) wire tests.

The v1.19 client registers `notice` via NetReceiver and its handler feeds
`request.notice` into NoticeLogic.AddNotifyData(notice, repeate) — the same
scrolling-announcement UI used for unlock-level prompts. The server pushes
{notice(0): string, repeate(1): bool}.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import protocol as P

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import fresh_account, login_and_pick


def test_notice_frame_roundtrips_client_request_shape():
    # wire frame = header object (push type) + notice.request body object;
    # parse_frame consumes exactly the header and decodes the body with the
    # server's response spec {notice(0)=s, repeate(1)=b}
    payload = (P._enc.encode_object({0: P.NOTICE})
               + P._enc.encode_object({0: "event", 1: True}))
    msg = P.parse_frame(payload, response=True)
    assert msg.type == P.NOTICE
    assert msg.session is None
    assert msg.body[0] == "event"
    assert msg.body[1] is True


@pytest.mark.asyncio
async def test_broadcast_notice_reaches_online_player(server):
    srv, _gate, game_port = server
    try:
        account = fresh_account(srv)
        c, char_id = await login_and_pick(
            game_port, "Noticed", account=account)
        srv.world.broadcast_notice("welcome to the revival", repeate=True)
        frame = await c.next_push(P.NOTICE)
        assert frame.body[0] == "welcome to the revival"
        assert frame.body[1] is True
        assert srv.db.get_character(char_id) is not None
    finally:
        await c.close()