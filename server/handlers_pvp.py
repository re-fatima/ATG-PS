"""Extended handlers: copy scenes (dungeons), rank PvP ladder, tower climb,
slot machine, map/line/teleport helpers and misc client progress tags.

Implemented from the decompiled client's real tag flow (see
research/notes/protocol_tags.json):

* copy scenes:  enter_copy_scene(107) -> npc_create pushes + count_down(553)
                single_copy_scene_npc_die(127) -> next_wave(515) ... ->
                copy result rewards
* rank pvp:     request_random_rank_pvp_opponent(133) -> rank_pvp_start(547)
                -> rank_pvp_player_attack(136) / rank_pvp_other_player_die(137)
                -> tiantti_result(551), syn_rank_pvp_data(541),
                top list(134/543), win-count rewards(157)
* tower:        request/enter_tower_copy_info(202/204) -> continue(205) ->
                grant_tower_reward(203), tower_reset(230), wipe_out(208)
* slot machine: request_slot_info(242) -> spin_slot(243) ->
                request_slot_sum_reward(244)

Field layouts without surviving SprotoType classes are provisional, as
documented in research/server/README.md.
"""

import logging
import random
import time
import uuid

from . import config
from . import economy
from . import game_data as GD
from . import protocol as P
from . import sproto
from . import world as W
from .session import Session

log = logging.getLogger("atg.handlers.pvp")


class PvpHandlersMixin:
    """Mixin added onto Handlers; uses self.server, self._require_char."""

    # ------------------------------------------------------------------
    # copy scenes / dungeons (wave-based PvE instances)
    # ------------------------------------------------------------------
    def _copy_state(self, s: Session):
        return getattr(s, "copy_scene", None)

    async def h_enter_copy_scene(self, s: Session, msg) -> None:
        """enter_copy_scene {mapInfoId(0 string), reaminItem(1)} -> wave 1.

        The client runs the fight; the server tracks wave progress and pays
        per-kill exp/gold on single_copy_scene_npc_die. enter_copy_scene has
        NO response class and NO NetReceiver handler on the v235 client — it
        is a pure one-way request (Send<T>(req), no session), so the "reply"
        must be a session-less push burst (npc_create/count_down), NEVER an
        echoed-session frame or a tag-107 frame (the client's sproto would
        decode it as enter_copy_scene.request and overrun on the int errno
        field 0 vs its string mapInfoId).
        """
        row = self._require_char(s)
        if row is None:
            return
        # mapInfoId is a STRING on the wire (SprotoType.enter_copy_scene)
        copy_id = self._int(msg.body.get(0))
        cdef = economy.COPY_SCENES.get(copy_id)
        if cdef is None:
            log.info("copy entry rejected: %s unknown copy scene %s",
                     row["name"], copy_id)
            return
        lvl = self.server.db.get_level(row["id"])
        if (cdef.get("min_level") or 0) and lvl < cdef["min_level"]:
            log.info("copy entry rejected: %s below copy %s level gate",
                     row["name"], copy_id)
            return
        if cdef.get("max_level") and lvl > cdef["max_level"]:
            log.info("copy entry rejected: %s above copy %s level gate",
                     row["name"], copy_id)
            return
        db = self.server.db
        char_id = row["id"]
        # entering consumes one of today's MaxPlayNum attempts (the client
        # decrements its local CurNum after the ack; keep the server copy too)
        day = economy.day_key()
        used_key = "copy_used_%d_%s" % (copy_id, day)
        used = db.get_progress(char_id, used_key)
        db.set_progress(char_id, used_key, used + 1)
        # A real CopySceneData row drives a LOCAL scene map (the client
        # self-spawns the copy's npcs from SneakingMissionData/scene props and
        # reports every kill via single_copy_scene_npc_die with whatever
        # ServerId the local UUID engine gave it). The two legacy dev rows
        # (1, 2) have no MapId/SubType, so they keep the server-npc wave flow.
        local = bool(cdef.get("sub_type")) and \
            cdef.get("map_id") in GD.map_ids()
        s.copy_scene = {
            "copy_id": copy_id,
            "wave": 0,
            "waves": cdef["waves"],
            "reward": cdef["reward"],
            "npc_ids": [],
            "local": local,
            "map_id": cdef.get("map_id") or str(copy_id),
        }
        # Scene handoff: enter_copy_scene is a one-way Send<T> with no
        # response class. The ONLY way the client leaves the city is the same
        # enter_map(503) + main_player_create(504) pair the world entry and
        # enter_new_map use (the map's MapType picks the copy SceneManager
        # via GameManager.LoadScenneManager, e.g. CASH_DAILY_COPY ->
        # CashSneakingSceneManager); npc_create/count_down/money-reward are
        # buffered by the client and land in the copy scene after it loads.
        # Without enter_map CopySceneChange expires at 10 s and the entry is a
        # silent no-op — the "activities listed but cash stage never starts".
        wp = s.world_player
        if wp is not None and s.copy_scene["map_id"] in GD.map_ids():
            if not s.in_copy_scene:
                # remember where the player must return when the copy ends
                # (leave_copy_scene / copy repeat); wp.map_id is about to be
                # overwritten with the copy map.
                s.copy_return_map = wp.map_id
                s.copy_return_pos = dict(wp.pos) if isinstance(wp.pos, dict) \
                    else wp.pos
            s.in_copy_scene = True
            wp.map_id = s.copy_scene["map_id"]
            wp.line_index = 0
            # route the post-scene model map_ready away from h_map_ready's
            # from_db path (which would re-kick the whole world entry)
            s.pending_world_player = wp
            s.push(P.ENTER_MAP, {0: wp.map_id, 1: 0, 2: config.LINE_COUNT})
            self._push_main_player_create(s, wp)
        await self._push_copy_wave(s)
        s.push(P.COUNT_DOWN, {0: cdef["countdown"]})
        self._push_money_copy_reward(s, cdef)
        log.info("char %s entered copy scene %s%s", row["name"], copy_id,
                 " (local)" if local else "")

    async def _push_copy_wave(self, s: Session) -> None:
        """Spawn the next wave's NPCs as npc_create pushes."""
        state = self._copy_state(s)
        if state is None or state["wave"] >= len(state["waves"]):
            return
        kinds = state["waves"][state["wave"]]
        state["npc_ids"] = []
        state["wave_remaining"] = len(kinds)
        state["kills_wave"] = 0          # fresh wave resets the panel counter
        state.setdefault("kills_total", 0)
        for kind in kinds:
            npc = W.WorldNpc(kind, "copy_%d" % state["copy_id"],
                             {"x": 400, "y": 0, "z": 400, "o": 0})
            state["npc_ids"].append(npc.npc_id)
            self.server.world.npcs.setdefault(npc.map_id, {})[npc.npc_id] = npc
            s.push(P.NPC_CREATE, {0: npc.blob()})
        state["wave"] += 1
        cdef = economy.COPY_SCENES.get(state["copy_id"])
        if cdef is not None:
            self._push_exp_copy_info(s, cdef)

    def _push_money_copy_reward(self, s: Session, cdef: dict) -> None:
        """notice_money_copy_reward(615) for the gold "cash" copies
        (sub_type 11 — CashCopyScene). The client's handler sets
        SceneManager.CurSceneReward from items[0].itemCount, which every
        mob in the scene then drops as gold scaled by damage dealt
        (ObjNPC), so it must ride the copy start.
        """
        if int(cdef.get("sub_type", 0)) != 11:
            return
        reward = cdef.get("reward") or {}
        gold = reward.get("gold", 0)
        s.push(P.NOTICE_MONEY_COPY_REWARD,
               {0: sproto.encode_object_array(
                   [P.encode_reward_item(1001, gold)])})

    def _exp_wave_progress(self, s: Session, drow: dict) -> tuple:
        """(index, groups_cleared) for the active EXP wave.

        `copy_scene.wave` counts flattened waves (0 before the first spawn, 1
        while the first wave runs, …), and the ladder is GroupCount groups of
        WaveCount waves — so the wave-within-group and the group tally fall
        straight out of it.
        """
        wc = max(1, int(drow.get("WaveCount") or 1))
        flat = max(0, int(s.copy_scene.get("wave", 0)) - 1)
        return flat % wc, flat // wc

    def _push_exp_copy_info(self, s: Session, cdef: dict) -> None:
        """notice_copy_scene_info(683) for EXP copies (sub_type 12): the
        client's ExpBattleInfoRootLogic.UpdateInfo renders the battle panel
        from it (WaveLabel = parm1/GroupCount, EnemyLabel = parm2/
        (GetWaveEnemyNum(index)*WaveCount), AllKillLabel = parm3/total), with
        the time field as a server clock (server-seconds left on the group).
        The DailyExpData id is the copy's map id (223-229). Re-pushed on
        every kill and wave advance so the counters tick live.
        """
        if int(cdef.get("sub_type", 0)) != 12:
            return
        drow = next((r for r in GD.game_tables().get("DailyExpData", [])
                     if r.get("ID") == s.copy_scene["map_id"]), None)
        if drow is None:
            return
        group_time = max(1, int(drow.get("GroupTime") or 60))
        index, groups = self._exp_wave_progress(s, drow)
        s.push(P.NOTICE_COPY_SCENE_INFO, {
            0: drow["ID"],              # id: DailyExpData row
            1: index,                   # index: wave within the group
            2: int(time.time()) + group_time,   # time: group deadline
            3: groups,                  # parm1: groups cleared
            4: s.copy_scene.get("kills_wave", 0),   # parm2: kills this wave
            5: s.copy_scene.get("kills_total", 0),  # parm3: total kills
        })

    def _scuffle_def(self):
        """(ScuffleData row, CopySceneData row) for the violent-street PVP copy."""
        tables = GD.game_tables()
        srow = next((r for r in tables.get("ScuffleData") or []
                     if str(r.get("ID")) == "1201"), None)
        crow = next((r for r in tables.get("CopySceneData") or []
                     if str(r.get("ID")) == "1201"), None)
        return srow, crow

    async def h_enter_scuffle_batttle(self, s: Session, msg) -> None:
        """enter_scuffle_batttle {ID(0), floor(1)} — violent-street PVP map.

        ScuffleAreaInfoRoot.OnClickBtn / DailyCopyUIRootLogic send it with
        CopySceneChange=true; floor 0 = MapId 1201, floor 1 = MapId2 1202
        (ScuffleData). The zone is a real open PVP map (MaxPlayer 50) so the
        server ports the player there like any map switch; the daily panel's
        CurNum (MaxPlayNum 10) is decremented on entry.
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        srow, crow = self._scuffle_def()
        if srow is None or crow is None:
            self._ack(s, msg, 2)              # unknown scuffle copy
            return
        copy_id = str(msg.body.get(0, ""))
        if copy_id != "1201":
            self._ack(s, msg, 2)
            return
        floor = int(msg.body.get(1, 0) or 0)
        map_id = str(srow.get("MapID2") if floor == 1 else srow.get("MapID"))
        db = self.server.db
        char_id = row["id"]
        lvl = db.get_level(char_id)
        mn, mx = int(crow.get("MinLevel") or 0), int(crow.get("MaxLevel") or 0)
        if not (mn <= lvl <= mx):
            self._ack(s, msg, 3)              # outside the level gate
            return
        day = economy.day_key()
        used_key = "scuffle_used_%s" % day
        used = db.get_progress(char_id, used_key)
        max_play = int(crow.get("MaxPlayNum") or 10)
        if used >= max_play:
            self._ack(s, msg, 4)              # daily attempts exhausted
            return
        db.set_progress(char_id, used_key, used + 1)
        wp = s.world_player
        if wp is None:
            self._ack(s, msg, 1)
            return
        old_map = wp.map_id
        self.server.world.leave(wp)
        if not s.in_copy_scene:
            # remember the origin so leave_copy_scene can warp the player
            # back out of the scuffle scene (same catch as copy scenes).
            s.copy_return_map = old_map
            s.copy_return_pos = dict(wp.pos) if isinstance(wp.pos, dict) \
                else wp.pos
        s.in_copy_scene = True
        wp.map_id = map_id
        wp.pos = {"x": 400, "y": 0, "z": 400, "o": 0}
        self.server.db.save_position(char_id, map_id, 400, 0, 400, 0)
        self.server.world.join(wp)
        # reply through enter_scuffle_batttle.request ({ID(s,0), floor(i,1)}):
        # the client decodes every 273 frame with that request class.
        s.respond(msg, {0: copy_id, 1: floor})
        # The scuffle is its own scene (FB_duoPai_1/2; ScuffleAreaSceneManager
        # reads CurrentMapInofData on init) and the UI sets CopySceneChange=true
        # meaning it expects the server to switch scenes — without this
        # enter_map the change expires and the entry is a silent no-op.
        s.pending_world_player = wp
        s.push(P.ENTER_MAP, {0: wp.map_id, 1: 0, 2: config.LINE_COUNT})
        self._push_main_player_create(s, wp)
        for other in self.server.world.others(map_id, char_id):
            s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
        for npc in self.server.world.npcs_in(map_id):
            s.push(P.NPC_CREATE, {0: npc.blob()})
        self.server.world.broadcast_raw(map_id, P.AOI_ADD,
                                    	W.encode_aoi_add(wp),
                                    exclude=char_id)
        self._spawn_online_target(s, map_id, char_id)
        self._bump_daily_active(char_id, 16)  # DAILY_ACTIVE_TYPE.SCUFFLE_AREA
        log.info("char %s entered scuffle %s floor %d (map %s, was %s)",
                 row["name"], copy_id, floor, map_id, old_map)

    def _spawn_online_target(self, s: Session, map_id: str,
                             char_id: int) -> None:
        """Spawn the accepted online mission's target NPC inside the scuffle.

        The mission asks for a real NpcData row (41011 etc. on map 1201,
        42031 on 1202); without it the copy scene is empty and the kill count
        can never advance. The target stays spawned (dead corpses lazily
        respawn on the next attack) so a 100-kill mission stays grindable.
        """
        om = self._online_mission_state(s, char_id)
        if not om or om["state"] != 1:
            return
        target = economy.online_mission_target(om["online_id"])
        tmap = economy.online_mission_map(om["online_id"])
        if not target or str(tmap) != str(map_id):
            return
        try:
            kind = economy.npc_kind_for_row(target)
        except KeyError:
            return
        key = int(kind["npcdataid"])
        for npc in self.server.world.npcs_in(map_id):
            if npc.kind == key and not npc.dead:
                return                        # already on the map
        npc = self.server.world.spawn_npc(
            key, map_id, {"x": 460, "y": 0, "z": 440, "o": 0})
        blob = {0: npc.blob()}
        s.push(P.NPC_CREATE, blob)
        self.server.world.broadcast(map_id, P.NPC_CREATE, blob,
                                    exclude=char_id)

    async def h_ask_pickup_item(self, s: Session, msg) -> None:
        """ask_pickup_item {serverId(0)} — collect a ground drop.

        SprotoType.ask_pickup_item is registered by the client (Protocol.cs,
        tag 119, SetRequest) but has no decompiled send site in this build;
        the server's open-world kill grant already pays the killer directly,
        so a pickup is a fire-and-forget ack. Walking over a dead NPC's
        drop broadcasts nothing extra — the item is already in the bag.
        """
        wp = s.world_player
        if wp is None:
            return
        server_id = self._int(msg.body.get(0))
        npc = self.server.world.npcs.get(wp.map_id, {}).get(server_id)
        log.info("char %d picked up drop %s (npc corpse %s, map %s)",
                 wp.char_id, server_id,
                 npc.kind if npc is not None else None, wp.map_id)

    async def h_single_copy_scene_npc_die(self, s: Session, msg) -> None:
        """Client-confirmed NPC kill inside a copy scene (tag 127).

        body {characterId(0), npcdataid(1 STRING), pos_x(2), pos_z(3),
        type(4)}; pays half the open-world kill payout per kill and advances
        to the next wave when the current one is cleared.
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        # single_copy_scene_npc_die.request: characterId(0) = the NPC's
        # ServerId (npc_attribute.id as pushed — the WorldNpc.npc_id),
        # npcdataid(1 STRING) = the NpcData row id (== kind), pos_x(2),
        # pos_z(3), type(4). The client reports the SERVER id on field 0
        # (CashSneakingSceneManager: request.characterId = objNPC.ServerId,
        # request.npcdataid = objNPC.NPCDataID), so the wave membership
        # check must key on field 0, NOT field 1 (a kind string that never
        # matches any WorldNpc.npc_id — that rejected every copy kill and
        # froze the copy at wave 1).
        npc_id = self._int(msg.body.get(0))
        kind_str = str(msg.body.get(1) or "")
        state = self._copy_state(s)
        if state is None:
            s.respond(msg, {0: 2})
            return
        # Server-npc waves (legacy dev copies 1/2): the reported characterId
        # must be one of the WorldNpc ids we pushed (the doc below). Real
        # local copies (cash/exp/equip — the client self-spawns from the
        # scene and reports objNPC.ServerId, a client UUID) accept ANY kill;
        # the wave_remaining counter drives progression instead.
        is_local = bool(state.get("local"))
        if not (is_local or npc_id in state["npc_ids"]):
            s.respond(msg, {0: 2})
            return
        if npc_id in state["npc_ids"]:
            state["npc_ids"].remove(npc_id)
        if is_local:
            state["wave_remaining"] = max(
                0, state.get("wave_remaining", 1) - 1)
        db = self.server.db
        # bar-fight (copy_id -2): credit the killer on the fight's damage
        # board with the killed NPC's real HP (the board is polled every 2 s
        # by request_battle_info -> ret_battle_info)
        if state.get("copy_id") == -2:
            for npc_map in self.server.world.npcs.values():
                npc = npc_map.get(npc_id)
                if npc is not None:
                    self.server.battle.add_damage(
                        "bar", state.get("bar_aid", ""), char_id,
                        row["name"], npc.max_hp or 0)
                    self.server.battle.set_last_kill(
                        "bar", state.get("bar_aid", ""), row["name"])
                    break
        # Payout keys on the reported NpcData id (npcdataid) so a real copy
        # mob pays its own row's gold/exp; unknown kinds fall back to kind 1.
        kind_id = int(kind_str) if kind_str.isdigit() else None
        kind_def = economy.NPC_KINDS.get(kind_id, economy.NPC_KINDS.get(1, {}))
        db.add_currency(char_id, economy.CURRENCY_GOLD,
                        kind_def.get("gold", 80) // 2)
        exp = kind_def.get("exp", 40) // 2
        level, exp_left = db.add_exp(char_id, exp)
        hp, max_hp = db.get_hp(char_id)
        s.respond(msg, {0: 0})
        s.push_raw(P.AOI_UPDATE_ATTRIBUTE, P.encode_aoi_update_attribute(
            char_id, hp, exp_left, level, max_hp))
        self._sync_backpack(s, char_id)
        # live EXP-panel ticks: every accepted kill advances parm2/parm3 so
        # ExpBattleInfoRootLogic's kill labels count up during the run.
        cdef = economy.COPY_SCENES.get(state["copy_id"])
        if cdef is not None and int(cdef.get("sub_type", 0)) == 12:
            state["kills_wave"] = state.get("kills_wave", 0) + 1
            state["kills_total"] = state.get("kills_total", 0) + 1
            self._push_exp_copy_info(s, cdef)
        # wave cleared -> push the next one (or finish). Survive runs
        # (copy_id -1) never auto-complete: the client reports its own floor
        # progression via enter_survive_batttle and the run's finish is
        # concluded by its countdown timer (survive_end_task).
        is_survive = state.get("copy_id") == -1
        remaining = state.get("wave_remaining", 0)
        cleared = (not state["npc_ids"]) if not is_local else remaining <= 0
        if cleared:
            if state["wave"] < len(state["waves"]):
                s.push(P.NEXT_WAVE, {0: state["wave"] + 1})
                await self._push_copy_wave(s)
            elif not is_survive:
                best = db.get_progress(char_id,
                                       "copy_best_%d" % state["copy_id"])
                if best < len(state["waves"]):
                    db.set_progress(char_id,
                                    "copy_best_%d" % state["copy_id"],
                                    len(state["waves"]))
                await self._grant_copy_reward(s, state["reward"])
                # live single-copy refresh (update_copyscene_info) so the
                # panel's BestGrade/CurNum re-render without a full re-ask
                cdef = economy.COPY_SCENES.get(state["copy_id"])
                if cdef is not None:
                    s.push(P.UPDATE_COPYSCENE_INFO, {0: self._copyscenes_info_blob(
                        s, char_id, state["copy_id"], cdef)})
                    # copy_scene_result(552) closes the wait box and opens the
                    # reward page (StarRewardPage for a daily win) — the frame
                    # the client's copy_scene_result_handler keys on.
                    self._push_copy_result(s, state["copy_id"], cdef, win=True)
                s.copy_scene = None

    async def h_leave_copy_scene(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        return_map = getattr(s, "copy_return_map", None)
        return_pos = getattr(s, "copy_return_pos", None)
        wp = s.world_player
        s.copy_scene = None
        s.in_copy_scene = False
        s.copy_return_map = None
        s.copy_return_pos = None
        if s.survive_end_task is not None:
            s.survive_end_task.cancel()      # early quit: no finish payout
            s.survive_end_task = None
        s.respond(msg, {0: 0})
        # The client's leave_copy_scene has NO NetReceiver handler and the
        # reward/copy-fail page never sends enter_new_map — the ONLY way it
        # gets back to the city after a copy is enter_map(503), the same
        # scene handoff as the entry.
        if wp is not None and return_map and return_map in GD.map_ids():
            # scene-switch entries (scuffle/survive/shop interiors) left the
            # origin roster and joined the copy map, so re-register on the
            # way out; in-place copies were never moved, so this is a no-op.
            self.server.world.leave(wp)
            wp.map_id = return_map
            if return_pos:
                wp.pos = return_pos
            self.server.world.join(wp)
            s.pending_world_player = wp
            s.push(P.ENTER_MAP, {0: wp.map_id, 1: wp.line_index or 0,
                                 2: config.LINE_COUNT})
            self._push_main_player_create(s, wp)
            for other in self.server.world.others(return_map, row["id"]):
                s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
            self.server.world.broadcast_raw(return_map, P.AOI_ADD,
                                            W.encode_aoi_add(wp),
                                            exclude=row["id"])
            log.info("char %s returned from copy to map %s", row["name"],
                     return_map)

    async def h_ask_copyscenes_info(self, s: Session, msg) -> None:
        """sync_copyscenes_info: per copy {copy_id(0), best_wave(1), done(2)}."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        s.respond(msg, {0: sproto.encode_object_array(
            await self._copyscenes_info_blobs(s, row["id"]))})

    async def _copyscenes_info_blobs(self, s: Session, char_id: int):
        blobs = []
        for copy_id, cdef in economy.COPY_SCENES.items():
            blobs.append(self._copyscenes_info_blob(s, char_id,
                                                    copy_id, cdef))
        return blobs

    def _copyscenes_info_blob(self, s: Session, char_id: int,
                              copy_id, cdef) -> bytes:
        """One `copyscene_info` object per CopySceneData row.

        Wire fields (analysis/SprotoType/copyscene_info.cs):
        0 ID string, 1 CurNum (remaining daily attempts), 2 BestGrade (stars),
        3 Type (1 = daily), 4 str, 5 enable, 6 state. The daily panel
        (CopyInfoData.SyncCopyInfo) only maps entries with enable=1 and the
        wipe button needs BestGrade >= 3, so a clear marks 3 stars and the
        level gate hides copies the player can't enter yet.
        """
        db = self.server.db
        used = db.get_progress(char_id, "copy_used_%d_%s"
                               % (copy_id, economy.day_key()))
        remain = max(0, (cdef.get("max_players") or 3) - used)
        lvl = db.get_level(char_id)
        in_level = ((not cdef.get("min_level") or lvl >= cdef["min_level"])
                    and (not cdef.get("max_level") or lvl <= cdef["max_level"]))
        # car copies (CopySceneData SubType 7) reuse BestGrade as a
        # centisecond run time (CarChaseSceneManager reads
        # copyscene_info.BestGrade into mBestTime and splits str into the
        # per-path-point best times); all other copies carry stars.
        if cdef.get("sub_type") == 7:
            best = db.get_progress(char_id, "car_best_%s" % copy_id) or 0
            blob = {
                0: str(copy_id),
                1: remain,
                2: int(best),
                3: 1,
                4: db.get_progress(char_id, "car_path_%s" % copy_id) or "",
                5: 1 if in_level else 0,
                6: 1 if best else 0,
            }
            return sproto.encode_object(blob)
        best = db.get_progress(char_id, "copy_best_%d" % copy_id)
        cleared = best >= len(cdef["waves"])
        blob = {
            0: str(copy_id),
            1: remain,
            2: 3 if cleared else 0,
            3: 1,
            5: 1 if in_level else 0,
            6: 1 if cleared else 0,
        }
        # The scuffle (SubType 20) carries the day's online mission in
        # str(4) + state(6): NewActivityInfoRootLogic.UpdateScuffleInfo reads
        # copyscene_info.str as the OnlineMissionData id and state to choose
        # the Accept/GiveUp/Refresh button, exactly matching the AcceptMission
        # onlineId the accept handler keys on.
        if (economy.ONLINE_MISSIONS
                and str(copy_id) == str(economy.ONLINE_MISSION_COPY_SCENE)):
            om = self._online_mission_state(None, char_id)
            if om is not None:
                blob[4] = om["online_id"]
                blob[6] = om["state"]
        return sproto.encode_object(blob)

    async def h_copy_swipe_out(self, s: Session, msg) -> None:
        """copy_swipe_out {copyInfoId(str), reaminItem}.

        The daily-copy wipe button (DailyCopyUIRootLogic.OnClickWipeOutBtn)
        requires the copy fully cleared (BestGrade) and then asks the server
        to instantly re-clear it. The client has no response class for this
        tag: it closes its wait box 232 in the sync_copyscenes_info handler,
        so we grant the reward, force best=cleared and PUSH the refreshed
        copy list (same body as ask_copyscenes_info).
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        char_id = row["id"]
        db = self.server.db
        copy_id = self._int(msg.body.get(0))
        cdef = economy.COPY_SCENES.get(copy_id)
        if cdef is None:
            self._ack(s, msg, 2)   # unknown copy scene
            return
        best = db.get_progress(char_id, "copy_best_%d" % copy_id)
        if best < len(cdef["waves"]):
            self._ack(s, msg, 3)   # not cleared yet — cannot wipe
            return
        self._ack(s, msg, 0)
        # a wipe consumes one of today's attempts just like a manual clear
        day = economy.day_key()
        used_key = "copy_used_%d_%s" % (copy_id, day)
        used = db.get_progress(char_id, used_key)
        db.set_progress(char_id, used_key, used + 1)
        # wipe = instant re-clear at the same reward as a manual clear
        await self._grant_copy_reward(s, cdef["reward"])
        s.push(P.SYNC_COPYSCENES_INFO, {0: sproto.encode_object_array(
            await self._copyscenes_info_blobs(s, char_id))})
        # copy_scene_result(552) with swipe=1 opens the MissionPassShow reward
        # panel (copy_scene_result_handler win && HasSwipe path) — the equip
        # dungeon wipe's reward display.
        self._push_copy_result(s, copy_id, cdef, win=True, swipe=True)
        log.info("char %s wiped copy %s", row["name"], copy_id)

    async def h_use_skill_buff(self, s: Session, msg) -> None:
        """use_skill_buff {0: List<buff>} — client reports buffs a skill
        applied to {serverId targets}. No relay push exists in the protocol;
        buffs are rendered locally by each client, so the server just records
        the application for audit/debug.
        """
        row = self._require_char(s)
        buffs = msg.body.get(0)
        if row is None or not isinstance(buffs, list):
            # no response class: any reply is decoded as use_skill_buff.request
            # whose field 0 is List<buff> — an int ack there throws
            # "invalid array value" and desyncs the client. Empty body only.
            s.respond(msg, {})
            return
        applied = []
        for blob in buffs:
            try:
                b = sproto.decode_typed(sproto.as_bytes(blob),
                                        {0: "i", 1: "s"})
                applied.append((b.get(0, 0), b.get(1, "")))
            except sproto.SprotoError:
                # malformed buff entry (e.g. a string coerced into the
                # object-array slot): the whole request must still be acked
                # with the EMPTY body, never dropped
                continue
        s.respond(msg, {})
        if applied:
            log.info("char %s applied %d buff(s): %s", row["name"],
                     len(applied), applied[:5])

    async def h_car_chase_result(self, s: Session, msg) -> None:
        """car_chase_result {state(b), param1(time), param2(path#times)} —
        the client's CarChaseSceneManager reports the race result. On a win:
        pay the copy's real reward and push car_copy_result(608) — the frame
        that opens the CarRewardPageRootLogic and calls CompleteMission
        (without it the win animation just sits on the screen). The panel's
        rank slots are -1 (unranked): the client renders the "not ranked"
        branch for them.
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: True})   # car_chase_result.request field 0 = bool
            return
        char_id = row["id"]
        db = self.server.db
        success = bool(msg.body.get(0))
        run_time = self._int(msg.body.get(1, 0))
        path = msg.body.get(2) or ""
        if success and run_time:
            # global best (archival; the copy-aware board below is the
            # authoritative per-copy record)
            best_all = db.get_progress(char_id, "car_chase_best") or 0
            if not best_all or run_time < best_all:
                db.set_progress(char_id, "car_chase_best", run_time)
            state = s.copy_scene
            copy_id = (state or {}).get("copy_id")
            cdef = economy.COPY_SCENES.get(copy_id) if copy_id else None
            if cdef is not None:
                # car copies treat BestGrade as a centisecond run time
                best = db.get_progress(char_id, "car_best_%s" % copy_id) or 0
                new_record = int(not best or run_time < best)
                if new_record:
                    db.set_progress(char_id, "car_best_%s" % copy_id,
                                    run_time)
                    db.set_progress(char_id, "car_path_%s" % copy_id, path)
                items = self._copy_reward_item_blobs(cdef["reward"])
                await self._grant_copy_reward(s, cdef["reward"])
                s.push(P.CAR_COPY_RESULT, {
                    0: True,
                    1: sproto.encode_object_array(items),
                    2: -1,                       # rankPos1 (unranked)
                    3: -1,                       # rankPos2 (unranked)
                    4: run_time,                 # parm = centis time
                    5: new_record,
                    6: str(copy_id),
                })
                s.push(P.UPDATE_COPYSCENE_INFO, {0: self._copyscenes_info_blob(
                    s, char_id, copy_id, cdef)})
        s.respond(msg, {0: False})
        log.info("char %s car chase %s time=%s", row["name"],
                 "win" if success else "lose", run_time)

    async def h_watch_video_info(self, s: Session, msg) -> None:
        """watch_video_info {state} — rewarded-ad finished. Credit the
        ConfigData-style ad reward to the viewer (no response class, so the
        payout rides reward-tips + backpack pushes). Capped per day by the
        same progress-key machinery used for daily pvp.
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        db = self.server.db
        day = economy.day_key()
        watched = db.get_progress(char_id, "ad_day") or 0
        if day != watched:
            db.set_progress(char_id, "ad_day", day)
            db.set_progress(char_id, "ad_watched", 0)
        n = db.get_progress(char_id, "ad_watched") or 0
        cap = economy.VIDEO_REWARD["daily_cap"]
        diamond = economy.VIDEO_REWARD["diamond_per_ad"]
        if n >= cap:
            # ret_watch_video_info(693) {cur,max,every,state}
            s.push(P.RET_WATCH_VIDEO_INFO,
                   {0: n, 1: cap, 2: diamond, 3: 0})
            return
        db.set_progress(char_id, "ad_watched", n + 1)
        db.add_currency(char_id, economy.CURRENCY_DIAMOND, diamond)
        # the client's ret_watch_video_info handler sets the ad counters and,
        # on state==1, posts the "reward released" notice
        s.push(P.RET_WATCH_VIDEO_INFO,
               {0: n + 1, 1: cap, 2: diamond, 3: 1})
        s.push(P.SHOW_REWARD_ITEMS_TIPS,
               P.encode_reward_tips([(1003, diamond)]))
        self._sync_backpack(s, char_id)
        log.info("char %s watched ad #%d (+%d diamond)", row["name"],
                 n + 1, diamond)

    def _special_big_pack_blobs(self, s: Session,
                                char_id: int) -> list[bytes]:
        """BigPackageData rows -> special_big_pack blobs for the pushes.

        Each blob carries the player's per-pack buy state (0 = available;
        1 = bought). The client trusts this state AND filters the list by its
        own SellType, so we ship every eligible row for every panel.
        """
        db = self.server.db
        level = db.get_character(char_id)["level"] or 1
        blobs = []
        for r in (economy.GD.game_tables().get("BigPackageData") or []):
            pack = economy._big_package_row(r)
            if not economy.big_package_shippable(r):
                continue
            if not economy.big_package_eligible(pack, level):
                continue
            state = 1 if db.get_progress(
                char_id, "bigpack_bought_%s" % pack["id"]) else 0
            blobs.append(sproto.encode_object(
                {0: pack["id"], 1: state, 2: 0, 3: 0}))
        return blobs

    async def _push_big_packs(self, s: Session, char_id: int) -> None:
        """Refire the big-pack pushes so the shop panels re-render."""
        blobs = self._special_big_pack_blobs(s, char_id)
        body = sproto.encode_object_array(blobs)
        s.push_raw(P.RET_REQUEST_BIG_PACK,
                   sproto.encode_object({3: body}))
        s.push_raw(P.RET_SPECIAL_BIG_PACK,
                   sproto.encode_object({0: body}))

    async def h_request_big_pack(self, s: Session, msg) -> None:
        """request_big_pack — welfare big-pack list (welfareData.SetBigPack).

        The client opens a 10 s wait box (tag 260) before sending; it is only
        closed by the ret_request_big_pack push, so there is no reply.
        """
        row = self._require_char(s)
        if row is None:
            return
        await self._push_big_packs(s, row["id"])

    async def h_request_special_big_pack(self, s: Session, msg) -> None:
        """request_special_big_pack — mystery-shop / big-sale pack list.

        Same wait-box pattern as request_big_pack: answer via the
        ret_special_big_pack push (tag 274 -> 656), no reply frame.
        """
        row = self._require_char(s)
        if row is None:
            return
        await self._push_big_packs(s, row["id"])

    async def h_buy_big_pack(self, s: Session, msg) -> None:
        """buy_big_pack {ID(str)} — purchase a BigPackageData pack.

        The client (BigPackPageLogic / MysteryShopPageLogic /
        ShopBigSaleRootLogic OnClickBuyBtn) opens a 10 s wait box (tag 272)
        then sends the pack ID; there is no response class, so the payout
        rides SHOW_REWARD_ITEMS_TIPS + SYNC_BACKPACK_ITEM pushes and the page
        refreshes via the ret_request_big_pack / ret_special_big_pack pushes.
        Packs cost PriceType/PriceCost (1=gold bars, 2=diamond) and grant the
        profession-specific item set (XD/QJ/NQ) plus ItemID5.
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        char_id = row["id"]
        db = self.server.db
        raw = msg.body.get(0)
        if raw is None:
            self._ack(s, msg, 2)
            return
        gpack = economy.big_package(self._int(raw))
        if gpack is None:
            self._ack(s, msg, 2)         # unknown pack
            return
        if (not economy.big_package_eligible(gpack, row["level"])
                or not gpack["price_type"] or not gpack["price"]):
            # level/recharge not met, or IAP-only (no currency price): not
            # purchasable through buy_big_pack
            self._ack(s, msg, 2)
            return
        if db.get_progress(char_id, "bigpack_bought_%s" % gpack["id"]):
            self._ack(s, msg, 3)         # already bought
            return
        currency = economy.CURRENCY_BY_PRICE_TYPE.get(
            gpack["price_type"], economy.CURRENCY_DIAMOND)
        cost = gpack["price"]
        if db.get_currency(char_id, currency) < cost:
            self._ack(s, msg, 4)         # not enough currency
            return
        db.add_currency(char_id, currency, -cost)
        db.set_progress(char_id, "bigpack_bought_%s" % gpack["id"], 1)
        self._ack(s, msg, 0)
        self._grant_pack_items(s, char_id,
                               economy.big_package_items(gpack, row["profession"]))
        await self._push_big_packs(s, char_id)
        log.info("char %s bought big pack %s (-%d cur[%s])",
                 row["name"], gpack["id"], cost, currency)

    def _grant_pack_items(self, s: Session, char_id: int, items) -> None:
        """Deduct nothing; grant a reward list (currencies via add_currency)."""
        db = self.server.db
        tips = []
        for item_id, cnt in items:
            if item_id == 1001:
                db.add_currency(char_id, economy.CURRENCY_CASH, cnt)
            elif item_id == 1002:
                db.add_currency(char_id, economy.CURRENCY_INGOT, cnt)
            elif item_id == 1003:
                db.add_currency(char_id, economy.CURRENCY_DIAMOND, cnt)
            else:
                db.add_item(char_id, item_id, cnt)
            tips.append((item_id, cnt))
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(tips))
        self._sync_backpack(s, char_id)

    # ------------------------------------------------------------------
    # IAP purchase + first-buy (commercial grants via ret_commercail_reward)
    # ------------------------------------------------------------------
    # Client flow: GameManager.Billing(sku) starts the store purchase; the
    # Android activity's PurchaseInfoToServerToVerify splits
    # "productId#packageName#token#payload" and posts `check_purchase` (266).
    # The server replies with NOTHING (no response class) and pushes
    # ret_commercail_reward (650), which ret_commercail_reward_handler uses to
    # close the wait box and consume the purchase.
    #
    # CommercailTYPE enum (GameDefine): 0 LEVEL, 1 INVEST, 2 FIRSTBUY,
    # 3 BIGSALE, 4 DAILYBUY, 5 DAILYACTIVE, 6 SHOP, 7 VIP.

    def _commercail_reward_body(self, typ: int, parm2: str, items,
                                state: int = 0,
                                product_id: str = "") -> bytes:
        blobs = sproto.encode_object_array([
            sproto.encode_object(
                {0: str(iid), 1: cnt, 2: qual})
            for iid, cnt, qual in items
        ])
        fields = {0: blobs, 1: typ, 2: 0, 3: parm2, 7: state}
        if product_id:
            fields[4] = product_id
        return sproto.encode_object(fields)

    def _push_commercail(self, s: Session, typ: int, parm2: str, items,
                         state: int = 0, product_id: str = "") -> None:
        s.push_raw(P.RET_COMMERCAIL_REWARD,
                   self._commercail_reward_body(typ, parm2, items, state,
                                                product_id))

    async def h_check_purchase(self, s: Session, msg) -> None:
        """check_purchase {productId, token, payload, packageName}.

        Grants the matching BigPackageData IAP pack (ProductId = store SKU).
        No billing is possible in the sandbox, so a valid SKU pays out
        immediately; the purchase cannot be double-spent (state 1 on re-use).
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        product_id = str(msg.body.get(0, ""))
        gpack = economy.pack_by_product(product_id)
        if gpack is None:
            log.info("char %s check_purchase unknown SKU %r",
                     row["name"], product_id)
            self._push_commercail(s, 3, "", [], state=1)
            return
        if not db.get_progress(char_id, "bigpack_bought_%s" % gpack["id"]):
            db.set_progress(char_id, "bigpack_bought_%s" % gpack["id"], 1)
            db.set_progress(char_id, "firstbuy_eligible", 1)
            rewards = economy.big_package_rewards(gpack, row["profession"])
            self._grant_reward_list(s, char_id, rewards)
            await self._push_big_packs(s, char_id)
            log.info("char %s IAP purchase %r granted pack %s",
                     row["name"], product_id, gpack["id"])
        else:
            log.info("char %s IAP purchase %r already consumed (pack %s)",
                     row["name"], product_id, gpack["id"])
        # ack regardless so the store token consumes and the wait box closes
        rewards = economy.big_package_rewards(gpack, row["profession"])
        self._push_commercail(s, 3, gpack["id"], rewards,
                              product_id=gpack.get("id") and product_id)

    def _grant_reward_list(self, s: Session, char_id: int,
                           reward_items) -> None:
        """Grant [(itemId, count, quality)] — currencies via add_currency."""
        db = self.server.db
        tips = []
        for item_id, cnt, _qual in reward_items:
            if item_id == 1001:
                db.add_currency(char_id, economy.CURRENCY_CASH, cnt)
            elif item_id == 1002:
                db.add_currency(char_id, economy.CURRENCY_INGOT, cnt)
            elif item_id == 1003:
                db.add_currency(char_id, economy.CURRENCY_DIAMOND, cnt)
            else:
                db.add_item(char_id, item_id, cnt)
            tips.append((item_id, cnt))
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(tips))
        self._sync_backpack(s, char_id)

    async def h_request_first_buy(self, s: Session, msg) -> None:
        """request_first_buy — ret_request_first_buy {ID, state} push.

        FunctionBtnRootLogic/StrongerLineLogic open the first-buy panel and
        wait on tag 259; ret_request_first_buy_handler closes it and calls
        FirstBuyRootLogic.Reset. state 1 = eligible to claim.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        fbd = economy.first_buy_data()
        if fbd is None:
            return
        char_id = row["id"]
        if db.get_progress(char_id, "firstbuy_claimed"):
            state = 2
        elif db.get_progress(char_id, "firstbuy_eligible"):
            state = 1
        else:
            state = 0
        s.push_raw(P.RET_REQUEST_FIRST_BUY,
                   sproto.encode_object({0: fbd["id"], 1: state}))

    async def h_require_first_buy_reward(self, s: Session, msg) -> None:
        """require_first_buy_reward {ID} — claim the first-buy gift.

        Only reachable from FirstBuyRootLogic at CurState 1 (a diamond/IAP
        pack was purchased). Pushes ret_commercail_reward (FIRSTBUY) with the
        FirstBuyData profession set + shared slots; FirstBuyRootLogic.UpdateInfo
        then hides the panel and the sale button.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        req_id = str(msg.body.get(0, ""))
        fbd = economy.first_buy_data()
        if fbd is None or req_id != fbd["id"]:
            self._push_commercail(s, 2, req_id, [], state=1)
            return
        if not db.get_progress(char_id, "firstbuy_eligible") \
                or db.get_progress(char_id, "firstbuy_claimed"):
            self._push_commercail(s, 2, req_id, [], state=1)
            return
        db.set_progress(char_id, "firstbuy_claimed", 1)
        rewards = (fbd["prof"].get(row["profession"], []) + fbd["items"])
        self._grant_reward_list(s, char_id, rewards)
        self._push_commercail(s, 2, req_id, rewards)
        log.info("char %s claimed first-buy reward %s", row["name"], req_id)

    async def _grant_copy_reward(self, s: Session, reward: dict) -> None:
        """Shared payout for a cleared dungeon."""
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        if reward.get("gold"):
            db.add_currency(char_id, economy.CURRENCY_GOLD, reward["gold"])
        if reward.get("diamond"):
            db.add_currency(char_id, economy.CURRENCY_DIAMOND,
                            reward["diamond"])
        for item_id, cnt in reward.get("items", {}).items():
            db.add_item(char_id, item_id, cnt)
        if reward.get("exp"):
            db.add_exp(char_id, reward["exp"])
        tips = ([(1001, reward.get("gold", 0))]
                if reward.get("gold") else []) + \
               ([(1003, reward.get("diamond", 0))]
                if reward.get("diamond") else []) + \
               [(int(k), v) for k, v in reward.get("items", {}).items()]
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(tips))
        self._sync_backpack(s, char_id)

    def _copy_reward_item_blobs(self, reward: dict) -> list:
        """Reward dict ({gold, diamond, items, exp}) -> List<item> blobs, the
        shape ret copy_scene_result(552) items field carries."""
        blobs = []
        if reward.get("gold"):
            blobs.append(P.encode_reward_item(1001, reward["gold"]))
        if reward.get("diamond"):
            blobs.append(P.encode_reward_item(1003, reward["diamond"]))
        for item_id, cnt in reward.get("items", {}).items():
            blobs.append(P.encode_reward_item(item_id, cnt))
        if reward.get("exp"):
            blobs.append(P.encode_reward_item(2001, reward["exp"]))
        return blobs

    def _push_copy_result(self, s: Session, copy_id: int, cdef: dict,
                          win: bool, swipe: bool = False) -> None:
        """Push copy_scene_result(552) {subType, id, win, gradeFlag, grade,
        items, swipe, parm, type} — the frame the client keys its reward page
        on (copy_scene_result_handler: closes the wait box, then shows the
        StarRewardPage for a daily win or the MissionPassShow for a swipe).
        """
        grade = min(len(cdef.get("waves") or []), 3)
        s.push(P.COPY_SCENE_RESULT, {
            0: cdef.get("sub_type", 0), 1: str(copy_id), 2: bool(win),
            3: (1 << grade) - 1, 4: grade,
            5: sproto.encode_object_array(
                self._copy_reward_item_blobs(cdef.get("reward") or {})),
            6: 1 if swipe else 0, 7: 0, 8: 0,
        })

    # ------------------------------------------------------------------
    # map/line helpers (multi-line maps + teleport points)
    # ------------------------------------------------------------------
    async def h_enter_new_map(self, s: Session, msg) -> None:
        """enter_new_map {map_id(0)} — switch maps mid-session.

        TeleportPoint.cs/TeleportPointNew.cs send this FIRE-AND-FORGET
        (Send<T>, no response class) after setting PlayerData.CopySceneChange
        and opening a wait box; enter_map_handler onwards is the ONLY way the
        client leaves the old scene: the server must push enter_map(503)
        {mapInfoId} + main_player_create(504) so the client stops processing
        frames and LoadScene's the destination, then answers map_ready(100)
        on THIS connection — h_map_ready re-joins the world and pushes the
        aoi/npc burst. Merely swapping server-side state with aoi/npc pushes
        against the OLD scene made the teleport look like a no-op (the wait
        box timed out at 10 s with no scene change). The reply must stay
        EMPTY: a tag-106 frame would be decoded as enter_new_map.request
        whose field 0 is a STRING — an int {0:0} ack desyncs sproto."""
        wp = s.world_player
        row = self._require_char(s)
        if wp is None or row is None:
            s.respond(msg, {})
            return
        map_id = str(msg.body.get(0, economy.MAIN_CITY_MAP))
        if map_id not in GD.map_ids():
            s.respond(msg, {})
            log.info("%s refused enter_new_map (%r)", row["name"], map_id)
            return
        old_map = wp.map_id
        if old_map == map_id:
            s.respond(msg, {})
            return
        # the player has left the old map; the destination scene load (and
        # the aoi/npc burst) resolves on map_ready, exactly like the pick
        # handoff. Keep the current position as the landing spot — the
        # client's destination marker rides a later move/update_player_map_info.
        self.server.world.leave(wp)
        self.server.db.save_position(row["id"], map_id, wp.pos["x"],
                                     wp.pos["y"], wp.pos["z"], wp.pos["o"])
        wp.map_id = map_id
        wp.line_index = 0
        s.respond(msg, {})
        s.pending_world_player = wp
        s.push(P.ENTER_MAP, {0: map_id, 1: 0, 2: config.LINE_COUNT})
        self._push_main_player_create(s, wp)
        log.info("%s moved map %s -> %s (scene handoff)",
                 row["name"], old_map, map_id)

    async def h_enter_empty_scene(self, s: Session, msg) -> None:
        """enter_empty_scene {mapInfoId(0) STRING} — SHOP_GATE activity point
        interior-map switch.

        Evidence: analysis/ActivityPoint.cs — when a SHOP_GATE arrive-point has
        a TargetMapID, the client sets CopySceneChange = true and sends
        enter_empty_scene with that map id. The server switches the player
        into the target map exactly like enter_new_map; replies {state(0)}.
        """
        wp = s.world_player
        row = self._require_char(s)
        if wp is None or row is None:
            self._ack(s, msg, 1)
            return
        map_id = str(msg.body.get(0, ""))
        if not map_id or map_id not in GD.map_ids():
            self._ack(s, msg, 1)
            log.info("%s refused enter_empty_scene (%r)", row["name"], map_id)
            return
        old_map = wp.map_id
        self.server.world.leave(wp)
        wp.map_id = map_id
        self.server.db.save_position(row["id"], map_id, wp.pos["x"],
                                     wp.pos["y"], wp.pos["z"], wp.pos["o"])
        self.server.world.join(wp)
        self._ack(s, msg, 0)
        # Shop interiors are distinct scenes (MapInfoData Type 28, e.g.
        # FB_wuQiShangDian_1); ActivityPoint sets CopySceneChange=true and
        # the client loads the new scene only from an enter_map push —
        # without it walking through a shop door is a silent no-op.
        s.pending_world_player = wp
        s.push(P.ENTER_MAP, {0: wp.map_id, 1: 0, 2: config.LINE_COUNT})
        self._push_main_player_create(s, wp)
        for other in self.server.world.others(map_id, wp.char_id):
            s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
        for npc in self.server.world.npcs_in(map_id):
            s.push(P.NPC_CREATE, {0: npc.blob()})
        self.server.world.broadcast_raw(map_id, P.AOI_ADD,
                                    	W.encode_aoi_add(wp),
                                    exclude=wp.char_id)
        self._check_daily_mission_map(s, row["id"], map_id)
        log.info("%s entered empty scene %s (from %s)", row["name"],
                 map_id, old_map)

    async def h_change_scene_line(self, s: Session, msg) -> None:
        """change_scene_line {line(0)} — switch map line (channel)."""
        wp = s.world_player
        row = self._require_char(s)
        if wp is None or row is None:
            s.respond(msg, {0: 1})
            return
        new_line = msg.body.get(0, 0)
        old_line = wp.line_index
        self.server.world.leave(wp)
        wp.line_index = new_line
        self.server.world.join(wp)
        s.respond(msg, {0: 0})
        for other in self.server.world.others(wp.map_id, wp.char_id):
            s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
        self.server.world.broadcast_raw(wp.map_id, P.AOI_ADD,
                                    	W.encode_aoi_add(wp),
                                    exclude=wp.char_id)
        log.info("%s changed line %s -> %s", row["name"], old_line, new_line)

    async def h_request_line_state(self, s: Session, msg) -> None:
        """request_line_state(219, empty body) -> update_line_state(568) push.

        MapUIRootLogic/NewMapUIRootLogic send this on the map UI; the client
        decodes the reply with update_line_state.request {mapInfoId(s,0),
        line_count(i,1), line_states(il,2)} and MapLineInfoLogic builds the
        line switcher from it (update_line_state_handler gates on
        RunningMapIdStr == mapInfoId).
        """
        wp = s.world_player
        map_id = str(wp.map_id) if wp is not None else economy.MAIN_CITY_MAP
        n = config.LINE_COUNT
        counts = [0] * n
        for p in self.server.world.maps.get(map_id, {}).values():
            idx = p.line_index
            counts[max(0, min(idx, n - 1))] += 1
        s.push(P.UPDATE_LINE_STATE, {
            0: map_id,
            1: n,
            2: sproto.encode_integer_array(counts),
        })

    def _relife_points(self, map_id: str):
        """Respawn slots for a map — MapInfoData.RelifePos, `#`-separated.

        Survive maps encode (x,y,z,o) quadruples (1102 is
        "3200#30#-3900#0#-5000#30#..."); plain maps store 3-tuples. Returns a
        list of (x, y, z, o) or [] when the map has no re-life slots.
        """
        row = next((r for r in (GD.game_tables().get("MapInfoData") or [])
                    if r.get("ID") == str(map_id)), None)
        raw = (row or {}).get("RelifePos") or ""
        vals = [int(v) for v in raw.split("#") if v.strip()]
        if not vals:
            return []
        if len(vals) % 4 == 0:
            return [tuple(vals[i:i + 4]) for i in range(0, len(vals), 4)]
        if len(vals) % 3 == 0:
            return [(v[0], v[1], v[2], 0) for v in
                    (vals[i:i + 3] for i in range(0, len(vals), 3))]
        return [(vals[0], vals[1] if len(vals) > 1 else 0,
                 vals[2] if len(vals) > 2 else 0, 0)]

    async def h_enter_teleport_point(self, s: Session, msg) -> None:
        """enter_teleport_point — respawn at a random RelifePos of the map.

        SurvivalBattleSceneManager.OnArriveTelePortPoint sends it when the
        player reaches a transport tower mid-run (request.index = the
        randomized mRelifePosList pick). The old handler EXPELLED the player
        to the main city — the run kept playing client-side against a
        WorldPlayer the server had moved — so respawn in place instead: pick
        one of the current map's RelifePos slots, persist it, never switch.
        """
        wp = s.world_player
        row = self._require_char(s)
        if wp is None or row is None:
            s.respond(msg, {0: 1})
            return
        points = self._relife_points(wp.map_id)
        if points:
            px, py, pz, po = random.choice(points)
            wp.pos = {"x": px, "y": py, "z": pz, "o": po}
            self.server.db.save_position(row["id"], wp.map_id,
                                         px, py, pz, po)
            self.server.world.broadcast_raw(
                wp.map_id, P.AOI_UPDATE_MOVE, W.encode_aoi_update_move(wp),
                exclude=wp.char_id)
            log.info("%s hit a teleport tower in map %s -> %s",
                     row["name"], wp.map_id, wp.pos)
        s.respond(msg, {0: 0})

    async def h_update_player_map_info(self, s: Session, msg) -> None:
        """Answer with a player's current map.

        request {characterId(0)}; response: state(0), mapid(1 STRING),
        pos(2 position object).
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = self._int(msg.body.get(0), row["id"])
        if char_id == row["id"]:
            wp = s.world_player
        else:
            wp = self.server.world.get_player_anywhere(char_id)
        if wp is not None:
            map_id = wp.map_id
            pos = wp.pos
        else:
            tbl = self.server.db.get_character(char_id)
            map_id = tbl["map_id"] if tbl and tbl["map_id"] \
                else economy.MAIN_CITY_MAP
            pos = {"x": 0, "y": 0, "z": 0, "o": 0}
        # state 1 = locatable: the enemy must be on a BIG_WORLD map for the
        # client's Trace/Warp buttons to unlock (EnemyRevengeRootLogic shows
        # #{103318} "not in big world" for any other map type)
        state = 1 if economy.is_big_world_map(map_id) else 0
        s.respond(msg, {0: state, 1: str(map_id),
                        2: P.encode_position(**pos)})

    async def h_gather_other_player(self, s: Session, msg) -> None:
        """Enemy-revenge warp (tag 321, fire-and-forget).

        SprotoType.gather_other_player has NO response class, so the client
        expects no reply — EnemyRevengeRootLogic.OnClickWarpBtn closes the
        panel, requires GameDefine.EnemyWarpToolItem (5025) in the backpack
        and sends {characterid}.

        Server side: consume one warp tool, resolve the target's current
        map/pos (online world position, else the saved DB position), then
        teleport the caller by pushing a fresh enter_map + main_player_create
        (the same sequence _begin_world_entry uses). The client loads the
        target scene and answers map_ready, which re-joins the world at the
        new position.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        target_id = msg.body.get(0)
        if not target_id:
            log.info("char %s warp: missing target", row["name"])
            return
        db = self.server.db
        if db.get_item_count(char_id, economy.ENEMY_WARP_TOOL_ITEM) < 1:
            log.info("char %s warp to %s denied: no warp tool",
                     row["name"], target_id)
            return
        target = self.server.world.get_player_anywhere(target_id)
        if target is not None:
            tmap, tpos = target.map_id, target.pos
        else:
            trow = db.get_character(target_id)
            if trow is None:
                log.info("char %s warp to %s denied: unknown target",
                         row["name"], target_id)
                return
            tmap = trow["map_id"] if trow["map_id"] not in (None, "", "1") \
                else economy.MAIN_CITY_MAP
            tpos = {"x": trow["pos_x"], "y": trow["pos_y"],
                    "z": trow["pos_z"], "o": trow["pos_o"]}
        # never warp to a map the client's MapInfoData cannot resolve, nor to a
        # non-BIG_WORLD map (the client's own OnClickWarpBtn gate; mirror it so
        # a nobody-to-map-11 warp stays consistent with the Trace/Warp buttons)
        if economy.map_info(tmap) is None or not economy.is_big_world_map(tmap):
            log.info("char %s warp to %s denied: map %s not warpable",
                     row["name"], target_id, tmap)
            return
        db.add_item(char_id, economy.ENEMY_WARP_TOOL_ITEM, -1)
        db.save_position(char_id, tmap, tpos["x"], tpos["y"], tpos["z"],
                         tpos["o"])
        wp = s.world_player
        if wp is not None:
            self.server.world.leave(wp)
        else:
            wp = W.WorldPlayer(s, char_id, row["name"], row["level"],
                               row["sex"], row["profession"])
            wp.potion_index = int(row["potion_index"] or 0)
            wp.weapon_item_id = db.get_equipped(char_id, 0)
            wp.equip = db.list_equipped_quality(char_id)
            wp.pk_mode = int(row["pk_mode"] or 0)
        wp.map_id = tmap
        wp.pos = dict(tpos)
        wp.line_index = 0
        s.pending_world_player = wp
        self._sync_backpack(s, char_id)
        s.push(P.ENTER_MAP, {0: str(tmap), 1: 0, 2: 1})
        self._push_main_player_create(s, wp)
        log.info("%s warped to map %s (target %s)", row["name"], tmap,
                 target_id)

    # ------------------------------------------------------------------
    # rank pvp (tianTi ladder)
    # ------------------------------------------------------------------
    def _pvp_score(self, char_id: int) -> int:
        return self.server.db.get_progress(
            char_id, "pvp_score") or economy.RANK_PVP["base_score"]

    def _pvp_times_left(self, char_id: int) -> int:
        """Ladder fights remaining today (PlayerRankPVPData.MaxRankTimes)."""
        db = self.server.db
        import time
        day = time.strftime("%Y-%m-%d")
        if db.get_progress(char_id, "pvp_day") != day:
            return economy.RANK_PVP["max_times"]
        used = db.get_progress(char_id, "pvp_day_battles")
        return max(0, economy.RANK_PVP["max_times"] - int(used or 0))

    def _pvp_mark_day_battle(self, char_id: int) -> None:
        import time
        db = self.server.db
        day = time.strftime("%Y-%m-%d")
        if db.get_progress(char_id, "pvp_day") != day:
            db.set_progress(char_id, "pvp_day", day)
            db.set_progress(char_id, "pvp_day_battles", 0)
        db.set_progress(char_id, "pvp_day_battles",
                        db.get_progress(char_id, "pvp_day_battles") + 1)

    async def h_request_random_rank_pvp_opponent(self, s: Session,
                                                 msg) -> None:
        """Push three rank-pvp opponent picker cards (ret_..._opponent, 542).

        The real client "Change Person" button (wait box 133) sends this and
        expects the ret push — decoded via its request class — carrying
        opponentNum, a List<character_look> and a List<int> rankPos. The
        opponent cards are built from real characters by score proximity and
        padded with synthetic fillers so the picker always shows three; the
        battle itself starts only after select_pk_character(135).
        """
        import random as _random
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        my_score = self._pvp_score(char_id)
        peers = []
        for r in db.list_all_characters():
            if r["id"] == char_id:
                continue
            score = db.get_progress(r["id"], "pvp_score") \
                or economy.RANK_PVP["base_score"]
            peers.append({"row": r, "score": score})
        peers.sort(key=lambda p: -abs(p["score"] - my_score))
        peers = peers[:3]
        while len(peers) < 3:
            level = max(1, row["level"] + _random.randint(-3, 5))
            peers.append({
                "row": {"id": -_random.randrange(1, 10 ** 7),
                        "name": "Rival%d" % _random.randrange(1000, 9999),
                        "profession": _random.randrange(0, 4),
                        "level": level, "comb_value": 0},
                "score": max(800, my_score + _random.randint(-100, 100)),
            })
        candidates = []
        look_blobs = []
        rank_pos = []
        for p in peers:
            r = p["row"]
            cid = int(r["id"])
            hp_val = None
            if cid > 0:
                hp_val = db.get_hp(cid)[0] or None
            if hp_val is None:
                hp_val = 100 + _random.randint(0, 50)
            look_blobs.append(W.encode_character_look(
                cid, r["name"], int(r["profession"]), int(r["level"]),
                comb_value=int(r["comb_value"] or 0), hp=hp_val))
            rank_pos.append(min(1000, db.pvp_rank(cid)) if cid > 0 else 1)
            candidates.append({
                "char_id": cid, "name": r["name"], "score": p["score"],
                "hp": hp_val, "attack": 8 + _random.randint(0, 10),
                "profession": int(r["profession"]), "level": int(r["level"]),
            })
        s.pvp_candidates = candidates
        s.push(P.RET_REQUEST_RANDOM_RANK_PVP_OPPONENT, {
            0: len(candidates),
            1: sproto.encode_object_array(look_blobs),
            2: sproto.encode_integer_array(rank_pos),
        })
        log.info("char %s got %d rank-pvp opponent candidates",
                 row["name"], len(candidates))

    async def h_select_pk_character(self, s: Session, msg) -> None:
        """select_pk_character {characterId} — start the ladder fight.

        The client Fight button (wait box 135) sends the chosen picker card's
        id; the server opens the battle against that opponent, pushes the
        opponent as a ZOMBIE (rank_pvp_create_zombie_user 544 — its handler
        builds ObjInitPlayerData from a full SprotoType.character and shows
        the PVPBeforeStartRoot pre-battle page), then pushes the EMPTY
        rank_pvp_start(547) which triggers SceneManager.StartGame.
        """
        import random as _random
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        target = self._int(msg.body.get(0)) if msg.body.get(0) else 0
        battle = getattr(s, "pvp_battle", None)
        cand = getattr(s, "pvp_cand", None)
        if battle is None:
            for c in getattr(s, "pvp_candidates", []) or []:
                if c["char_id"] == target:
                    cand = c
                    break
            if cand is None:
                r = db.get_character(target) if target > 0 else None
                cand = {
                    "char_id": target,
                    "name": r["name"] if r else "Rival%d" %
                    _random.randrange(1000, 9999),
                    "score": db.get_progress(target, "pvp_score")
                    if r else max(800, self._pvp_score(char_id)
                                  + _random.randint(-100, 100)),
                    "hp": db.get_hp(target)[0] if r else
                    100 + _random.randint(0, 50),
                    "attack": 8 + _random.randint(0, 10),
                    "profession": int(r["profession"]) if r else 0,
                    "level": int(r["level"]) if r else 1,
                }
                if cand["hp"] is None:
                    cand["hp"] = 100 + _random.randint(0, 50)
            battle = {
                "opp_name": cand["name"],
                "opp_score": cand["score"],
                "opp_hp": cand["hp"],
                "opp_max_hp": cand["hp"],
                "opp_attack": cand["attack"],
                "my_hp": db.get_hp(char_id)[0] or economy.PLAYER_BASE_HP,
            }
        if cand is None:
            cand = {"char_id": target, "name": battle["opp_name"],
                    "score": battle["opp_score"], "hp": battle["opp_hp"],
                    "attack": battle["opp_attack"],
                    "profession": 0, "level": 1}
        s.pvp_battle = battle
        s.pvp_cand = cand
        # spawn the opponent as a zombie (full character blob: the client
        # reruns ObjInitPlayerData.InitData on it and shows the pre-battle
        # page with the opponent's name / profession pic / combat value)
        wp = s.world_player
        pos = {"x": (wp.pos["x"] + 200 if wp else 300), "y": 0,
               "z": (wp.pos["z"] + 200 if wp else 300), "o": 0}
        s.push(P.RANK_PVP_CREATE_ZOMBIE_USER, {
            0: W.encode_character_blob(
                int(cand["char_id"]), battle["opp_name"],
                int(cand.get("level", 1)),
                P.encode_movement(pos),
                profession=int(cand.get("profession", 0)),
                line_index=0,
                map_id=wp.map_id if wp else economy.MAIN_CITY_MAP,
                hp=int(battle["opp_hp"]),
                comb_value=int(battle["opp_score"]),
            ),
        })
        s.push(P.RANK_PVP_START, {})
        log.info("char %s started ladder fight vs %s (score %d)",
                 row["name"], battle["opp_name"], battle["opp_score"])

    async def h_real_pvp_register(self, s: Session, msg) -> None:
        """real_pvp_register {state} — toggle the live (real-time) 1v1 queue.

        state=1 joins the live-pvp matching queue; state=0 leaves it. The two
        pushes the client's NetReceiver wires for live pvp are EXERCISED on a
        match: a second queued player is paired immediately and BOTH receive
        the empty real_pvp_state(548) (arena state) followed by the empty
        real_pvp_start(549), whose handler calls SceneManager.StartGame() and
        locks the player into the fight. Pairing is first-come-first-served,
        so a queue of three matches the oldest two; the survivor stays queued
        for the next entrant.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        state = self._int(msg.body.get(0, 1), 1)
        queue = self.server.real_pvp_queue
        if state == 0:
            if char_id in queue:
                queue.remove(char_id)
            log.info("char %s left the live-pvp queue", row["name"])
        elif char_id not in queue:
            queue.append(char_id)
            log.info("char %s joined the live-pvp queue (len %d)",
                     row["name"], len(queue))
            if len(queue) >= 2:
                opponent_a = queue.pop(0)
                opponent_b = queue.pop(0)
                for cid in (opponent_a, opponent_b):
                    conn = self.server.sessions.get(cid)
                    if conn is not None:
                        conn.push(P.REAL_PVP_STATE, {})
                        conn.push(P.REAL_PVP_START, {})
                        log.info("char %d real-pvp matched", cid)
        s.respond(msg, {})

    async def h_rank_pvp_player_attack(self, s: Session, msg) -> None:
        """rank_pvp_player_attack {damage(0)} — resolve the ladder fight."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        battle = getattr(s, "pvp_battle", None)
        if battle is None:
            s.respond(msg, {0: 2})
            return
        # client wire: {characterId(0), damage(1)} — never read field 0 as the
        # damage value (that would one-shot the opponent with the target id)
        damage = msg.body.get(1, msg.body.get(0, 0))
        battle["opp_hp"] = max(0, battle["opp_hp"] - damage)
        s.respond(msg, {0: 0, 1: battle["opp_hp"]})
        if battle["opp_hp"] > 0:
            # opponent fights back
            battle["my_hp"] = max(0, battle["my_hp"] - battle["opp_attack"])
            if battle["my_hp"] > 0:
                return
        # battle over -> resolve the ladder
        win = battle["opp_hp"] <= 0
        delta = economy.RANK_PVP["win_score"] if win \
            else economy.RANK_PVP["lose_score"]
        prev_rank = db.pvp_rank(char_id)
        new_score = max(0, self._pvp_score(char_id) + delta)
        db.set_progress(char_id, "pvp_score", new_score)
        wins = db.get_progress(char_id, "pvp_wins") + (1 if win else 0)
        db.set_progress(char_id, "pvp_wins", wins)
        db.set_progress(char_id, "pvp_battles",
                        db.get_progress(char_id, "pvp_battles") + 1)
        self._pvp_mark_day_battle(char_id)
        new_rank = db.pvp_rank(char_id)
        best = db.get_progress(char_id, "pvp_best_rank") or new_rank
        if 0 < new_rank < best:
            best = new_rank
        db.set_progress(char_id, "pvp_best_rank", best)
        if win:
            db.add_currency(char_id, economy.CURRENCY_GOLD,
                            economy.RANK_PVP["win_gold"])
            db.add_currency(char_id, economy.CURRENCY_DIAMOND,
                            economy.RANK_PVP["win_diamond"])
            s.push(P.RANK_PVP_REWARD, {
                0: economy.RANK_PVP["win_gold"],
                1: economy.RANK_PVP["win_diamond"],
            })
        # record history: a plain log line (PVPLogUIRootLogic.GetLogs splits
        # on '^' and renders verbatim text + a unix-seconds timestamp; the
        # `^<sec>` suffix is appended on read from the row's created_at)
        who = battle["opp_name"]
        db.append_pvp_history(
            char_id,
            "You defeated %s, score %d" % (who, new_score)
            if win else
            "You lost to %s, score %d" % (who, new_score))
        # tiantti_result (551): {win, items, preRankPos, rankPos2, bestRankPos}
        items = [(1001, economy.RANK_PVP["win_gold"]),
                 (1003, economy.RANK_PVP["win_diamond"])] if win else []
        s.push(P.TIANTTI_RESULT, {
            0: 1 if win else 0,
            1: sproto.encode_object_array(
                [P.encode_reward_item(i, c) for i, c in items]),
            2: prev_rank,
            3: new_rank,
            4: best,
        })
        self._bump_daily_active(char_id, 7)      # DAILY_ACTIVE_TYPE.RANK_PVP
        s.pvp_battle = None
        log.info("char %s %s pvp (score %d, rank %d->%d)", row["name"],
                 "won" if win else "lost", new_score, prev_rank, new_rank)

    async def h_rank_pvp_other_player_die(self, s: Session, msg) -> None:
        """rank_pvp_other_player_die: opponent killed -> force win resolution."""
        battle = getattr(s, "pvp_battle", None)
        if battle is not None:
            battle["opp_hp"] = 0
        await self.h_rank_pvp_player_attack(s, msg)

    async def h_request_rank_pvp_data(self, s: Session, msg) -> None:
        """request_rank_pvp_data -> push syn_rank_pvp_data (541).

        The client sends this during the login info burst and refreshes the
        RankPVP UI from the 541 push (registered via AddHandler), not from a
        session reply. Fields: combValue(0), times(1), rankPos(2),
        bestRankPos(3), rewards(4), preRankPos(5), winCount(6),
        winRewards(7).
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        power, _ = W.compute_power(
            row["level"], db.list_equipped_quality(char_id),
            profession=row["profession"],
            attrs=db.list_item_attrs(char_id),
            refine=db.get_refine_levels(char_id))
        s.push(P.SYN_RANK_PVP_DATA, {
            0: int(power or 0),
            1: self._pvp_times_left(char_id),
            2: db.pvp_rank(char_id),
            3: db.get_progress(char_id, "pvp_best_rank") or 0,
            4: 0,                     # unclaimed win-count rewards
            5: db.get_progress(char_id, "pvp_prev_rank") or 0,
            6: db.get_progress(char_id, "pvp_wins"),
            7: db.get_progress(char_id, "pvp_reward_claimed"),
        })

    async def h_request_rank_pvp_history(self, s: Session, msg) -> None:
        """request_rank_pvp_history (211, empty body) is ONE-WAY: the v235
        client has no response class for it — it waits for the
        rank_pvp_history(546) PUSH (field 0 = string list of log lines,
        each "<text>^<unix-sec>"). Reply by pushing 546, never by echoing
        the 211 session (rank_pvp_history_handler closes the wait box and
        feeds PVPLogUIRootLogic.UpdataLogList(request.logs))."""
        row = self._require_char(s)
        if row is None:
            return
        rows = self.server.db.list_pvp_history(row["id"])
        lines = ["%s^%d" % (r["blob"], r["created_at"]) for r in rows]
        s.push(P.RANK_PVP_HISTORY, {0: sproto.encode_string_array(lines)})

    async def h_request_top_rank_pvp_list(self, s: Session, msg) -> None:
        """ret_request_top_rank_pvp_list (543): top ladder ranks as real
        sort_items {curPage(0), maxPage(1), sort_items(2)}."""
        rows = self.server.db.top_pvp_scores(10)
        s.push(P.RET_REQUEST_TOP_RANK_PVP_LIST,
               {0: 1, 1: 1, 2: P.encode_sort_item_list([
                   (r["char_id"], r["score"], r["name"],
                    r.get("profession", 0), "") for r in rows])})

    async def h_tianti_rewards(self, s: Session, msg) -> None:
        """tianti_req_win_count_rewards — pay per 5 cumulative wins."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        wins = db.get_progress(char_id, "pvp_wins")
        claimed = db.get_progress(char_id, "pvp_reward_claimed")
        claimable = (wins // 5) - claimed
        if claimable <= 0:
            s.respond(msg, {0: 2, 1: 0})
            return
        gold = claimable * economy.RANK_PVP["win_count_reward"]
        db.add_currency(char_id, economy.CURRENCY_GOLD, gold)
        db.set_progress(char_id, "pvp_reward_claimed", wins // 5)
        s.respond(msg, {0: 0, 1: gold})
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips([(1001, gold)]))

    # ------------------------------------------------------------------
    # tower (endless climb)
    # ------------------------------------------------------------------
    # Wire rules (ground truth): none of the six client tags
    # (202/203/204/205/208/230) has a response class in Protocol.cs, so the
    # server never replies on the session here — the ret_* payloads
    # (606/625/607/626) are pushed as client-decoded "request" types instead
    # (same rule the slot machine follows).
    def _tower_state(self, char_id: int):
        """(floor, cur_floor, wipe_state, wipe_time) from DB progress."""
        db = self.server.db
        return (int(db.get_progress(char_id, "tower_floor") or 0),
                int(db.get_progress(char_id, "tower_paid_floor") or 0),
                int(db.get_progress(char_id, "tower_wipe_state") or 0),
                int(db.get_progress(char_id, "tower_wipe_time") or 0))

    def _tower_special_blob(self, char_id: int):
        db = self.server.db
        cleared = self._tower_state(char_id)[0]

        def _claimed(fid):
            return bool(db.get_progress(
                char_id, "tower_special_%d" % fid))

        return sproto.encode_object_array(
            P._enc.encode_object({0: fid, 1: st})
            for fid, st in economy.tower_special_rewards(cleared, _claimed))

    def _tower_info_blob(self, char_id: int, wipe_state=None,
                         wipe_time=None, now=None):
        floor, cur_floor, ws, wt = self._tower_state(char_id)
        if wipe_state is None:
            wipe_state = ws
        if wipe_time is None:
            # a completed countdown is served as state 2 (the client locally
            # flips 1 -> 2 at wipe_time and re-fetches; we finalize too)
            if wipe_state == 1 and now is not None and now >= wt:
                wipe_state = 2
            wt = wipe_time if wipe_time is not None else wt
        else:
            wt = wipe_time or 0
        db = self.server.db
        times = 0
        if db.get_progress(char_id, "tower_reset_day") != \
                economy.day_key():
            if (floor > 0 or cur_floor > 0):
                times = 1
        return P.encode_tower_info(
            floor, cur_floor, times=times, sum_time=0,
            wipe_out_state=wipe_state, wipe_time=wt,
            max_floor=economy.TOWER["max_floor"])

    async def h_request_tower_info(self, s: Session, msg) -> None:
        """request_tower_copy_info (202) / enter_tower_copy_info (204).

        Pushes ret_request_tower_copy_info (606) {tower_info, specials}.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        now = int(time.time())
        tinfo = self._tower_info_blob(char_id, now=now)
        s.push(P.RET_REQUEST_TOWER_COPY_INFO, {
            0: tinfo,
            2: self._tower_special_blob(char_id),
        })

    async def h_continue_tower_copy(self, s: Session, msg) -> None:
        """continue_tower_copy — deploy the next tower floor after a clear.

        The tower grows one floor per continue; the floor's NPC is spawned so
        the player can fight it in the tower scene (client sends this from
        TowerSceneManager.GoNextLevel/Retry).
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        floor, _, wipe_state, _ = self._tower_state(char_id)
        if floor >= economy.TOWER["max_floor"] or wipe_state == 1:
            return
        db.set_progress(char_id, "tower_floor", floor + 1)
        kind = 1 if floor < 20 else (2 if floor < 50 else 3)
        npc = W.WorldNpc(kind, "tower", {"x": 500, "y": 0, "z": 500, "o": 0})
        npc.max_hp += floor * 10
        npc.hp = npc.max_hp
        self.server.world.npcs.setdefault("tower", {})[npc.npc_id] = npc
        s.tower_npc_id = npc.npc_id
        self._bump_daily_active(char_id, 5)    # DAILY_ACTIVE_TYPE.TOWER_COPY
        s.push(P.NPC_CREATE, {0: npc.blob()})
        log.info("char %s entered tower floor %d", row["name"], floor + 1)

    async def h_stop_leave_copy(self, s: Session, msg) -> None:
        """stop_leave_copy — TowerSceneManager.Retry/GoNextLevel sends this
        (empty request, no response class) right before continue_tower_copy to
        cancel the scene's leave countdown. Nothing server-side is winding
        down, so the handler only keeps the copy session live; replying would
        drop (one-way tag), so stay silent.
        """
        log.info("char %s stop_leave_copy (copy continues)", s.world_player.name
                 if s.world_player else "?")

    def _tower_floor_items(self, floor_lo: int, floor_hi: int) -> list:
        """Aggregate ShowRewardData of cleared TowerData floors over the
        half-open range [lo..hi) (floor indices < `tower_floor` are cleared),
        as [(item_id int, count int)]."""
        agg = {}
        for fid in range(floor_lo, floor_hi):
            row = economy.tower_floor_row(fid)
            if not row:
                continue
            for item_id, _q, count in GD.show_reward(str(row["show_reward"])):
                agg[int(item_id)] = agg.get(int(item_id), 0) + int(count)
        return list(agg.items())

    async def h_grant_tower_reward(self, s: Session, msg) -> None:
        """grant_tower_reward {type, id} (203).

        type 0 = the wipe-out reward block [cur_floor..floor]; type 1 = the
        special reward of floor `id`. Pushes ret_grant_tower_reward (625)
        {type, id, items, tower_info, specials}.
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        gtype = int(msg.body.get(0, 0) or 0)
        gid = int(msg.body.get(1, 0) or 0)
        claimed = []
        floor, cur_floor, wipe_state, _ = self._tower_state(char_id)
        now = int(time.time())
        if gtype == 0:
            if cur_floor >= floor:
                items = []
            else:
                items = self._tower_floor_items(cur_floor, floor)
                self._grant_reward_items(char_id, items)
                claimed = [P.encode_reward_item(i, c) for i, c in items]
                db.set_progress(char_id, "tower_paid_floor", floor)
                db.set_progress(char_id, "tower_wipe_state", 0)
        else:
            rowf = economy.tower_floor_row(gid)
            rid = rowf.get("special_reward") if rowf else ""
            if not rid or db.get_progress(char_id, "tower_special_%d" % gid):
                items = []
            else:
                items = [(int(i), int(c)) for i, _q, c in
                         GD.show_reward(rid)]
                self._grant_reward_items(char_id, items)
                claimed = [P.encode_reward_item(i, c) for i, c in items]
                db.set_progress(char_id, "tower_special_%d" % gid, 1)
        tinfo = self._tower_info_blob(char_id, wipe_state=0, now=now)
        s.push(P.RET_GRANT_TOWER_REWARD, {
            0: gtype, 1: gid,
            2: sproto.encode_object_array(claimed),
            3: tinfo, 4: self._tower_special_blob(char_id),
        })
        if items:
            s.push(P.SHOW_REWARD_ITEMS_TIPS,
                   P.encode_reward_tips(items))

    async def h_tower_reset(self, s: Session, msg) -> None:
        """tower_reset — spend diamonds to start over from the first floor."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        floor, cur_floor, wipe_state, _ = self._tower_state(char_id)
        cost = economy.TOWER["reset_diamond_cost"]
        if economy.day_key() == db.get_progress(char_id,
                                                     "tower_reset_day"):
            s.push(P.RET_TOWER_RESET, {0: False})   # reset already used today
            return
        if (floor == 0 and cur_floor == 0) or wipe_state == 1:
            s.push(P.RET_TOWER_RESET, {0: False})
            return
        if db.get_currency(char_id, economy.CURRENCY_DIAMOND) < cost:
            s.push(P.RET_TOWER_RESET, {0: False})
            return
        db.add_currency(char_id, economy.CURRENCY_DIAMOND, -cost)
        db.set_progress(char_id, "tower_floor", 0)
        db.set_progress(char_id, "tower_paid_floor", 0)
        db.set_progress(char_id, "tower_wipe_state", 0)
        db.set_progress(char_id, "tower_reset_day", economy.day_key())
        s.push(P.RET_TOWER_RESET, {0: True})
        log.info("char %s reset the tower", row["name"])

    async def h_tower_wipe_out(self, s: Session, msg) -> None:
        """tower_wipe_out {wipeType} (208): clear a 5-floor block instantly.

        wipeType 0 = free (reward page shown at once, state 2); wipeType 1 =
        diamond-paid with a countdown (state 1, wipe_time = now + block
        ExistTime, charged sum/60 diamonds like the client's cost label).
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        wipe_type = int(msg.body.get(0, 0) or 0)
        floor, _cur, wipe_state, _ = self._tower_state(char_id)
        block = economy.TOWER["floors_per_reward_block"]
        target = min(floor + block, economy.TOWER["max_floor"])
        if wipe_state == 1 or target <= floor:
            return
        # charge diamonds for the special wipe: sum(ExistTime)/60 like the
        # client's curNeedDiamond label
        need = sum(
            economy.tower_floor_row(f).get("exist_time", 0)
            for f in range(floor + 1, target + 1))
        if wipe_type == 1:
            cost = need // 60
            if db.get_currency(char_id, economy.CURRENCY_DIAMOND) < cost:
                return
            db.add_currency(char_id, economy.CURRENCY_DIAMOND, -cost)
        db.set_progress(char_id, "tower_floor", target)
        if wipe_type == 1:
            db.set_progress(char_id, "tower_wipe_state", 1)
            db.set_progress(char_id, "tower_wipe_time", int(time.time()) + need)
            log.info("char %s started a diamond wipe to floor %d (%ds)",
                     row["name"], target, need)
        else:
            db.set_progress(char_id, "tower_wipe_state", 2)
            log.info("char %s wiped out to floor %d", row["name"], target)
        tinfo = self._tower_info_blob(char_id, now=int(time.time()))
        s.push(P.RET_TOWER_WIPE_OUT, {0: tinfo})

    def _multi_tower_floor_row(self, floor: int):
        """MultiTowerData row for a floor index (client keys by FloorID int)."""
        for r in (GD.game_tables().get("MultiTowerData") or []):
            try:
                if int(r.get("FloorID") or -1) == floor:
                    return r
            except (TypeError, ValueError):
                continue
        return {}

    async def h_open_multi_tower_reward(self, s: Session, msg) -> None:
        """open_multi_tower_reward {index, floor} (283).

        Claim one multi-tower floor's reward box. The client's MultiTowerData
        table gives every floor three drop boxes (DropIDBox1/2/3) plus an
        optional SpecialDropId; `index` picks which (0/1/2 = Box1/2/3,
        3 = SpecialDropId) of `floor`, and the ShowRewardData of that box is
        granted exactly once (claim state persisted per floor+box). No
        session reply is ever sent — the tag has no client response class, so
        only the SHOW_REWARD_ITEMS_TIPS push is emitted (same reward-toast
        path as grant_tower_reward). Invalid floor/index grant nothing.
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        index = self._int(msg.body.get(0), 0)
        floor = self._int(msg.body.get(1), 0)
        mtrow = self._multi_tower_floor_row(floor)
        box_ids = {
            0: mtrow.get("DropIDBox1"),
            1: mtrow.get("DropIDBox2"),
            2: mtrow.get("DropIDBox3"),
            3: mtrow.get("SpecialDropId"),
        }
        show_id = box_ids.get(index) or ""
        if not show_id:
            return                        # unknown floor / empty box
        claim_key = "mtower_box_%d_%d" % (floor, index)
        if db.get_progress(char_id, claim_key):
            return                        # already opened
        items = [(int(i), int(c)) for i, _q, c in GD.show_reward(show_id)]
        if not items:
            return
        self._grant_reward_items(char_id, items)
        db.set_progress(char_id, claim_key, 1)
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(items))
        log.info("char %s opened multi-tower floor %d box %d (%s)",
                 row["name"], floor, index, show_id)

    # -- battle-info poll (bar fight / wild boss / guild boss scenes) ------
    # BarFight/GuildBoss/WildBoss scene managers send request_battle_info(231)
    # every ~2 s while the fight UI is up and render ret_battle_info(627)
    # {battle_info, type} in MultiRankSmallRootLogic (type 4 = bar fight,
    # where the client sorts/truncates the list and derives the own rank).
    def _active_battle(self, s: Session):
        """(kind, key, type) for the player's live battle, or None."""
        state = self._copy_state(s)
        if state and state.get("copy_id") == -2:      # bar-fight copy scene
            return ("bar", str(state.get("bar_aid") or ""), 4)
        wp = s.world_player
        if wp is not None:
            for bdef in (GD.game_tables().get("WildBossData") or []):
                if str(bdef.get("MapID") or "") == str(wp.map_id):
                    return ("wild", str(bdef.get("ID") or ""), 0)
        # wild-boss matching needs the map, but a guild-boss scene registers
        # its board on entry even before the client lands on the map, so the
        # per-session battle_key fallback must not sit behind wp.
        if getattr(s, "battle_key", None):
            return (s.battle_key[0], s.battle_key[1], 0)
        return None

    async def h_request_battle_info(self, s: Session, msg) -> None:
        """Serve the active battle's damage board (or an empty board)."""
        now = int(time.time())
        active = self._active_battle(s)
        info, btype = None, 0
        if active:
            kind, key, btype = active
            row = self._require_char(s)
            if row is not None:
                snap = self.server.battle.snapshot(kind, key, row["id"],
                                                   now=now)
                if snap is not None:
                    info = P.encode_battle_info(
                        snap["damage_rows"], snap["my_rank"],
                        snap["my_damage"], snap["all_damage"],
                        snap["last_kill"], snap["end_time"])
        if info is None:
            info = P.encode_battle_info([], 0, 0, 0, "", 0)
        s.push(P.RET_BATTLE_INFO, {0: info, 1: btype})

    async def h_start_battle(self, s: Session, msg) -> None:
        """start_battle(220): EXPSceneManager / CarChase / CashSneaking scene
        managers signal the battle has begun after the move-in animation. The
        fresh countdown/end_time already landed with enter_*; never a session
        reply (the tag has no client response class — an echo would desync)."""
        row = self._require_char(s)
        if row is not None:
            log.info("char %s started battle scene",
                     row["name"])

    # ------------------------------------------------------------------
    # slot machine
    # ------------------------------------------------------------------
    # The v235 client flow (SlotUIRootLogic + SlotData / SlotAutoData):
    #   request_slot_info(242)   -> ret_slot_info(633) {slot_info,
    #                               slot_datas, slot_items pending queue}
    #   spin_slot{ID}(243)       -> ret_spin_slot(634) {slot_info,
    #                               slot_items map<uuid, slot_item{uuid, ID,
    #                               List<item> items}>}; ID = SlotAutoData
    #                               tier (1 = single spin, 2/3/4 = auto tiers
    #                               buying RollNum spins; all paid in DIAMONDS)
    #   request_slot_sum_reward(244) -> ret_slot_sum_reward(635) {items,
    #                               sumNum} (client opens box 244; closed only
    #                               by this push, so it must always be sent)
    #   request_slot_reward{uuid}(249): fire-and-forget AFTER the client has
    #                               SHOWN the reel; no reply may ever be sent
    #                               (the tag has no ret/response class).
    # NetReceiver registers ret tags 633/634/635 ONLY; replying on 242/243/
    # 244/249 would hit the client with no decoder and error out, so these
    # handlers never call s.respond.
    async def h_request_slot_info(self, s: Session, msg) -> None:
        """request_slot_info (242) -> ret_slot_info (633): machine state."""
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        free = db.get_progress(char_id, "slot_free_spins") or 0
        summ = db.get_progress(char_id, "slot_sum") or 0
        data_blobs = [P.encode_slot_data(r) for r in GD.slot_rows()]
        # slot_items: no persistent unshown queue on the server; per-spin
        # outcomes are granted at spin time and replayed immediately.
        s.push(P.RET_SLOT_INFO, {
            0: P.encode_slot_info(free, summ),
            1: sproto.encode_object_array(data_blobs),
            2: b"",
        })

    def _roll_slot_row(self, free: bool = False) -> dict:
        """Pick a SlotData outcome weighted by the REAL table columns:
        `Prob` for a paid spin, `Prob_Free` for a free spin (SlotData.cs).
        A weight of 0 / missing excludes the row; row 9999 (no RewardMap)
        is never returned — the client Substring-crashes on an empty
        pattern. Falls back to a uniform choice if the column is empty."""
        rows = GD.slot_outcome_rows()
        key = "Prob_Free" if free else "Prob"
        try:
            weights = [max(0, int(r.get(key) or 0)) for r in rows]
        except (TypeError, ValueError):
            weights = [1] * len(rows)
        if not any(weights):
            weights = [1] * len(rows)
        return random.choices(rows, weights=weights, k=1)[0]

    def _grant_slot_reward(self, char_id: int, show_id) -> list:
        """Grant a SlotData's ShowRewardData items; return the `item` blobs."""
        db = self.server.db
        blobs = []
        for item_id, count, quality in GD.slot_reward_items(show_id):
            currency = GD.currency_item_currency(item_id)
            if currency is not None:
                db.add_currency(char_id, currency, count)
            else:
                db.add_item(char_id, item_id, count)
            blobs.append(P.encode_win_item(item_id, count, quality))
        return blobs

    async def h_spin_slot(self, s: Session, msg) -> None:
        """spin_slot — charge the diamond fee (SlotAutoData tier), roll
        RollNum outcomes, grant their items, push ret_spin_slot(634)."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        tier = int(sproto.as_str(msg.body.get(0)) or "1")
        tier = tier if tier in (1, 2, 3, 4) else 1
        auto = GD.slot_auto_row(tier)
        cost = int(auto.get("PriceCost") or economy.SLOT["spin_cost"])
        rolls = max(1, int(auto.get("RollNum") or 1))
        # a stored free spin covers one tier-1 roll
        free = db.get_progress(char_id, "slot_free_spins") or 0
        if tier == 1 and free >= rolls:
            free -= rolls
            db.set_progress(char_id, "slot_free_spins", free)
            cost = 0
        if cost and db.get_currency(
                char_id, economy.CURRENCY_DIAMOND) < cost:
            # insufficient diamonds — the client pre-checks (BeforeCheckBuy)
            # so this is a straggler; no reply (243 has no ret class).
            return
        if cost:
            db.add_currency(char_id, economy.CURRENCY_DIAMOND, -cost)
        slot_blobs = []
        for _ in range(rolls):
            # free spins roll against Prob_Free (weight rows 9999 excluded);
            # paid spins against Prob.
            outcome = self._roll_slot_row(free=bool(free))
            item_blobs = self._grant_slot_reward(
                char_id, outcome.get("ShowRewardID"))
            slot_blobs.append(sproto.encode_object({
                0: uuid.uuid4().hex[:12],
                1: str(outcome["ID"]),
                2: sproto.encode_object_array(item_blobs),
            }))
        summ = (db.get_progress(char_id, "slot_sum") or 0) + rolls
        db.set_progress(char_id, "slot_sum", summ)
        s.push(P.RET_SPIN_SLOT, {
            0: P.encode_slot_info(
                db.get_progress(char_id, "slot_free_spins") or 0, summ),
            1: sproto.encode_object_array(slot_blobs),
        })

    async def h_request_slot_sum_reward(self, s: Session, msg) -> None:
        """Claim the accumulated-spin pity bonus (ret_slot_sum_reward(635)).

        The real client opens a 10s WaitResponseUIRootLogic box tagged 244 and
        only closes it when the 635 push arrives, so this handler MUST always
        push 635 — the request has no client response class, so a {state}
        reply would be undecodable and the claim UI would hang. The bonus is
        granted every `sum_every_spins` spins (client SumMaxLimit = 10).
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        summ = db.get_progress(char_id, "slot_sum") or 0
        if summ >= economy.SLOT["sum_every_spins"]:
            item_blobs = []
            for item_id, count in economy.SLOT["sum_bonus_items"]:
                currency = GD.currency_item_currency(item_id)
                if currency is not None:
                    db.add_currency(char_id, currency, count)
                else:
                    db.add_item(char_id, item_id, count)
                item_blobs.append(P.encode_win_item(item_id, count, 3))
            db.set_progress(char_id, "slot_sum",
                            summ - economy.SLOT["sum_every_spins"])
            new_sum = db.get_progress(char_id, "slot_sum") or 0
        else:
            item_blobs = []
            new_sum = summ
        # tag 0 always present (even empty) so HasItems stays true and the
        # sum slider re-syncs (curSlotinfo.sumNum = sumresult - queue))
        s.push(P.RET_SLOT_SUM_REWARD,
               {0: sproto.encode_object_array(item_blobs), 1: new_sum})

    async def h_request_slot_reward(self, s: Session, msg) -> None:
        """Ack a per-win slot reward claim.

        request {uuid(0 STRING)}, sent fire-and-forget after each winning reel
        is shown. The client has NO response/ret class for 249 (NetReceiver
        registers only 633/634/635), so this handler must NOT reply — a frame
        would hit the client with no decoder and error out. The win payout is
        already granted at spin time (h_spin_slot grants the items directly),
        so there is no per-uuid item queue to drain here: just accept silently.
        """

    # ------------------------------------------------------------------
    # misc client progress
    # ------------------------------------------------------------------
    async def h_noop(self, s: Session, msg) -> None:
        s.respond(msg, {})

    async def h_tutorial_finish(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        self.server.db.set_progress(row["id"], "tutorial_done", 1)
        s.respond(msg, {0: 0})

    async def h_unlock_function_complete(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        func_id = str(msg.body.get(0, 0))
        self.server.db.set_progress(row["id"], "unlock_func_%s" % func_id, 1)
        self._ack(s, msg, 0)

    async def h_re_name(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        new_name = sproto.as_str(msg.body.get(0, ""))
        if not new_name:
            s.respond(msg, {0: 2})
            return
        try:
            db._conn.execute(
                "UPDATE characters SET name = ? WHERE id = ?",
                (new_name, row["id"]))
            db._conn.commit()
            # ret_re_name(680) {name, state}; state==1 renames
            s.push(P.RET_RE_NAME, {0: new_name, 1: 1})
        except Exception:
            s.push(P.RET_RE_NAME, {0: new_name, 1: 3})   # name taken

    async def h_change_show_type(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        self.server.db.set_progress(row["id"], "show_type",
                                    msg.body.get(0, 0))
        s.respond(msg, {0: 0})

    async def h_impact_npc(self, s: Session, msg) -> None:
        """Client-side NPC interaction impact (dialog trigger); mirror it."""
        wp = s.world_player
        if wp is None:
            return
        self.server.world.broadcast(wp.map_id, P.IMPACT_NPC,
                                    dict(msg.body), exclude=wp.char_id)
        s.respond(msg, {})
