"""Client session: one instance per TCP connection, wraps the wire codec."""

import asyncio
import logging

from . import protocol as P
from . import sproto

log = logging.getLogger("atg.session")


class Session:
    """Per-connection state machine + raw sender."""

    def __init__(self, reader: asyncio.StreamReader,
                 writer: asyncio.StreamWriter, server) -> None:
        self.reader = reader
        self.writer = writer
        self.server = server          # GameServer (owns handlers, world, db)
        self.decoder = sproto.FrameDecoder()
        # local address this connection arrived on — the reachable IP the
        # client used, advertised back for the game-server hop
        try:
            self.local_ip = writer.get_extra_info("sockname")[0]
        except Exception:
            self.local_ip = ""
        if self.local_ip in ("0.0.0.0", "::"):
            self.local_ip = ""
        self.account_id = None
        self.verified = False
        self.logged_in = False
        self.world_player = None      # set once the character enters the map
        self.world_entered = False    # client proved it is in-world this session
        self.closed = False
        # active copy-scene fight: {copy_id, waves, wave, reward, npc_ids} set
        # by h_enter_copy_scene / bar fight / survive / boss / domin and read
        # by the wave/damage handlers; None when not in a copy
        self.copy_scene = None
        self.in_copy_scene = False     # True while inside a copy (return warp)
        self.copy_return_map = None    # pre-copy map id for the leave handoff
        self.copy_return_pos = None    # pre-copy position to restore on leave
        self.survive_end_task = None   # asyncio task ending the survive run
        self.picked_character = None  # character row chosen via character_pick
        # ret_* tags pushed while handling the current inbound message
        self._cycle_pushed = set()
        # respond() on a one-way tag is deferred so a handler that pushes the
        # real ret_* reply first is never double-sent; bare error-state acks
        # are flushed as the ret after dispatch (_flush_pending_respond)
        self._respond_pending = None

    # -- outbound -------------------------------------------------------
    def send_raw(self, frame: bytes) -> None:
        if self.closed:
            return
        try:
            self.writer.write(frame)
        except Exception:  # pragma: no cover - transport errors surfaced later
            log.exception("write failed")

    def send(self, tag: int, body: dict = None, session: int = None) -> None:
        self.send_raw(P.encode_frame(tag, session, body))

    def respond(self, msg: P.IncomingMessage, body: dict) -> None:
        """Reply to a client request, echoing its session id.

        One-way requests the v235 client answers ONLY through a ret_*/sync_*
        push (no `response` class) must be emitted as a session-less push on
        that tag; an echoed-session frame would be silently dropped.
        """
        push_tag = P.RESPONSE_ALIASES.get(msg.type, msg.type)
        if push_tag != msg.type:
            # One-way request: the reply IS the ret_* push, never an echoed
            # session frame (the client silently drops those). Defer the body:
            # a handler that pushes its full ret_* reply this cycle wins, a
            # bare error-state ack is flushed as the ret after dispatch.
            self._respond_pending = (push_tag, body)
            return
        self.send_raw(P.encode_frame(msg.type, msg.session, body))

    def _flush_pending_respond(self) -> None:
        """Emit a deferred one-way reply if the handler didn't push the ret."""
        if self._respond_pending is None:
            return
        tag, body = self._respond_pending
        self._respond_pending = None
        if tag in self._cycle_pushed or not body:
            return
        # A deferred body is safe to remap onto the ret only when its field 0
        # matches the ret's field-0 wire kind; a mismatched frame (e.g. an int
        # errno where the client expects an object) would desync the client's
        # sproto decode and silently drop the reply.
        kind = (P.RESPONSE_SPECS.get(tag) or {}).get(0)
        ok = False
        if kind == "i":
            ok = isinstance(body.get(0), int)
        elif kind in ("s",):
            ok = isinstance(body.get(0), str)
        elif kind == "b":
            ok = isinstance(body.get(0), bool)
        elif kind in ("ia", "oa"):
            ok = isinstance(body.get(0), (bytes, bytearray, list))
        if ok:
            self.push(tag, body)

    def push(self, tag: int, body: dict = None) -> None:
        """Server-initiated push (no session)."""
        self._cycle_pushed.add(tag)
        self.send(tag, body, session=None)

    def push_raw(self, tag: int, body_bytes: bytes) -> None:
        """Push a body that is already sproto-encoded (dev world-entry replay)."""
        self.send_raw(P.encode_frame_raw(tag, body_bytes))

    # -- inbound --------------------------------------------------------
    async def run(self) -> None:
        try:
            while not self.closed:
                data = await self.reader.read(8192)
                if not data:
                    break
                for payload in self.decoder.feed(data):
                    try:
                        msg = P.parse_frame(payload)
                        self._cycle_pushed = set()
                        self._respond_pending = None
                        await self.server.dispatch(self, msg)
                        self._flush_pending_respond()
                    except sproto.SprotoError as exc:
                        # A frame we can't parse must NOT kill the connection
                        # (the client would show the reconnect dialog and
                        # re-send the same frame). Log it and keep going.
                        if not self.closed:
                            log.warning("frame skipped: %r payload=%s",
                                        exc, payload[:64].hex())
        except Exception as exc:
            if not self.closed:
                log.warning("connection error: %r", exc)
        finally:
            await self.close()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.survive_end_task is not None:
            self.survive_end_task.cancel()
        try:
            # Always notify the server: a gate session closed after
            # character_pick/creation has no world_player yet, but it still
            # owns a session-registry entry that must be released.
            await self.server.on_disconnect(self)
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
        except Exception:
            log.exception("error during close")
