"""Wild boss ("raid boss") and survive (battle-royale survival) handlers.

Implemented strictly from the decompiled APK's real tag flow
(research/notes/protocol_tags.json + Protocol.cs):

Wild boss (open-world raid boss with a shared HP pool):
    request_wild_boss_info (200)  -> ret_request_wild_boss_info (605)
    enter_wild_boss (201)         -> joins the fight; boss hp/attack pushed
    (boss damage is reported through the standard combat tags:
    attack_local_npc / local_npc_die against the boss npc id)

Survive (survival battle with a timed assault; finish report pays out):
    request_survive_top (245)     -> ret_request_survive_top (636): leaderboard
    enter_survive_batttle (246)   -> spawns the survive npc wave + countdown
    survive_battle_finish (637)   -> client-confirmed run end; pays rewards
    (top list stored per character in progress: survive_best)

Field layouts for these messages have no surviving SprotoType classes in the
decompiled dump, so the bodies follow the same conventions used by the rest
of this server (documented as provisional in research/server/README.md).
"""

import asyncio
import logging
import time

from . import config
from . import economy
from . import game_data as GD
from . import protocol as P
from . import sproto
from . import world as W
from .session import Session

log = logging.getLogger("atg.handlers.wild")


class WildHandlersMixin:
    """Mixin added onto Handlers; uses self.server, self._require_char."""

    # ------------------------------------------------------------------
    # wild boss (raid boss)
    # ------------------------------------------------------------------
    def _boss_npc(self, map_id: str):
        """The live wild boss for a map, spawned on demand."""
        boss = self.server.world.bosses.get(map_id)
        if boss is None or boss.dead:
            kind = economy.WILD_BOSS["kind"]
            boss = W.WorldNpc(kind, map_id, dict(economy.WILD_BOSS["spawn"]))
            self.server.world.npcs.setdefault(map_id, {})[boss.npc_id] = boss
            self.server.world.bosses[map_id] = boss
        return boss

    def _wild_boss_slot(self, row: dict) -> int:
        """The index of the currently-open daily wild-boss window for a row,
        or -1 when every window is closed (client hides those rows)."""
        import time
        starts = (row.get("StartTime") or "").split("#")
        starts = [int(x) for x in starts if str(x).strip().isdigit()]
        try:
            duration = int(row.get("DurationTime") or 0)
        except (TypeError, ValueError):
            duration = 0
        now = int(time.time()) % 86400
        for i, s in enumerate(starts):
            if s <= now < s + max(duration, 60):
                return i
        return -1

    async def h_request_wild_boss_info(self, s: Session, msg) -> None:
        """request_wild_boss_info -> ret_request_wild_boss_info (605) with an
        activity_info map (keyed by ID). The client's SyncWildBossInfoData
        keeps Type==5 rows whose `next` equals the session count (Time)."""
        row = self._require_char(s)
        if row is None:
            # one-way: the client decodes a 605 reply as
            # ret_request_wild_boss_info.request whose field 0 is an
            # activity_info MAP — send an empty map stream, never an int.
            s.respond(msg, {0: sproto.encode_object_array([])})
            return
        db = self.server.db
        blobs = []
        for bdef in (economy.GD.game_tables().get("WildBossData") or []):
            bid = str(bdef.get("ID") or "")
            # Skip category header rows ("PVE-BOSS" / "PVP-BOSS"): the
            # client's DataReader.LoadTable only keeps rows marked with '*',
            # so GetWildBossDataByID("PVE-BOSS") returns null and
            # SyncWildBossInfoData dereferences .PVP on it (NullReference
            # when opening the boss panel). Only real numeric data rows with
            # an explicit Type belong on the wire.
            if not bid.isdigit():
                continue
            if str(bdef.get("Type") or "") != "5":
                continue
            if str(bdef.get("PVP") or "") != "0":
                continue
            typ = int(bdef.get("Type") or 5)
            nxt = self._wild_boss_slot(bdef)
            state = 1 if nxt >= 0 else 0
            boss_key = "_".join(["wild", str(bdef.get("ID"))])
            dead = db.get_progress(row["id"], boss_key)
            blobs.append(P.encode_activity_info(
                str(bdef.get("ID")), cur_num=0, typ=typ,
                state=(0 if dead else state), sign=0,
                time=int(bdef.get("DurationTime") or 0), nxt=nxt))
        # activity_info is a map keyed by ID => consecutive (len+object) stream
        s.push(P.RET_REQUEST_WILD_BOSS_INFO,
               {0: sproto.encode_object_array(blobs)})

    async def h_enter_wild_boss(self, s: Session, msg) -> None:
        """enter_wild_boss -> sync the boss state to the entering player."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: ""})
            return
        if s.world_player is None:
            s.respond(msg, {0: ""})
            return
        map_id = s.world_player.map_id
        boss = self._boss_npc(map_id)
        kind_def = economy.NPC_KINDS[economy.WILD_BOSS["kind"]]
        # seed the boss's damage board (polled via
        # request_battle_info/ret_battle_info every 2 s while in the map)
        boss_id = str(msg.body.get(0) or "")
        s.battle_key = ("wild", boss_id)      # the boss fight stays on the map
        s.battle_targets = {boss.npc_id}      # boss kills credit the board
        self.server.battle.enter("wild", boss_id, row["id"], row["name"],
                                 end_time=int(time.time())
                                 + economy.WILD_BOSS["countdown"])
        # reply through enter_wild_boss.request's ONLY field (ID string): the
        # client decodes every 201 frame with that request class, so an int
        # status at tag 0 made read_string() throw and desync the session
        s.respond(msg, {0: boss_id})
        s.push(P.NPC_CREATE, {0: boss.blob()})
        s.push(P.COUNT_DOWN, {0: economy.WILD_BOSS["countdown"]})
        log.info("char %s entered wild boss %s (hp %d/%d)",
                 row["name"], kind_def["name"], boss.hp, boss.max_hp)

    # ------------------------------------------------------------------
    # survive (survival assault mode)
    # ------------------------------------------------------------------
    async def h_request_survive_top(self, s: Session, msg) -> None:
        """request_survive_top -> ret_request_survive_top (636):
        {score_infos list<score_info>, my_rank, my_score, end_time}."""
        row = self._require_char(s)
        if row is None:
            # one-way: the client decodes a 636 reply as
            # ret_request_survive_top.request whose field 0 is a
            # score_infos obj-list — send an empty list, never an int.
            s.respond(msg, {0: sproto.encode_object_array([]), 1: 0, 2: 0,
                            3: 0})
            return
        db = self.server.db
        entries = db.top_survive_scores()
        rank, best = db.survive_best_rank(row["id"])
        blobs = [P.encode_score_info(e["char_id"], e["name"], e["best"])
                 for e in entries]
        s.push(P.RET_REQUEST_SURVIVE_TOP, {
            0: sproto.encode_object_array(blobs),
            1: rank, 2: best,
            3: economy.SURVIVE.get("end_time", 0),
        })

    async def h_enter_survive_battle(self, s: Session, msg) -> None:
        """enter_survive_batttle {id(0), floor(1), type(2)} -> spawn the wave.

        SurvivalBattleSceneManager uses the decompiled request class
        (id is the copy/activity STRING, floor is the floor being entered,
        type marks the SurvivalBattle2 sub-mode). The server respawns the
        escalating wave for that floor and pushes the run countdown; the run
        is finalized by _survive_end when the time elapses (the client never
        sends survive_battle_finish back — it renders that push's info text
        and leaves via leave_copy_scene on OK).
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: ""})
            return
        survive_id = str(msg.body.get(0) or "")
        floor = int(msg.body.get(1, 0) or 0)
        survive_type = int(msg.body.get(2, 0) or 0)
        # The survive scene is its OWN map (1101/1102, Param1 -> the
        # SurviveBattleData row; SurvivalBattleSceneManager reads
        # CurrentMapInofData.Param1 on init to find its monster/scores), so
        # the server must hand the player off to it or the entry expires as a
        # silent no-op.
        srow = next((r for r in (GD.game_tables().get("SurviveBattleData") or [])
                     if r.get("ID") == survive_id), None)
        map_id = str(srow.get("MapID") or "1101") if srow else "1101"
        wp = s.world_player
        old_map = None
        if wp is not None:
            old_map = wp.map_id
            self.server.world.leave(wp)
            if not s.in_copy_scene:
                s.copy_return_map = old_map
                s.copy_return_pos = dict(wp.pos) if isinstance(wp.pos, dict) \
                    else wp.pos
            s.in_copy_scene = True
            wp.map_id = map_id
            wp.pos = {"x": 400, "y": 0, "z": 400, "o": 0}
            self.server.db.save_position(
                row["id"], map_id, 400, 0, 400, 0)
            self.server.world.join(wp)
        # floor 0 -> thugs, deeper floors add enforcers/bruisers
        kinds = [1 + min(2, floor // 2) for _ in range(2 + floor)]
        s.copy_scene = {
            "copy_id": -1,                      # -1 marks a survive run
            "survive_id": survive_id,
            "survive_floor": floor,
            "survive_map": map_id,
            "wave": 0,
            "waves": [kinds],                   # single live wave
            "reward": economy.SURVIVE["reward"],
            "npc_ids": [],
        }
        if s.survive_end_task is not None:
            s.survive_end_task.cancel()         # a fresh entry replaces the run
        # reply through enter_survive_batttle.request ({id(s,0), floor(i,1),
        # type(i,2)}) — the client decodes every 246 frame with it, so an int
        # at tag 0 made read_string() throw and desync the session
        s.respond(msg, {0: survive_id, 1: floor, 2: survive_type})
        if wp is not None and map_id in GD.map_ids():
            # scene handoff — mirror the scuffle/copy entry (the client
            # buffers the world-entry pushes until the new scene is ready).
            s.pending_world_player = wp
            s.push(P.ENTER_MAP, {0: wp.map_id, 1: 0, 2: config.LINE_COUNT})
            self._push_main_player_create(s, wp)
            for other in self.server.world.others(map_id, row["id"]):
                s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
            for npc in self.server.world.npcs_in(map_id):
                s.push(P.NPC_CREATE, {0: npc.blob()})
            self.server.world.broadcast_raw(
                map_id, P.AOI_ADD, W.encode_aoi_add(wp),
                exclude=row["id"])
        await self._push_copy_wave(s)
        s.push(P.COUNT_DOWN, {0: int(economy.SURVIVE["countdown"])})
        s.survive_end_task = asyncio.create_task(
            self._survive_end(s, row["name"], row["id"], floor))
        log.info("char %s entered survive battle floor %d id=%s type=%s (map %s from %s)",
                 row["name"], floor, survive_id,
                 msg.body.get(2, 0), map_id, old_map)

    async def _survive_end(self, s: Session, name: str,
                           char_id: int, floor: int) -> None:
        """Wait out the survive countdown, then finalize the run.

        The client never acknowledges the end: when the time elapses the
        server pays the scaled reward, records the best floor and pushes
        survive_battle_finish {info} so the result box can render. A session
        that left the scene or disconnected is skipped silently.
        """
        try:
            await asyncio.sleep(economy.SURVIVE["countdown"])
        except asyncio.CancelledError:
            return
        if s.closed or s.copy_scene is None or \
                s.copy_scene.get("copy_id") != -1:
            return
        db = self.server.db
        floor = s.copy_scene.get("survive_floor") or floor
        s.copy_scene = None
        prev = db.get_progress(char_id, "survive_best") or 0
        # a run that ends on floor 0 still counts as having played, so the
        # row is written even when the best does not change
        best = floor if floor > prev else prev
        db.set_progress(char_id, "survive_best", best)
        reward = {
            "gold": economy.SURVIVE["reward"]["gold"] * max(1, floor),
            "exp": economy.SURVIVE["reward"]["exp"] * max(1, floor),
        }
        db.add_currency(char_id, economy.CURRENCY_GOLD, reward["gold"])
        db.add_exp(char_id, reward["exp"])
        # survive_battle_finish.request carries ONLY info (string); the client
        # renders it with GetServerDictionaryString, so a plain readable
        # string (no leading '#') is shown verbatim.
        s.push(P.SURVIVE_BATTLE_FINISH, {0: "survive finish floor %d" % floor})
        s.push(P.SHOW_REWARD_ITEMS_TIPS,
               P.encode_reward_tips([(1001, reward["gold"])]))
        self._bump_daily_active(char_id, 18)     # DAILY_ACTIVE_TYPE.SURVIVE
        log.info("char %s survive finished floor %d (best %d)",
                 name, floor, best)
