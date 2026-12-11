"""Original-client simulated harness test.

Runs the ORIGINAL Assembly-CSharp.dll (the actual ATG client networking +
sproto serialization code) under Mono against a live server and asserts the
full login + world-entry flow decodes through the client's own code path with
zero wire/type failures. Acts as the behavioural reference: the server must
produce bytes the real client can decode.

Requires mono (Debian: mono-complete). Skipped automatically when unavailable.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import config  # noqa: E402
from server import protocol as P  # noqa: E402
from server.main import GameServer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.path.join(ROOT, "tools", "sim_client", "run_sim_client.py")
BIN_DIR = os.path.join(ROOT, "tools", "sim_client", "bin")

pytestmark = pytest.mark.skipif(
    shutil.which("mono") is None or not os.path.exists(BIN_DIR),
    reason="mono and/or built sim_client not available")


def _run(scenario):
    r = subprocess.run(
        [sys.executable, RUNNER, "--scenario", scenario],
        cwd=ROOT, capture_output=True, text=True, timeout=180)
    return r


def test_original_client_login_flow():
    r = _run("login")
    # decoder errors crash the process; assert on the summary line
    assert "=== PASSED=" in r.stdout, "missing summary\n" + r.stdout + r.stderr
    assert "FAILURES=0" in re_summary(r.stdout), r.stdout
    assert r.returncode == 0, (r.stdout + r.stderr)


def test_original_client_spawn_world_entry():
    r = _run("spawn")
    out = r.stdout
    assert "critical world-entry pushes arrived" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert "PUSHES=10" in re_summary(out), "expected the world-entry burst\n" + out
    assert r.returncode == 0, (out + r.stderr)


def test_original_client_gameplay_requests():
    r = _run("play")
    out = r.stdout
    assert "connection alive after gameplay requests" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)

def re_summary(text):
    import re
    m = re.search(r"=== PASSED=\d+ FAILURES=\d+ PUSHES=\d+", text)
    return m.group(0) if m else "<no summary>"


# --- Golden client wire capture --------------------------------------------
# The EXACT bytes the ORIGINAL client emits for these three requests (from a
# Mono capture run of the ORIGINAL SocketAPI/NetSender path). Any change to
# these bytes means the client encoder changed (or the harness broke) — they
# pin the real client's wire format as a regression fixture. The server must
# decode each to the fields the client intended.

GOLDEN_FRAMES = {
    # unlock_function_complete(268): {0:"109", 1:1}
    268: "000C1D011A0202C5040331300139",
    # move(101): {0: position{x=100,y=5,z=200,o=90}, 1:true}
    101: "000E1501CC0245040A0475CA0C9201B6",
    # chat(120): {2:"hello from the original client (sim)", 3:0}
    120: "002F5501F20303140224FF0368656C6C6F2066726F6D20746865206F726967696E616C20636C69656E7420280F73696D29",
}

POSITION_SPEC = {0: "i", 1: "i", 2: "i", 3: "i"}


def test_original_client_wire_golden():
    r = _run("capture")
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)

    tx = [ln.split("[TX] ", 1)[1].strip() for ln in out.splitlines()
          if ln.startswith("[TX] ")]
    assert len(tx) == 3, "expected 3 captured frames, got %d\n%s" % (len(tx), out)

    sys.path.insert(0, ROOT)
    from server import protocol as P
    from server import sproto

    by_tag = {}
    for hexframe in tx:
        frame = bytes.fromhex(hexframe)
        length = (frame[0] << 8) | frame[1]
        raw = sproto.sproto_unpack(frame[2:2 + length])
        msg = P.parse_frame(raw, response=False)
        by_tag[msg.type] = hexframe
        assert msg.session is None, "golden requests are fire-and-forget"

    # golden byte-level stability of the original client encoder
    for tag, want in GOLDEN_FRAMES.items():
        assert by_tag.get(tag) == want, (
            "client wire changed for tag %d:\n  gold %s\n  got  %s"
            % (tag, want, by_tag.get(tag)))

    # server decodes each captured client body to the intended fields
    def decoded(tag):
        frame = bytes.fromhex(by_tag[tag])
        length = (frame[0] << 8) | frame[1]
        raw = sproto.sproto_unpack(frame[2:2 + length])
        return P.parse_frame(raw, response=False).body

    unlock = decoded(268)
    assert unlock == {0: "109", 1: 1}, unlock

    move = decoded(101)
    assert move[1] is True, move
    pos = sproto.decode_typed(move[0], POSITION_SPEC)
    assert pos == {0: 100, 1: 5, 2: 200, 3: 90}, pos

    chat = decoded(120)
    assert chat[2] == "hello from the original client (sim)" and chat[3] == 0, chat


# --- Generic JSON scenario runner -------------------------------------------
# The same scenario files that drive Unity batchmode also drive the Mono
# harness: any server feature can be tested by writing a small .json scenario
# (original client request classes + decoders do the work).
SCENARIOS = os.path.join(ROOT, "tools", "sim_client", "scenarios")


def test_generic_scenario_runner():
    r = _run(os.path.join(SCENARIOS, "play.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc move [101] sent (fire-and-forget)" in out, out
    assert "push main_player_create [504] decoded=request" in out, out
    assert "saved charId = 1" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_dance_scenario():
    """City dance panel (227/623, 229, 228, 313/686) driven by the ORIGINAL
    client code. Verifies the client's read_map decodes the consecutive-
    object dance_info map (keyed by ID) and the uuid-keyed dance_state_info
    map, and that use_dance's start_participate_dance push decodes."""
    r = _run(os.path.join(SCENARIOS, "dance.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_request_dance_info [623] decoded=request" in out, out
    assert "dance_info.10001.enable == True" in out, out
    assert "dance_info.10002.enable == False" in out, out
    assert "push start_participate_dance [624] decoded=request" in out, out
    assert "push sync_dance_state_info [686] decoded=request" in out, out
    assert "dance_info.10002.enable == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_daily_retrieve_scenario():
    """Daily retrieve (278/279/658/638) driven by the ORIGINAL client code.

    The original request classes build 278/279, the server's 658 info push is
    decoded into a ret_request_retrieve_info.request with the per-activity
    states, a perfect (diamond, Type=PriceType1) buy is charged/granted, and
    the reward toast (638) decodes through the client's show_reward_items_tips
    request class. Any wire mismatch crashes the decode path."""
    r = _run(os.path.join(SCENARIOS, "retrieve.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_request_retrieve_info [658] decoded=request" in out, out
    assert "expect info.1.state == 0" in out, out
    assert "rpc request_retrieve [279] sent (fire-and-forget)" in out, out
    assert "push show_reward_items_tips [638] decoded=request" in out, out
    assert "expect items.Count == 3" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_consign_scenario():
    """Consign / auction house (186–190 → 593–597) driven by the ORIGINAL
    client code.

    A fresh account has no market listings, so the scenario proves the
    client's own `read_map` decodes the ret pushes' consecutive-object
    `consign_items` map (empty stream), the failure pushes decode with their
    error states (listing 999999 never exists), and every request class
    (consign_ask_items_info / ask_my_items / buy_item / cancel_sale) builds
    cleanly on the client side. Any wire mismatch crashes the decode path."""
    r = _run(os.path.join(SCENARIOS, "consign.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc consign_ask_items_info [189] sent (fire-and-forget)" in out, out
    assert "push ret_consign_ask_items_info [596] decoded=request" in out, out
    assert "expect HasConsign_items == True" in out, out
    assert "rpc consign_ask_my_items [188] sent (fire-and-forget)" in out, out
    assert "push ret_consign_ask_my_items [595] decoded=request" in out, out
    assert "rpc consign_buy_item [190] sent (fire-and-forget)" in out, out
    assert "push ret_consign_buy_item [597] decoded=request" in out, out
    assert "expect success == 2" in out, out
    assert "rpc consign_cancel_sale [187] sent (fire-and-forget)" in out, out
    assert "push ret_consign_cancel_sale [594] decoded=request" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def _seed_consign_listing(tmp_db):
    """Bring up a throwaway server on a temp DB, have the Python harness
    place one consign listing, then shut it down leaving the seeded DB file
    on disk for the Mono client run."""
    async def seed():
        old_db, old_stable = config.DB_PATH, config.STABLE_VISITOR
        config.DB_PATH = tmp_db
        config.STABLE_VISITOR = False
        srv = GameServer(advertise_ip="127.0.0.1")
        listener = await asyncio.start_server(srv._handle_conn, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        config.GATE_PORT = config.GAME_PORT = config.ADVERTISE_PORT = port
        srv.gate = srv.game = listener
        try:
            from tests.test_economy import login_and_pick
            seller, seller_id = await login_and_pick(port, "CSeller")
            srv.db.add_item(seller_id, 1, 20)          # health potion stack
            srv.db.add_currency(seller_id, 1, 5000)    # cash for commission
            idx = None
            rows = srv.db.list_items(seller_id)
            for r in rows:
                if r["item_id"] == 1:
                    idx = r["id"]
                    break
            assert idx is not None
            await seller.rpc(P.CONSIGN_SALE_ITEM,
                             {0: idx, 1: 4, 2: 3, 3: 1, 4: 0})
            ret = await seller.next_push(P.RET_CONSIGN_SALE_ITEM)
            assert ret is not None and ret.body[1] == 0
            await seller.close()
            listing = srv.db.list_consign_seller(seller_id)[0]
            return dict(listing)
        finally:
            listener.close()
            srv.db.close()
            config.DB_PATH, config.STABLE_VISITOR = old_db, old_stable
    return asyncio.run(seed())


def test_consign_populated_market_original_client():
    """Full consign round-trip through the ORIGINAL client with a REAL
    listing: the seller (Python harness) lists 4x item 1 @ 3 diamond on a DB
    the Mono client then connects to. The original client must decode the
    populated map<listingId, consign_item> (its own
    `deserialize.read_map((v) => v.id)`) and complete a buy (success == 0),
    after which the listing is gone and the stack moved."""
    tmp = tempfile.mkdtemp()
    tmp_db = os.path.join(tmp, "seed.db")
    listing = _seed_consign_listing(tmp_db)
    lid, q = listing["id"], listing["quality"]

    old_db, old_stable = os.environ.get("ATG_DB_PATH"), \
        os.environ.get("ATG_STABLE_VISITOR")
    try:
        os.environ["ATG_DB_PATH"] = tmp_db
        os.environ["ATG_STABLE_VISITOR"] = "0"
        sfile = os.path.join(tmp, "consign_populated.json")
        scenario = {
            "name": "consign populated market",
            "timeout": 10.0,
            "steps": [
                {"rpc": "visitor", "request": {},
                 "save": [{"path": "id", "var": "accountId"},
                          {"path": "key", "var": "accountKey"}],
                 "expect": {"state": 0}},
                {"rpc": "verfiy",
                 "request": {"id": "$accountId", "key": "$accountKey",
                             "versionCode": "1.012.017"},
                 "save": [{"path": "session", "var": "sessionId"}],
                 "expect": {"state": 0, "dataVersionCode": "235"}},
                {"rpc": "login",
                 "request": {"session": "$sessionId", "id": "$accountId",
                             "logintype": 1, "version": "1.012.017",
                             "unityVersion": "Unity4.7", "serverId": 1},
                 "expect": {"dataVersionCode": "235"}},
                {"rpc": "character_list"},
                {"rpc": "character_create",
                 "request": {"character": {"name": "MonoBuyer",
                                           "profession": 1}},
                 "save": [{"path": "character.id", "var": "charId"}],
                 "expect": {"errno": 0}},
                {"rpc": "character_pick", "request": {"id": "$charId"},
                 "expect": {"errno": 1}},
                {"wait_pushes": 5.0,
                 "see": [{"tag": "enter_map",
                          "expect": {"mapInfoId": 11}},
                         {"tag": "main_player_create"}]},
                {"rpc": "consign_ask_items_info", "mode": "fb",
                 "request": {"type": 0, "subType": 0, "quality": -1,
                             "levelRange": -1, "use": False, "curPage": 1,
                             "profession": -1}},
                {"wait_pushes": 2.0,
                 "see": [{"tag": "ret_consign_ask_items_info",
                          "expect": {"curPage": 1, "maxPage": 1, "success": 0,
                                     "consign_items.%d.itemId" % lid: "1",
                                     "consign_items.%d.stack" % lid: 4,
                                     "consign_items.%d.price" % lid: 3,
                                     "consign_items.%d.time" % lid: 1,
                                     "consign_items.%d.quality" % lid: q}}]},
                {"rpc": "consign_buy_item", "mode": "fb",
                 "request": {"id": lid, "itemId": "1"}},
                {"wait_pushes": 2.0,
                 "see": [{"tag": "ret_consign_buy_item",
                          "expect": {"id": lid, "success": 0,
                                     "itemId": "1"}}]},
                {"pump": 0.5},
                {"rpc": "character_list"}
            ],
        }
        json.dump(scenario, open(sfile, "w"))
        r = subprocess.run(
            [sys.executable, RUNNER, "--no-fresh", "--scenario", sfile],
            cwd=ROOT, capture_output=True, text=True, timeout=180)
        out = r.stdout
        assert "FAILURES=0" in re_summary(out), out
        assert f"expect consign_items.{lid}.itemId == 1" in out, out
        assert f"expect consign_items.{lid}.stack == 4" in out, out
        assert f"expect consign_items.{lid}.price == 3" in out, out
        assert f"expect consign_items.{lid}.time == 1" in out, out
        assert "push ret_consign_buy_item [597] decoded=request" in out, out
        assert "expect success == 0" in out, out
        assert r.returncode == 0, (out + r.stderr)
    finally:
        if old_db is None:
            os.environ.pop("ATG_DB_PATH", None)
        else:
            os.environ["ATG_DB_PATH"] = old_db
        if old_stable is None:
            os.environ.pop("ATG_STABLE_VISITOR", None)
        else:
            os.environ["ATG_STABLE_VISITOR"] = old_stable
