"""Entry point: asyncio TCP server hosting the login gate (9777) and the
game server (9555).

Run with:  python -m server.main

Set ATG_FRESH_DB=1 to wipe the persisted database on startup (handy for
repeated tests that must start from a clean state).
"""

import asyncio
import logging
import os
import time

from . import config
from . import protocol as P
from .battle_board import BattleBoard
from .db import Database
from .handlers import Handlers
from .session import Session
from .world import World

log = logging.getLogger("atg.main")


def _reset_db_file(path: str) -> None:
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except FileNotFoundError:
            pass


class GameServer:
    def __init__(self, advertise_ip: str = None) -> None:
        if os.environ.get("ATG_FRESH_DB") == "1":
            _reset_db_file(config.DB_PATH)
        self.db = Database(config.DB_PATH)
        self.world = World()
        self.battle = BattleBoard()
        # M14 team runtime registries (ephemeral; the DB tables carry the
        # durable team/member/apply/copy-session state).
        self.team_invites: dict = {}     # target_char_id -> (team_id, inviter_id)
        self.team_pool: dict = {}        # (goal_id, type) -> {team_id: True}
        self.solo_pool: dict = {}        # (goal_id, type) -> {char_id: 0}
        self.team_copy_sessions: dict = {}  # session -> {team_id, goal_id, goal_type}
        self.real_pvp_queue: list = []   # char_ids in the live 1v1 matching queue
        # char_id -> live Session for players who picked a character but have
        # not necessarily finished world entry (the world.* registry only
        # knows players past enter_map/map_ready, while team pushes must
        # reach a member standing in the map-loading / UI states too).
        self.sessions: dict = {}
        # live TCP connection counter (gate + game hops), for MAX_ONLINE.
        self._conn_count = 0
        self.handlers = Handlers(self)
        env_ip = config.ADVERTISE_IP or advertise_ip
        # default: whatever IP the client used to reach the login gate. The
        # client resolves the game hop itself when the gate advertises the
        # same host it is already talking to.
        self.advertise_ip = env_ip or ""
        self._session_counter = 0

    def register_session(self, char_id: int, session) -> None:
        self.sessions[char_id] = session

    def unregister_session(self, char_id: int) -> None:
        self.sessions.pop(char_id, None)

    def next_session(self) -> int:
        self._session_counter += 1
        return self._session_counter

    async def dispatch(self, session: Session, msg) -> None:
        if msg.type is None:
            log.warning("frame without type from %s", session.writer.get_extra_info("peername"))
            return
        log.info("recv tag=%s (%s) session=%s", msg.type, P.tag_name(msg.type), msg.session)
        handler = self.handlers.map.get(msg.type)
        if handler is None:
            log.info("unhandled protocol tag %s (%s) session=%s",
                     msg.type, P.tag_name(msg.type), msg.session)
            return
        try:
            await handler(session, msg)
        except Exception:
            log.exception("handler error for tag %s", msg.type)

    async def on_disconnect(self, session: Session) -> None:
        # Collect every character this connection speaks for. A gate session
        # that was closed after character_pick/character_create only has
        # pending_world_player / picked_character, never world_player; leaving
        # those in self.sessions made later pushes target a dead socket.
        char_ids = []
        wp = session.world_player
        # the DB may already be closed during test teardown; saving position
        # then is meaningless and sqlite raises on the dead handle
        if wp is not None:
            if not self.db._closed:
                row = self.db.get_character(wp.char_id)
                if row is not None:
                    self.db.save_position(
                        wp.char_id, wp.map_id,
                        wp.pos["x"], wp.pos["y"], wp.pos["z"], wp.pos["o"])
            # only leave the world if this connection still owns the entry
            current = self.world.get_player_anywhere(wp.char_id)
            if current is wp:
                self.world.leave(wp)
            session.world_player = None
            char_ids.append(wp.char_id)
        pending = getattr(session, "pending_world_player", None)
        if pending is not None:
            session.pending_world_player = None
            char_ids.append(pending.char_id)
        picked = getattr(session, "picked_character", None)
        if picked is not None:
            session.picked_character = None
            char_ids.append(picked["id"])
        for char_id in char_ids:
            # never drop a newer connection's registration for this character
            if self.sessions.get(char_id) is session:
                self.unregister_session(char_id)
            # a dropped connection must not stay in the live-pvp queue
            if char_id in self.real_pvp_queue:
                self.real_pvp_queue.remove(char_id)

    def online_count(self) -> int:
        return self._conn_count

    # -- bar-fight notify sweep -------------------------------------------------
    async def _bar_fight_notify_loop(self) -> None:
        """Wake every 30 s and push bar_fight_notify(659) once per activity day
        to online players enrolled for a type-4 bar-fight time activity whose
        window just opened (the client popup's Yes button sends enter_bar_fight).
        """
        from . import economy
        while True:
            await asyncio.sleep(30)
            try:
                self._sweep_bar_fight_notify(economy.day_key())
            except Exception:
                log.exception("bar fight notify sweep failed")

    def _sweep_bar_fight_notify(self, day: str, now: int = None) -> None:
        if now is None:
            now = int(time.time())
        acts = self.handlers.bar_fight_activities()
        for char_id, sess in list(self.sessions.items()):
            for aid, open_ts in acts.items():
                if now < open_ts:
                    continue
                if self.db.get_progress(char_id, "bf_sign_%s" % aid) != day:
                    continue
                key = "bf_notified_%s" % aid
                if self.db.get_progress(char_id, key) == day:
                    continue
                self.db.set_progress(char_id, key, day)
                sess.push(P.BAR_FIGHT_NOTIFY, {0: aid})
                log.info("char %s bar fight %s opened — notified", char_id, aid)

    async def _guild_battle_sweep_loop(self) -> None:
        """Wake every 30 s and resolve any guild-battle round whose window has
        ended (settles bets, awards rank medals, pushes guild_battle_finish_info
        668 to the participating guilds' online members)."""
        while True:
            await asyncio.sleep(30)
            try:
                self.handlers.settle_guild_battle_if_due()
            except Exception:
                log.exception("guild battle sweep failed")

    async def _handle_conn(self, reader: asyncio.StreamReader,
                           writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        log.info("connection from %s", peer)
        self._conn_count += 1
        session = Session(reader, writer, self)
        try:
            await session.run()
        finally:
            self._conn_count -= 1
        log.info("connection closed %s", peer)

    async def start(self) -> None:
        self._notify_task = asyncio.create_task(self._bar_fight_notify_loop())
        self._guild_battle_task = asyncio.create_task(
            self._guild_battle_sweep_loop())
        if config.SINGLE_PORT:
            listener = await asyncio.start_server(
                self._handle_conn, config.BIND_HOST, config.SINGLE_PORT_NUM)
            log.info("single-port mode: listening on %s:%d "
                     "(gate + game on one port)",
                     config.BIND_HOST, config.SINGLE_PORT_NUM)
            async with listener:
                await listener.serve_forever()
            return
        gate = await asyncio.start_server(
            self._handle_conn, config.BIND_HOST, config.GATE_PORT)
        game = await asyncio.start_server(
            self._handle_conn, config.BIND_HOST, config.GAME_PORT)
        log.info("gate listening on %s:%d", config.BIND_HOST, config.GATE_PORT)
        log.info("game listening on %s:%d", config.BIND_HOST, config.GAME_PORT)
        async with gate, game:
            await asyncio.gather(gate.serve_forever(), game.serve_forever())


async def amain() -> None:
    server = GameServer()
    await server.start()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        log.info("shutting down")


if __name__ == "__main__":
    main()
