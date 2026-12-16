"""End-to-end tests: run the real server on ephemeral ports and drive the
full client login flow through it."""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import pytest_asyncio

from server import config
from server import economy
from server import protocol as P
from server import sproto
from server.main import GameServer


class Client:
    """Minimal test client speaking the game protocol."""

    def __init__(self, reader, writer) -> None:
        self.reader = reader
        self.writer = writer
        self.decoder = sproto.FrameDecoder()
        self.session_counter = 100
        self.pending = {}   # session id -> request tag (for response decoding)
        self.pushes = []   # queue of server push frames seen while waiting

    def _take_push(self, want_type):
        for i, f in enumerate(self.pushes):
            if f.type == want_type:
                return self.pushes.pop(i)
        return None

    async def next_push(self, want_type: int, timeout: float = 3.0):
        """Return the next server push of `want_type`, reading as needed."""
        import time
        f = self._take_push(want_type)
        if f is not None:
            return f
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            try:
                data = await asyncio.wait_for(self.reader.read(8192), remaining)
            except asyncio.TimeoutError:
                break
            if not data:
                break
            # decode the whole batch FIRST so a mid-batch match doesn't
            # discard the frames decoded after it
            batch = [self._parse(p, self.pending)
                     for p in self.decoder.feed(data)]
            rest = []
            match = None
            for frame in batch:
                if (match is None and frame.type is not None
                        and frame.session is None
                        and frame.type == want_type):
                    match = frame
                elif frame.type is not None and frame.session is None:
                    rest.append(frame)
            self.pushes.extend(rest)
            if match is not None:
                return match
        return None

    async def send_request(self, tag: int, body: dict = None):
        self.session_counter += 1
        self.pending[self.session_counter] = tag
        payload = (
            sproto.encode_object({0: tag, 1: self.session_counter})
            + sproto.encode_object(body or {})
        )
        self.writer.write(sproto.frame_encode(payload))
        await self.writer.drain()
        return self.session_counter

    async def send_fb(self, tag: int, body: dict = None):
        """Fire-and-forget request: a TYPE frame with NO session, matching the
        v235 client's one-way Send<T>(req) overload. Server answers with
        session-less pushes only (ret_*/sync_* or other burst tags)."""
        payload = (sproto.encode_object({0: tag})
                   + sproto.encode_object(body or {}))
        self.writer.write(sproto.frame_encode(payload))
        await self.writer.drain()

    @staticmethod
    def _parse(payload, pending):
        # server frames: responses carry session only, pushes type only
        peek = P.parse_frame(payload, response=True)
        if peek.type is None and peek.session is not None:
            return P.parse_frame(
                payload, response=True,
                assume_type=pending.get(peek.session))
        return peek

    async def recv_response(self, timeout: float = 5.0):
        """Receive the response matching our session, skipping server pushes
        (frames whose Package carries a type but no session)."""
        import time
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "no response received"
            data = await asyncio.wait_for(self.reader.read(8192), remaining)
            frames = self.decoder.feed(data)
            response = None
            for payload in frames:
                frame = self._parse(payload, self.pending)
                if frame.session is not None and frame.type is None \
                        and frame.session == self.session_counter:
                    response = frame
                elif frame.type is not None and frame.session is None:
                    self.pushes.append(frame)   # keep for next_push()
            if response is not None:
                return response

    async def rpc(self, tag: int, body: dict = None, timeout: float = 5.0):
        await self.send_request(tag, body)
        # one-way requests are answered by a ret_*/sync_* push (no response
        # class); race-resolve to that push instead of a session echo
        alias = P.RESPONSE_ALIASES.get(tag)
        if alias is not None and alias != tag:
            return await self.next_push(alias, timeout)
        return await self.recv_response(timeout)

    async def push_rpc(self, tag: int, body: dict = None,
                       push_tag: int = None, timeout: float = 5.0):
        """Send a request that the server answers with a *push* on `push_tag`
        (no echoed session), and wait for that push."""
        await self.send_request(tag, body)
        return await self.next_push(push_tag, timeout)

    async def drain(self, quiet: float = 0.3, timeout: float = 2.0):
        """Read and discard frames until the socket is quiet for `quiet` s."""
        import time
        self.pushes.clear()               # also drop any stashed pushes
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data = await asyncio.wait_for(self.reader.read(8192), quiet)
                if not data:
                    break
                self.decoder.feed(data)   # discard
            except asyncio.TimeoutError:
                break

    async def close(self):
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except Exception:
            pass


GAME_SERVER_SPEC = {0: "i", 1: "s", 2: "s", 3: "i", 4: "i"}
# character_overview: {id(0), general(1), attribute_other(2), visual(3),
# createtime(4), forbidden(5)}
CHAR_OVERVIEW_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 4: "i", 5: "i"}


@pytest_asyncio.fixture
async def server():
    """Start a GameServer on ephemeral ports with a temp database."""
    tmp = tempfile.mkdtemp()
    old_db = config.DB_PATH
    config.DB_PATH = os.path.join(tmp, "test.db")
    # The production default is stable-visitor (re-registration reuses the
    # account holding the most characters) so a client that loses its save
    # lands back on it. Most multi-player tests here assume the opposite
    # (every visitor -> a distinct fresh account), so pin it off for them.
    old_stable = config.STABLE_VISITOR
    config.STABLE_VISITOR = False
    # The v235 gate->game handoff (close the gate connection after pick so the
    # client reconnects) must NOT be armed for the single-connection pytest
    # harness; the two dedicated handoff tests toggle it back on explicitly.
    old_handoff = config.GATE_HANDOFF_CLOSE
    config.GATE_HANDOFF_CLOSE = False

    srv = GameServer(advertise_ip="127.0.0.1")
    gate = await asyncio.start_server(srv._handle_conn, "127.0.0.1", 0)
    game = await asyncio.start_server(srv._handle_conn, "127.0.0.1", 0)
    srv.gate = gate
    srv.game = game

    gate_port = gate.sockets[0].getsockname()[1]
    game_port = game.sockets[0].getsockname()[1]
    # handlers advertise config ports; sync them to the bound ephemeral ports
    config.GATE_PORT = gate_port
    config.GAME_PORT = game_port
    config.ADVERTISE_PORT = game_port

    yield srv, gate_port, game_port

    gate.close()
    game.close()
    # Bounded cleanup: a failed test may leave client sockets open, which
    # would make wait_closed() block forever.
    for server in (gate, game):
        try:
            await asyncio.wait_for(server.wait_closed(), 3)
        except (asyncio.TimeoutError, OSError):
            pass
    srv.db.close()
    config.DB_PATH = old_db
    config.STABLE_VISITOR = old_stable
    config.GATE_HANDOFF_CLOSE = old_handoff


async def _connect(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    return Client(reader, writer)


def decode_object_list(blob) -> list:
    if isinstance(blob, list):
        return [sproto.as_bytes(e) for e in blob]
    blob = sproto.as_bytes(blob)
    total = int.from_bytes(blob[0:4], "little")
    off = 4
    out = []
    while off < 4 + total:
        n = int.from_bytes(blob[off:off + 4], "little")
        off += 4
        out.append(blob[off:off + n])
        off += n
    return out


@pytest.mark.asyncio
async def test_update_game_server_lists_revival_server(server):
    srv, gate_port, game_port = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.UPDATE_GAME_SERVER, {})
    assert resp.body is not None    # response routed by session, no type
    servers = decode_object_list(resp.body[2])
    assert len(servers) == 1
    gs = sproto.decode_typed(servers[0], GAME_SERVER_SPEC)
    assert gs[1] == config.SERVER_NAME
    assert gs[3] == game_port
    await c.close()


@pytest.mark.asyncio
async def test_visitor_creates_account(server):
    srv, gate_port, _ = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.VISITOR, {})
    assert resp.body is not None
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    assert account_id.isdigit()
    assert len(key) == 32
    await c.close()


@pytest.mark.asyncio
async def test_verfiy_bad_key_rejected(server):
    srv, gate_port, _ = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: "wrong-key", 2: "14119"})
    assert resp.body[0] == 1  # rejected
    await c.close()


@pytest.mark.asyncio
async def test_full_login_flow(server):
    srv, gate_port, game_port = server

    # --- gate: server list ---
    c = await _connect(gate_port)
    resp = await c.rpc(P.UPDATE_GAME_SERVER, {})
    servers = decode_object_list(resp.body[2])
    gs = sproto.decode_typed(servers[0], GAME_SERVER_SPEC)
    assert gs[3] == game_port
    # serverIP must be non-empty (the client ConnectToServer()s it directly;
    # an empty IP makes the game hop fail with "connecting to server failed")
    assert isinstance(gs[2], str) and len(gs[2]) > 0

    # --- gate: create visitor account ---
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])

    # --- gate: verify account ---
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    assert resp.body[0] == 0, "verfiy should succeed"
    session_id = resp.body[1]
    assert session_id > 0
    # user_server must be a '#'-separated list of server IDS — the client
    # int.Parse()s each part (MenuSceneController.SaveUseServer)
    user_server = sproto.as_str(resp.body[3])
    assert user_server == str(config.SERVER_ID)
    await c.close()

    # --- game server: login ---
    g = await _connect(game_port)
    resp = await g.rpc(P.LOGIN, {
        0: session_id, 1: account_id, 2: 0,
        3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345,
    })
    assert resp.body is not None
    # login.response.type: >1 => role-select (no current character yet),
    # <=1 => auto-pick. The e2e harness logs in before creating anything.
    assert resp.body[0] == 2

    # --- game server: character list (empty) ---
    resp = await g.rpc(P.CHARACTER_LIST, {})
    assert resp.body is not None

    # --- create a character ---
    general = sproto.encode_object({0: "TestGangster", 2: 0})
    resp = await g.rpc(P.CHARACTER_CREATE, {0: general})
    assert resp.body[1] == 0, "character_create errno must be 0"
    char_overview = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                        CHAR_OVERVIEW_SPEC)
    char_id = char_overview[0]
    # general(1) carries the name at tag 0
    general = sproto.decode_fields(sproto.as_bytes(char_overview[1]))
    assert general[0] == "TestGangster"

    # --- pick the character ---
    # v235 success reply carries the captured-dev errno (field 0 = 1) so the
    # client keeps the connection and consumes the world-entry pushes; the
    # gate handoff close then drives the fresh game connection.
    resp = await g.rpc(P.CHARACTER_PICK, {0: char_id})
    assert resp.body == {0: config.PICK_RESPONSE_ERRNO}

    # --- enter map ---
    resp = await g.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    assert 0 in resp.body  # main_player_create blob
    mp = sproto.decode_fields(sproto.as_bytes(resp.body[0]))
    own_char = sproto.decode_fields(sproto.as_bytes(mp[0]))
    assert own_char[0] == char_id

    # --- heartbeat ---
    resp = await g.rpc(P.HEART_BEAT, {0: 999, 1: 999})
    assert resp.body[0] == 999
    assert resp.body[1] > 0

    # --- second player joins the same map; movement must broadcast ---
    # A second SIMULTANEOUS player needs its own account: character_create
    # reuses the account's existing character (the v235 client re-enters the
    # create flow on relaunch, so re-creating would re-roll the outfit).
    acct2_id, acct2_key = srv.db.create_account()
    g2 = await _connect(game_port)
    resp = await g2.rpc(P.VERFIY,
                        {0: str(acct2_id), 1: acct2_key, 2: "14119"})
    session2 = resp.body[1]
    resp = await g2.rpc(P.LOGIN, {0: session2, 1: str(acct2_id)})
    general2 = sproto.encode_object({0: "SecondGangster", 2: 1})
    resp = await g2.rpc(P.CHARACTER_CREATE, {0: general2})
    char_id2 = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                   CHAR_OVERVIEW_SPEC)[0]
    await g2.rpc(P.CHARACTER_PICK, {0: char_id2})
    await g2.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})

    pos = sproto.encode_object({0: 100, 1: 0, 2: 200, 3: 90})
    await g2.send_request(P.MOVE, {0: pos, 1: 1, 2: 1, 3: 0})
    got_move = False
    for _ in range(3):
        data = await asyncio.wait_for(g.reader.read(8192), 5)
        for payload in g.decoder.feed(data):
            frame = P.parse_frame(payload, response=True)
            if frame.type == P.AOI_UPDATE_MOVE:
                got_move = True
                break
        if got_move:
            break
    assert got_move, "g should receive aoi_update_move for g2's movement"

    await g.close()
    await g2.close()


@pytest.mark.asyncio
async def test_login_type_flags_reconnect_autopick(server):
    """login.response.type must be >1 for a fresh (no current character)
    login and <=1 for the reconnect path once a character is picked — the
    client's LoginResponse uses it to decide role-select vs auto character_pick
    (NetManager.ReConnectSuccess sends login logintype=0 and expects to jump
    straight back into the world)."""
    srv, gate_port, game_port = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]

    g = await _connect(game_port)
    resp = await g.rpc(P.LOGIN, {
        0: session_id, 1: account_id, 2: 1,
        3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345,
    })
    assert resp.body[0] == 2, "fresh login must land on the role select"

    general = sproto.encode_object({0: "AutopickAce", 2: 1})
    resp = await g.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  CHAR_OVERVIEW_SPEC)[0]
    await g.rpc(P.CHARACTER_PICK, {0: char_id})
    # current character now persisted

    # reconnect login (logintype=0) with a current character -> auto-pick
    resp = await g.rpc(P.LOGIN, {
        0: session_id, 1: account_id, 2: 0,
        3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345,
    })
    assert resp.body[0] == 1, \
        "reconnect login with a current character must auto-pick"
    await c.close()
    await g.close()


@pytest.mark.asyncio
async def test_login_type_fresh_logintype0_noautopick(server):
    """A reconnect-style login (logintype=0) with NO picked character must still
    land on the role select, not auto-pick a bogus id."""
    srv, gate_port, game_port = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    g = await _connect(game_port)
    resp = await g.rpc(P.LOGIN, {
        0: session_id, 1: account_id, 2: 0,
        3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345,
    })
    assert resp.body[0] == 2, \
        "no current character => role select even on logintype=0"
    await c.close()
    await g.close()


@pytest.mark.asyncio
async def test_pick_sets_current_character(server):
    srv, gate_port, game_port = server
    c = await _connect(gate_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    g = await _connect(game_port)
    await g.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 1,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 0})
    general = sproto.encode_object({0: "PickRoundtrip", 2: 0})
    resp = await g.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  CHAR_OVERVIEW_SPEC)[0]
    resp = await g.rpc(P.CHARACTER_PICK, {0: char_id})
    assert resp.body[0] == config.PICK_RESPONSE_ERRNO
    row = srv.db.get_current_character(account_id)
    assert row is not None and row["id"] == char_id
    await c.close()
    await g.close()


@pytest.mark.asyncio
async def test_real_client_dispatch_session_only_responses(server):
    """Regression: the real client's NetLogic.ProcessPack routes frames by
    Package header — HasType -> push, HasSession -> RPC response. Responses
    must therefore carry ONLY a session (no type field). A response frame
    with a type field would be treated as a push and silently dropped,
    hanging the client on the loading widget (visitor -> verfiy -> login
    never completing)."""
    srv, gate_port, game_port = server
    c = await _connect(gate_port)

    # raw frame inspection: response Package must have session, no type
    async def raw_roundtrip(tag, body=None):
        sess = await c.send_request(tag, body)
        import time
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            data = await asyncio.wait_for(c.reader.read(8192), 5)
            for payload in c.decoder.feed(data):
                frame = P.parse_frame(payload, response=True)
                if frame.session == sess and frame.type is None:
                    return frame
        raise AssertionError("no session-only response for tag %d" % tag)

    resp = await raw_roundtrip(P.VISITOR, {})
    assert resp.type is None and resp.session is not None
    assert sproto.as_str(resp.body[0]).isdigit()

    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await raw_roundtrip(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    assert resp.type is None
    assert resp.body[0] == 0
    session_id = resp.body[1]

    # verify the full dispatch contract: no frame may ever carry both a
    # type and a session (that is what froze the real client). login reply
    # type is 2 (role select): the harness sends logintype=0 but no character
    # is picked yet, so auto-pick must NOT trigger.
    resp = await raw_roundtrip(P.LOGIN, {0: session_id, 1: account_id})
    assert resp.type is None and resp.body[0] == 2
    await c.close()


@pytest.mark.asyncio
async def test_real_client_world_entry_flow(server):
    """Regression: the real client never sends enter_map — the SERVER pushes
    enter_map(503) after character_pick, the client loads the scene, sends
    map_ready(100), and only then receives main_player_create(504) + npc
    burst (NetReceiver handlers). A server waiting for an enter_map request
    deadlocks the loading widget after character creation."""
    srv, gate_port, game_port = server
    c = await _connect(game_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id})
    general = sproto.encode_object({0: "RealFlow", 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  CHAR_OVERVIEW_SPEC)[0]

    # pick, then expect the enter_map PUSH (not a response)
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    em = await c.next_push(P.ENTER_MAP, timeout=3)
    assert em is not None, "server must push enter_map after pick"
    assert sproto.as_str(em.body[0]) == "11"
    assert em.body[1] == 0 and em.body[2] == config.LINE_COUNT

    # client answers with map_ready, then receives the world
    await c.send_request(P.MAP_READY, {})
    mpc = await c.next_push(P.MAIN_PLAYER_CREATE, timeout=3)
    assert mpc is not None, "main_player_create must follow map_ready"
    npc_push = await c.next_push(P.NPC_CREATE, timeout=3)
    assert npc_push is not None, "map NPCs must be pushed after map_ready"
    assert srv.db.get_character(char_id)["name"] == "RealFlow"
    await c.close()


@pytest.mark.asyncio
async def test_download_reward_flow(server):
    """download_finish(270) is fire-and-forget (the client's
    DownLoadResRootLogic.OnClickDownloadFinishBtn calls Send<download_finish>()
    with no rsp handler), so the server answers the wait box and grants the
    exact DownloadRewardData "1" reward (9301x1/9011x10/9001x20/5026x5) as
    PUSHES: show_reward_items_tips(638), the backpack refresh, and
    start_enter_game(654, IsFinishDownload). The claim + flag are one-shot
    per character and survive a reconnect."""
    srv, _gate_port, game_port = server
    c = await _connect(game_port)
    resp = await c.rpc(P.VISITOR, {})
    account_id = sproto.as_str(resp.body[0])
    key = sproto.as_str(resp.body[1])
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id})
    general = sproto.encode_object({0: "Downloader", 2: 0})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                  CHAR_OVERVIEW_SPEC)[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    await c.next_push(P.ENTER_MAP, timeout=3)
    await c.send_request(P.MAP_READY, {})
    await c.next_push(P.MAIN_PLAYER_CREATE, timeout=3)

    # claim: fire-and-forget; the 270 ack + reward all arrive as pushes
    await c.send_fb(P.DOWNLOAD_FINISH, {})
    tips = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=3)
    assert tips is not None, "claimed reward must push show_reward_items_tips"
    ste = await c.next_push(P.START_ENTER_GAME, timeout=3)
    assert ste is not None and ste.body[0] == 1, "IsFinishDownload must flip"

    for iid, want in ((9301, 1), (9011, 10), (9001, 20), (5026, 5)):
        assert srv.db.get_item_count(char_id, iid) == want
    assert srv.db.get_progress(char_id, "download_done") == 1

    # second claim grants nothing and emits no new reward push
    await c.send_fb(P.DOWNLOAD_FINISH, {})
    again = await c.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=1.5)
    assert again is None, "download reward must be one-shot"
    assert srv.db.get_item_count(char_id, 9301) == 1

    # persistence: a fresh connection that re-verifies with the SAME saved
    # account (visitor mints a fresh account every call) still sees the flag
    c2 = await _connect(game_port)
    resp = await c2.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c2.rpc(P.LOGIN, {0: session_id, 1: account_id})
    resp = await c2.rpc(P.CHARACTER_LIST, {})
    await c2.rpc(P.CHARACTER_PICK, {0: char_id})
    await c2.next_push(P.ENTER_MAP, timeout=3)
    await c2.send_request(P.MAP_READY, {})
    await c2.next_push(P.MAIN_PLAYER_CREATE, timeout=3)
    await c2.send_fb(P.DOWNLOAD_FINISH, {})
    again2 = await c2.next_push(P.SHOW_REWARD_ITEMS_TIPS, timeout=1.5)
    assert again2 is None, "claim must stay one-shot after reconnect"
    assert srv.db.get_item_count(char_id, 9011) == 10
    await c.close()
    await c2.close()


@pytest.mark.asyncio
async def test_open_world_kill_flow(server):
    """Open-world kill end-to-end: attack_local_npc (317) on a spawn NPC
    pushes show_damage_board (511); the lethal hit settles the kill via
    local_npc_die (307, npcid = NpcData row STRING), drop_item_info (527,
    flat serverId/pos_x/pos_z/type/item/ownServerId — the client crashes if
    it is body-wrapped) and aoi_update_attribute (510, exp/gold/level).
    Both loot rolls force-dropped to pin the drop wire + item grants."""
    from server import world as world_mod
    srv, _gate_port, game_port = server
    c = await _connect(game_port)
    try:
        resp = await c.rpc(P.VISITOR, {})
        account_id = sproto.as_str(resp.body[0])
        key = sproto.as_str(resp.body[1])
        resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
        session_id = resp.body[1]
        await c.rpc(P.LOGIN, {0: session_id, 1: account_id})
        general = sproto.encode_object({0: "MonolSlayer", 2: 0})
        resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
        char_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                      CHAR_OVERVIEW_SPEC)[0]
        await c.rpc(P.CHARACTER_PICK, {0: char_id})
        await c.next_push(P.ENTER_MAP, timeout=3)
        await c.send_request(P.MAP_READY, {})
        await c.next_push(P.MAIN_PLAYER_CREATE, timeout=3)
        npc_push = await c.next_push(P.NPC_CREATE, timeout=3)
        assert npc_push is not None, "map npcs must spawn after map_ready"
        npc_id = sproto.decode_typed(sproto.as_bytes(npc_push.body[0]),
                                     {0: "i"})[0]

        exp0 = srv.db.get_character(char_id)["exp"] or 0
        gold0 = srv.db.get_currency(char_id, economy.CURRENCY_GOLD)

        # force every loot roll to hit (deterministic drop wire, not a mock
        # of the handler path — kill_npc still runs the real logic)
        real_random = world_mod.random.Random

        class _AlwaysDrop(real_random):
            def random(self):   # noqa: D102
                return 0.0

        world_mod.random.Random = _AlwaysDrop
        try:
            dead = None
            for _ in range(4):
                await c.send_fb(P.ATTACK_LOCAL_NPC, {0: npc_id, 1: "3"})
                dead = await c.next_push(P.LOCAL_NPC_DIE, timeout=2.0)
                if dead is not None:
                    break
            assert dead is not None, "a few attacks must kill the NPC"
            for _ in range(4):      # collect the drop burst (2 per kill)
                if await c.next_push(P.DROP_ITEM_INFO, timeout=0.5) is None:
                    break
        finally:
            world_mod.random.Random = real_random

        # kill payout: RepairMan gold 80 + exp 40, plus the two forced drops
        assert srv.db.get_currency(char_id, economy.CURRENCY_GOLD) >= \
            gold0 + 80
        assert (srv.db.get_character(char_id)["exp"] or 0) >= exp0 + 40
        assert srv.db.get_item_count(char_id, 9001) >= 1
        assert srv.db.get_item_count(char_id, 9002) >= 2
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_connection_survives_bad_body_type(server):
    """A well-framed request whose body violates the request spec (e.g. a
    STRING where the spec reads INTEGER) is skipped, never kills the
    connection: the session stays usable and the next request is served."""
    _srv, _gate_port, game_port = server
    c = await _connect(game_port)
    try:
        # heart_beat spec is {0:i,1:i} — send a string at a live tag
        c.writer.write(sproto.frame_encode(
            sproto.encode_object({0: P.HEART_BEAT, 1: 5001})
            + sproto.encode_object({0: "not-an-int"})))
        await c.writer.drain()
        # a flood of zero-length framing markers is drained, not wedging
        c.writer.write(b"\x00\x00" * 64)
        await c.writer.drain()
        await asyncio.sleep(0.2)   # give the server the chance to choke

        # the session must still answer a real request
        await c.send_request(P.HEART_BEAT, {0: 1234})
        resp = await c.recv_response()
        assert resp.type is None and resp.session == c.session_counter
        assert (resp.body or {}).get(0) == 1234
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_framing_corruption_closes_without_crash(server):
    """Framing corruption (a frame whose packed bytes are not sproto, or a
    gigantic length prefix) terminates only that connection; the server keeps
    serving other clients. Zero-length markers are drained silently."""
    _srv, _gate_port, game_port = server
    c = await _connect(game_port)
    # garbage length-prefixed payload that is not a packed sproto stream
    c.writer.write(b"\x00\x08" + b"\xff\x00\x01\x02\x03\x04\x05\x06")
    await c.writer.drain()
    await asyncio.sleep(0.2)
    # the server closes the corrupt connection (EOF), not a server crash
    c2 = await _connect(game_port)
    try:
        # the server still handles a fresh, well-formed client
        await c2.send_request(P.HEART_BEAT, {0: 7})
        resp = await c2.recv_response()
        assert (resp.body or {}).get(0) == 7
    finally:
        await c.close()
        await c2.close()
