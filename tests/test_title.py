"""Title (声望/fame) promotion tests.

Client flow (JSShengWangLogic / ret_title_req_level_up_handler):
  attribute_other.title_level(4)/title_exp(5) hold the 声望 state; the
  promote button sends title_req_level_up(156) with an EMPTY body and the
  server replies ret_title_req_level_up(569) {title_level(0), title_exp(1)}
  which the handler writes back into CurTitleLevel/CurTitleExp.

  TitleData.csv isn't in the shipped Data.bundle, so the EXP ladder is a
  documented reconstruction in economy.TITLE_LADDER.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import login_and_pick


@pytest.mark.asyncio
async def test_title_promote_and_persist(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "Titler")

    need0 = economy.TITLE_LADDER[0]
    assert economy.title_exp_for_level(0) == need0

    # short on honor: ack without a ret push (no fake promotion)
    srv.db.set_title(char_id, 0, need0 - 50)
    resp = await c.rpc(P.TITLE_REQ_LEVEL_UP, {})
    assert resp.body == {}
    assert await c.next_push(P.RET_TITLE_REQ_LEVEL_UP, timeout=0.2) is None
    assert srv.db.get_title(char_id) == {"level": 0, "exp": need0 - 50}

    # enough honor: level 0 -> 1 consumes the full first threshold; the
    # client reads the pushed ret_title_req_level_up frame
    srv.db.set_title(char_id, 0, need0)
    await c.rpc(P.TITLE_REQ_LEVEL_UP, {})
    pushed = await c.next_push(P.RET_TITLE_REQ_LEVEL_UP, timeout=2.0)
    assert pushed is not None
    assert pushed.body[0] == 1 and pushed.body[1] == 0
    assert srv.db.get_title(char_id) == {"level": 1, "exp": 0}

    # second promotion owes the second threshold
    srv.db.set_title(char_id, 1, economy.TITLE_LADDER[1] + 7)
    await c.rpc(P.TITLE_REQ_LEVEL_UP, {})
    pushed = await c.next_push(P.RET_TITLE_REQ_LEVEL_UP, timeout=2.0)
    assert pushed is not None
    assert pushed.body[0] == 2 and pushed.body[1] == 7
    assert srv.db.get_title(char_id) == {"level": 2, "exp": 7}

    # the world player's live state matches, so reconnect blobs carry it
    wp = srv.world.get("11", char_id)
    assert wp is not None and wp.title_level == 2 and wp.title_exp == 7
    await c.close()


@pytest.mark.asyncio
async def test_title_cap_no_fake_promotion(server):
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TitledCap")

    srv.db.set_title(char_id, economy.TITLE_MAX_LEVEL, 999999)
    resp = await c.rpc(P.TITLE_REQ_LEVEL_UP, {})
    assert resp.body == {}
    assert await c.next_push(P.RET_TITLE_REQ_LEVEL_UP, timeout=0.2) is None
    assert srv.db.get_title(char_id) == {
        "level": economy.TITLE_MAX_LEVEL, "exp": 999999}
    await c.close()


@pytest.mark.asyncio
async def test_npc_kill_feeds_title_exp(server):
    """Open-world NPC kills bank 声望 (documented reconstruction)."""
    srv, _gate, game_port = server
    c, char_id = await login_and_pick(game_port, "TitleHunter")

    npc_id, npc = next(iter(srv.world.npcs["11"].items()))
    npc.hp = 1
    resp = await c.rpc(P.ATTACK_LOCAL_NPC, {0: npc_id, 1: "1"})
    assert resp.body[0] == 0
    assert srv.db.get_title(char_id)["exp"] == economy.TITLE_HONOR_PER_KILL

    # the post-kill attribute sync carries the new title_exp on
    # attribute_other tag 5 (and the level on tag 4); earlier login-time
    # attribute pushes may precede the kill's, so scan the queue
    seen = None
    for _ in range(6):
        pushed = await c.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=1.0)
        if pushed is None:
            break
        char = sproto.decode_typed(sproto.as_bytes(pushed.body[0]),
                                   {0: "i", 1: "o"})
        attr_other = sproto.decode_typed(sproto.as_bytes(char[1]),
                                         {4: "i", 5: "i"})
        if attr_other[5] >= economy.TITLE_HONOR_PER_KILL:
            seen = attr_other
            break
    assert seen is not None, "no attribute push carried the kill-granted honor"
    assert seen[4] == 0
    assert seen[5] == economy.TITLE_HONOR_PER_KILL
    await c.close()