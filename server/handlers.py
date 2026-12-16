"""Protocol handlers — the revival server's game logic.

Implements the login flow from docs/protocol.md §8:
    update_game_server -> visitor / verfiy -> login -> character_list ->
    character_create -> character_pick -> map_ready -> enter_map ->
    move / chat / heart_beat / leave_game
"""

import asyncio
import json
import logging
import random
import time
from pathlib import Path

from . import config
from . import economy
from . import game_data as GD
from . import protocol as P
from . import sproto
from . import world as W
from .session import Session
from .handlers_pvp import PvpHandlersMixin
from .handlers_wild import WildHandlersMixin
from .handlers_guild_battle import GuildBattleHandlersMixin
from .handlers_welfare import WelfareHandlersMixin
from .handlers_team import TeamHandlersMixin

log = logging.getLogger("atg.handlers")

# Captured from the working repack server's world-entry burst (type 614/641/
# 692/611/592/... pushes that surround enter_map(503)/main_player_create(504)).
# The v235 client expects these data pushes at world entry; mirroring them
# verbatim keeps our entry byte-compatible. entry = [type, body_hex].
_WORLD_ENTRY_PUSHES = json.loads(
    (Path(__file__).resolve().parent / "data" / "dev_worldentry.json").read_text())

# verfiy response states (observed in client LoginRootLogic)
VERIFY_OK = 0
VERIFY_NEW_ACCOUNT = 2


def entry_spawn(row: dict) -> tuple:
    """Resolve a saved character row to a valid (map_id, pos).

    The client spawns the main player EXACTLY on the movement position from
    main_player_create (ObjInitPlayerData.mPos), so a bogus saved spot — the
    LoadingScene map "1" placeholder, a copy/pvp scene, or the all-zero fresh
    DB default — must never be sent verbatim: the navmesh would push the
    player to an arbitrary location on every login. Valid main-city positions
    are kept; all other saves fall back to the dev server's canonical birth
    point (server/data/my_player_movement.bin: 70.07, 1.0, 50.33).
    """
    map_id = row["map_id"] if row["map_id"] not in (None, "", "1") \
        else economy.MAIN_CITY_MAP
    pos = {"x": row["pos_x"], "y": row["pos_y"],
           "z": row["pos_z"], "o": row["pos_o"]}
    if map_id != economy.MAIN_CITY_MAP or \
            pos == {"x": 0, "y": 0, "z": 0, "o": 0}:
        map_id, pos = economy.MAIN_CITY_MAP, dict(economy.MAIN_CITY_SPAWN)
    return map_id, pos


class Handlers(PvpHandlersMixin, WildHandlersMixin,
               GuildBattleHandlersMixin, WelfareHandlersMixin,
               TeamHandlersMixin):
    """Registry of tag -> async handler(session, msg)."""

    def __init__(self, server) -> None:
        self.server = server
        self.map = {
            P.UPDATE_GAME_SERVER: self.h_update_game_server,
            P.VISITOR: self.h_visitor,
            P.FACEBOOK_LINK: self.h_facebook_link,
            P.FACEBOOK_UNLINK: self.h_facebook_unlink,
            P.VERFIY: self.h_verfiy,
            P.LOGIN: self.h_login,
            P.CHARACTER_LIST: self.h_character_list,
            P.CHARACTER_CREATE: self.h_character_create,
            P.CHARACTER_PICK: self.h_character_pick,
            P.MAP_READY: self.h_map_ready,
            P.ENTER_MAP: self.h_enter_map,
            P.MOVE: self.h_move,
            P.CHAT: self.h_chat,
            P.REQ_OFFLINE_CHAT: self.h_req_offline_chat,
            P.HEART_BEAT: self.h_heart_beat,
            P.LEAVE_GAME: self.h_leave_game,
            P.REFRESH_ONLINE_STATE: self.h_refresh_online_state,
            P.UPDATE_CLIENT_STATE: self.h_update_client_state,
            P.GAME_CHECK: self.h_game_check,
            P.RETRIEVE_ACCOUNT: self.h_retrieve_account,
            # missions + items
            P.ACCEPT_MISSION: self.h_accept_mission,
            P.COMPLETE_MISSION: self.h_complete_mission,
            P.ABANDON_MISSION: self.h_abandon_mission,
            P.UPDATE_MISISON_PARM: self.h_update_misison_parm,
            P.UPDATE_MISISON_COMPLETE: self.h_update_misison_complete,
            P.USE_ITEM: self.h_use_item,
            P.SELL_ITEM: self.h_sell_item,
            P.REQUEST_CHANGE_PK_MODE: self.h_request_change_pk_mode,
            P.CHANGE_POTION: self.h_change_potion,
            P.REQUEST_TOP_RANK_LIST: self.h_request_top_rank_list,
            # shop
            P.ASK_SHOP_LIST: self.h_ask_shop_list,
            P.BUY_SHOP_ITEM: self.h_buy_shop_item,
            # inventory / equipment
            P.EQUIP_ITEM: self.h_equip_item,
            P.UNEQUIP_ITEM: self.h_unequip_item,
            P.EQUIP_APPRAISE: self.h_equip_appraise,
            P.EQUIP_REFINE: self.h_equip_refine,
            P.EQUIP_BADGE: self.h_equip_badge,
            P.UNEQUIP_BADGE: self.h_unequip_badge,
            P.BADGE_MERGE: self.h_badge_merge,
            P.EQUIP_INHERT: self.h_equip_inhert,
            P.ATTRIBUTE_INHERT: self.h_attribute_inhert,
            P.WEAPON_INHERT: self.h_weapon_inhert,
            P.EQUIP_ENHANCE: self.h_equip_enhance,
            P.EQUIP_FASHION_ITEM: self.h_equip_fashion,
            P.UNEQUIP_FASHION_ITEM: self.h_unequip_fashion,
            P.OPEN_ITEM_PACKAGE: self.h_open_item_package,
            P.REQUEST_UPDATE_STORAGEPACK: self.h_request_update_storagepack,
            P.PUT_ITEM_STORAGEPACK: self.h_put_item_storagepack,
            P.TAKE_ITEM_STORAGEPACK: self.h_take_item_storagepack,
            P.REQUEST_RANDOM_NAME: self.h_request_random_name,
            P.CHANGE_ITEM_STATE: self.h_change_item_state,
            # consign auction house
            P.CONSIGN_SALE_ITEM: self.h_consign_sale_item,
            P.CONSIGN_CANCEL_SALE: self.h_consign_cancel_sale,
            P.CONSIGN_ASK_MY_ITEMS: self.h_consign_ask_my_items,
            P.CONSIGN_ASK_ITEMS_INFO: self.h_consign_ask_items_info,
            P.CONSIGN_BUY_ITEM: self.h_consign_buy_item,
            # combat / npcs
            P.SKILL_USE: self.h_skill_use,
            P.LOCAL_CHARACTER_ATTACK: self.h_local_character_attack,
            P.ATTACK_LOCAL_NPC: self.h_attack_local_npc,
            P.LOCAL_NPC_DIE: self.h_local_npc_die,
            P.ACCEPT_DAMGE: self.h_accept_damage,
            P.RELIFE_PLAYER: self.h_relife_player,
            P.SYNC_SKILL_INFO: self.h_sync_skill_info,
            P.ASK_CONFIRM: self.h_ask_confirm,
            P.SKILL_LEVEL_UP: self.h_skill_level_up,
            P.CHANGE_SKILL_POSITION: self.h_change_skill_position,
            P.CHANGE_SKILL_INDEX: self.h_change_skill_index,
            # guilds
            P.GUILD_CREATE: self.h_guild_create,
            P.GUILD_JOIN: self.h_guild_join,
            P.GUILD_LEAVE: self.h_guild_leave,
            P.GUILD_KICK: self.h_guild_kick,
            P.GUILD_JOB_CHANGE: self.h_guild_job_change,
            P.GUILD_REQ_LIST: self.h_guild_req_list,
            P.GUILD_REQ_INFO: self.h_guild_req_info,
            P.GUILD_APPROVE_RESVERVE: self.h_guild_approve,
            P.REQ_GUILD_NOTICE: self.h_req_guild_notice,
            P.REQ_GUILD_MEMBER_INFO: self.h_req_guild_member_info,
            P.REQ_OPEN_GUILD_SHOP: self.h_req_open_guild_shop,
            P.REQ_BUY_GUILD_GOODS: self.h_req_buy_guild_goods,
            P.REQ_SETING_GUILD_APPRO: self.h_req_seting_guild_appro,
            P.GUILD_LOG: self.h_guild_log,
            P.GUILD_DONATE: self.h_guild_donate,
            P.GUILD_SKILL_LEVEL: self.h_guild_skill_level,
            P.REQ_GUILD_SKILL: self.h_req_guild_skill,
            P.GUILD_INVITE: self.h_guild_invite,
            # teams / multi-copy (M14)
            P.REQ_INVITE_TEAM: self.h_req_invite_team,
            P.RET_INVITE_JOIN_TEAM: self.h_ret_invite_join_team,
            P.REQ_JOIN_TEAM: self.h_req_join_team,
            P.APPLY_JOIN_RESULT: self.h_apply_join_result,
            P.UPDATE_TEAM_SETTING: self.h_update_team_setting,
            P.TEAM_KICK: self.h_team_kick,
            P.GET_TEAM_LIST: self.h_get_team_list,
            P.LEAVE_TEAM: self.h_leave_team,
            P.REQ_CHANGE_TEAM_GOAL: self.h_req_change_team_goal,
            P.RANDOM_SELECT_TEAM: self.h_random_select_team,
            P.ENTER_MULTI_COPY_SCENE_CONFIRM: self.h_enter_multi_copy_scene_confirm,
            P.STOP_RANDOM_SELECT_TEAM: self.h_stop_random_select_team,
            P.RET_ASK_CONFIRM_MULTI_COPY_SCENE: self.h_ret_ask_confirm_multi_copy_scene,
            P.REQ_OTHER_TEAM: self.h_req_other_team,
            P.URGE_TEAM_LEADER: self.h_urge_team_leader,
            P.REQ_GUILD_STAR: self.h_req_guild_star,
            P.UPDATE_GUILD_STAR: self.h_update_guild_star,
            P.SEARCH_GUILD: self.h_search_guild,
            # friends
            P.ADD_FRIEND: self.h_add_friend,
            P.DEL_FRIEND: self.h_del_friend,
            P.REQUEST_UPDATE_FRIEND_USEINFO: self.h_request_update_friend_useinfo,
            P.APPROVE_RESVERVE_FRIEND: self.h_approve_resverve_friend,
            P.REQ_RANDOM_ONLINE_CHARACTER_LIST: self.h_req_random_online_character_list,
            P.SEARCH_ONLINE_CHARACTER_BY_NAME: self.h_search_online_character_by_name,
            P.ASK_CHARACTER_INFO: self.h_ask_character_info,
            P.SYN_FRIEND_INFO: self.h_sync_friend_info,
            # mail
            P.SEND_MAIL: self.h_send_mail,
            P.MAIL_OPERATION: self.h_mail_operation,
            P.SEND_MAIL_BOX: self.h_send_mail_box,
            # daily / sign-in
            P.REQUEST_DAILY_MISSION: self.h_request_daily_mission,
            P.REFRESH_ONLINE_MISISON: self.h_refresh_online_misison,
            P.SIGN_WEEK: self.h_sign_week,
            P.SIGN_30_DAY: self.h_sign_30_day,
            # mounts / cars
            P.REQUEST_MOUNT_INFO: self.h_request_mount_info,
            P.MOUNT_EQUIP: self.h_mount_equip,
            P.MOUNT_UNEQUIP: self.h_mount_unequip,
            P.USE_MOUNT: self.h_use_mount,
            P.UNUSE_MOUNT: self.h_unuse_mount,
            P.MOUNT_USE_COLOR: self.h_mount_use_color,
            P.CHANGE_MOUNT_STATE: self.h_change_mount_state,
            P.BUY_CAR_SHOP: self.h_buy_car_shop,
            # copy scenes / dungeons
            P.ENTER_COPY_SCENE: self.h_enter_copy_scene,
            P.LEAVE_COPY_SCENE: self.h_leave_copy_scene,
            P.SINGLE_COPY_SCENE_NPC_DIE: self.h_single_copy_scene_npc_die,
            P.ASK_COPYSCENES_INFO: self.h_ask_copyscenes_info,
            P.COPY_SWIPE_OUT: self.h_copy_swipe_out,
            P.USE_SKILL_BUFF: self.h_use_skill_buff,
            P.CAR_CHASE_RESULT: self.h_car_chase_result,
            P.WATCH_VIDEO_INFO: self.h_watch_video_info,
            P.BUY_BIG_PACK: self.h_buy_big_pack,
            P.REQUEST_BIG_PACK: self.h_request_big_pack,
            P.REQUEST_SPECIAL_BIG_PACK: self.h_request_special_big_pack,
            P.CHECK_PURCHASE: self.h_check_purchase,
            P.REQUEST_FIRST_BUY: self.h_request_first_buy,
            P.REQUIRE_FIRST_BUY_REWARD: self.h_require_first_buy_reward,
            P.SIGN_BAR_FIGHT: self.h_sign_bar_fight,
            P.ENTER_BAR_FIGHT: self.h_enter_bar_fight,
            P.PLAY_SOCIAL_DANCE: self.h_play_social_dance,
            P.UPDATE_SEX_MINI_SCORE: self.h_update_sex_mini_score,
            P.ENTER_NEW_MAP: self.h_enter_new_map,
            P.ENTER_EMPTY_SCENE: self.h_enter_empty_scene,
            P.CHANGE_SCENE_LINE: self.h_change_scene_line,
            P.REQUEST_LINE_STATE: self.h_request_line_state,
            P.ENTER_TELEPORT_POINT: self.h_enter_teleport_point,
            P.UPDATE_PLAYER_MAP_INFO: self.h_update_player_map_info,
            P.GATHER_OTHER_PLAYER: self.h_gather_other_player,
            # rank pvp ladder
            P.REQUEST_RANDOM_RANK_PVP_OPPONENT:
                self.h_request_random_rank_pvp_opponent,
            P.SELECT_PK_CHARACTER: self.h_select_pk_character,
            P.RANK_PVP_PLAYER_ATTACK: self.h_rank_pvp_player_attack,
            P.RANK_PVP_OTHER_PLAYER_DIE: self.h_rank_pvp_other_player_die,
            P.REQUEST_TOP_RANK_PVP_LIST: self.h_request_top_rank_pvp_list,
            P.REQUEST_RANK_PVP_DATA: self.h_request_rank_pvp_data,
            P.REQUEST_RANK_PVP_HISTORY: self.h_request_rank_pvp_history,
            P.TIANTI_REQ_WIN_COUNT_REWARDS: self.h_tianti_rewards,
            # the four pvp lifecycle RPCs are fire-and-forget no-ops on the
            # client (pvp handlers return null: rank_pvp_reward/real_pvp_state
            # are empty stubs; rank_pvp_start/real_pvp_start only call
            # SceneManager.StartGame locally). No request fields, no response
            # class; ack with an empty body so the session flushes cleanly.
            P.RANK_PVP_REWARD: self.h_noop,
            P.RANK_PVP_START: self.h_noop,
            P.REAL_PVP_STATE: self.h_noop,
            P.REAL_PVP_START: self.h_noop,
            P.REAL_PVP_REGISTER: self.h_real_pvp_register,
            P.OPEN_MULTI_TOWER_REWARD: self.h_open_multi_tower_reward,
            P.REQUEST_GUILD_REWARD: self.h_noop,
            P.START_BATTLE: self.h_start_battle,
            P.REQUEST_BATTLE_INFO: self.h_request_battle_info,
            # tower
            P.REQUEST_TOWER_COPY_INFO: self.h_request_tower_info,
            P.ENTER_TOWER_COPY_INFO: self.h_request_tower_info,
            P.CONTINUE_TOWER_COPY: self.h_continue_tower_copy,
            P.GRANT_TOWER_REWARD: self.h_grant_tower_reward,
            P.TOWER_RESET: self.h_tower_reset,
            P.TOWER_WIPE_OUT: self.h_tower_wipe_out,
            P.STOP_LEAVE_COPY: self.h_stop_leave_copy,
            # slot machine
            P.REQUEST_SLOT_INFO: self.h_request_slot_info,
            P.SPIN_SLOT: self.h_spin_slot,
            P.REQUEST_SLOT_SUM_REWARD: self.h_request_slot_sum_reward,
            P.REQUEST_SLOT_REWARD: self.h_request_slot_reward,
            # misc client progress
            P.TUTORIAL_FINISH: self.h_tutorial_finish,
            P.UNLOCK_FUNCTION_COMPLETE: self.h_unlock_function_complete,
            P.START_DOWNLOAD: self.h_start_download,
            P.DOWNLOAD_FINISH: self.h_download_finish,
            P.RE_NAME: self.h_re_name,
            P.CHANGE_SHOW_TYPE: self.h_change_show_type,
            P.IMPACT_NPC: self.h_impact_npc,
            # wild boss / survive
            P.REQUEST_WILD_BOSS_INFO: self.h_request_wild_boss_info,
            P.ENTER_WILD_BOSS: self.h_enter_wild_boss,
            P.REQUEST_SURVIVE_TOP: self.h_request_survive_top,
            P.ENTER_SURVIVE_BATTLE: self.h_enter_survive_battle,
            P.ENTER_SCUFFLE_BATTLE: self.h_enter_scuffle_batttle,
            P.ASK_PICKUP_ITEM: self.h_ask_pickup_item,
            P.TITLE_REQ_LEVEL_UP: self.h_title_req_level_up,
            # guild battle (weekly war)
            P.REQ_GUILD_BATTLE_INFO: self.h_req_guild_battle_info,
            P.REQ_GUILD_BATTLE_STATE: self.h_req_guild_battle_state,
            P.SET_GUILD_BATTLE_MEMBER: self.h_set_guild_battle_member,
            P.REQ_GUILD_BATTLE_MEMBER: self.h_req_guild_battle_member,
            P.GUILD_BATTLE_GUESS: self.h_guild_battle_guess,
            P.REQ_GUILD_BATTLE_GUESS: self.h_req_guild_battle_guess,
            P.REQ_GUILD_BATTLE_RANK: self.h_req_guild_battle_rank,
            P.REQ_GUILD_SCORE_INFO: self.h_req_guild_score_info,
            P.ENTER_GUILD_BATTLE: self.h_enter_guild_battle,
            # login-time info burst (client fires these right after login;
            # unanswered ones leave the corresponding UI panel waiting forever)
            P.REQUEST_ACTIVITY_INFO: self.h_request_activity_info,
            P.REQUEST_DANCE_INFO: self.h_request_dance_info,
            P.USE_DANCE: self.h_use_dance,
            P.PAUSE_PARTICIPATE_DANCE: self.h_pause_participate_dance,
            P.REQUEST_GUILD_BOSS: self.h_request_guild_boss,
            P.REQUEST_SIGN_30_DAY_INFO: self.h_request_sign_30_day_info,
            P.REQUEST_SIGN_WEEK_INFO: self.h_request_sign_week_info,
            P.REQUEST_INVEST_PACK: self.h_request_invest_pack,
            P.BUY_INVEST_PACK: self.h_buy_invest_pack,
            P.REQUIRE_INVEST_REWARD: self.h_require_invest_reward,
            P.REQUEST_DAILY_BUY: self.h_request_daily_buy,
            P.REQUEST_DAILY_ACTIVE: self.h_request_daily_active,
            P.REQUIRE_DAILY_ACTIVE_REWARD: self.h_require_daily_active_reward,
            P.REQUEST_RETRIEVE_INFO: self.h_request_retrieve_info,
            P.REQUEST_RETRIEVE: self.h_request_retrieve,
            P.REQUEST_LEVEL_PACK: self.h_request_level_pack,
            P.REQ_LEVEL_REWARD: self.h_req_level_reward,
            P.RECEIVE_LEVEL_REWARD: self.h_receive_level_reward,
            P.REQUIRE_LEVEL_REWARD: self.h_require_level_reward,
            P.REQUIRE_VIP_INFO: self.h_require_vip_info,
            P.REQUIRE_VIP_REWARD: self.h_require_vip_reward,
            P.REQUEST_DOMIN_INFO: self.h_request_domin_info,
            P.REQUEST_DANCE_STATE_INFO: self.h_request_dance_state_info,
            P.REQUEST_GUILD_MAP_INFO: self.h_request_guild_map_info,
            P.REQUEST_GUILD_MAP_DOMINE_TOP: self.h_request_guild_map_domine_top,
            P.REQUEST_GUILD_MAP_REWARD: self.h_request_guild_map_reward,
            P.OPEN_GUILD_BOSS: self.h_open_guild_boss,
            P.REQUIRE_DOMIN_REWARDS: self.h_require_domin_rewards,
            P.ENTER_GUILD_BOSS_SCENE: self.h_enter_guild_boss_scene,
            P.ENTER_DOMIN_PK_SCENE: self.h_enter_domin_pk_scene,
            P.ENTER_GUILD_CITY_SCENE: self.h_enter_guild_city_scene,
            P.UPDATE_GUILD_DANCE_TIME: self.h_update_guild_dance_time,
            # registered-but-unused client endpoints: ack so an errant send
            # (e.g. an old cached path) never drops the connection. None of
            # these has a decompiled call site in the v235 client.
            P.EQUIP_INLAY: self.h_noop,
            P.ENTER_SINGLE_EXP_SCENE: self.h_noop,
            P.USE_DANCE_SOUND_BOX: self.h_noop,
        }

    # ------------------------------------------------------------------
    # gate (login server, port 9777)
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # login-time info burst: activity / sign-in / dance / vip / daily etc.
    # Each request gets its dedicated ret_* response with an EMPTY or
    # minimal body — the client treats an absent list as "no entries".
    # Schemas recovered from Assembly-CSharp.dll (dnfile field order):
    #   activity_info  ID/CurNum/Type/State/Parm/Parmstr/sign/time/next
    #   dance_info     ID/enable/useType/endTime
    #   dance_state_info uuid/ID/start_time/end_time/state/parm/duration/
    #                  reset_time/parm2
    #   daily_active   ID/count/Type   daily_buy ID/state  invest_pack ID/state
    #   level_reward   ID/state        retrieve_info ID/state/count
    #   guild_boss     id/state/time/curNum/sort_item
    #   guild_map_info id/guildId/guildName/guildIcon/requireState/state
    # ------------------------------------------------------------------
    async def h_info_burst(self, s: Session, msg) -> None:
        s.respond(msg, {})

    # ------------------------------------------------------------------
    # welfare: level rewards (earn-at-level panel) + level packs
    # ------------------------------------------------------------------
    # The v235 client's LevelRewardRootLogic / LevelAnnounceRootLogic pull
    # the earn-at-level panel from the ret_level_reward(674) push (a map of
    # level_reward {ID, claimed-state bitset}; bits 0..2 = line rewards 1..3,
    # bit 3 = the big reward). Claims arrive as receive_level_reward(297)
    # {ID, index 0..3}; the server grants and re-pushes get_level_reward(675)
    # with the updated map + the granted items.
    def _level_reward_blobs(self, char_id: int) -> list:
        states = self.server.db.get_level_rewards(char_id)
        blobs = []
        for r in GD.level_reward_rows():
            rid = str(r.get("ID"))
            state = int(states.get(rid, 0) or 0)
            blobs.append(P._enc.encode_object({0: rid, 1: state}))
        return blobs

    def _push_level_rewards(self, s: Session, char_id: int) -> None:
        s.push(P.RET_LEVEL_REWARD,
               {0: sproto.encode_object_array(self._level_reward_blobs(
                   char_id))})

    def _level_pack_blobs(self, char_id: int) -> list:
        db = self.server.db
        row = db.get_character(char_id)
        player_level = int(row["level"]) if row else 0
        states = db.get_level_packs(char_id)
        blobs = []
        for r in GD.level_package_rows():
            pid = str(r.get("ID"))
            state = int(states.get(pid, 0) or 0)
            lv = int((r.get("LvTarget") or "").strip() or 0)
            # 0 locked below the target level, 1 claimable, 2 claimed
            if state == 0 and player_level >= lv:
                state = 1
            if state != int(states.get(pid, 0) or 0):
                db.set_level_pack_state(char_id, pid, state)   # persist
            blobs.append(P._enc.encode_object({0: pid, 1: state}))
        return blobs

    def _push_level_packs(self, s: Session, char_id: int) -> None:
        blobs = self._level_pack_blobs(char_id)
        s.push(P.RET_REQUEST_LEVEL_PACK,
               {0: sproto.encode_object_array(blobs)})

    # ------------------------------------------------------------------
    # welfare: daily retrieve (找回) — make-up payment for missed rewards
    # ------------------------------------------------------------------
    # The v235 RetrieveRootLogic opens on request_retrieve_info(278) and
    # fills its list from the ret_request_retrieve_info(658) push (a map of
    # retrieve_info {ID/state/count}, decoded via read_map keyed by each
    # element's ID). state 0 = buy buttons enabled, 1 = row hidden (below
    # UnlockLevel / not applicable), 2 = "retrieved today" complete flag.
    # Buying sends request_retrieve(279) {ID(string), Type(=PriceType1/2 =
    # MONEY_TYPE 1 gold / 2 diamond)}; the client's wait box is closed by the
    # FOLLOW-UP 658 push, not by an RPC reply. Reward = the row's ShowRewardID
    # DorpKeyDic key resolved per level via AdaptData -> ShowRewardData.
    _RETRIEVE_DAY_FMT = "%Y-%m-%d"

    def _retrieve_ledger(self, char_id: int) -> tuple:
        """(today, {activity id: attempts}) for the daily retrieve panel.

        The ledger is day-scoped: when the stored day is stale the counts
        reset, so each day grants one fresh make-up purchase per activity.
        """
        from datetime import datetime, timezone
        db = self.server.db
        day = datetime.now(timezone.utc).strftime(self._RETRIEVE_DAY_FMT)
        stored, counts = db.get_retrieve_state(char_id)
        if stored != day:
            counts = {}
            db.set_retrieve_state(char_id, day, counts)
        return day, counts

    def _retrieve_info_blobs(self, char_id: int) -> list:
        db = self.server.db
        row = db.get_character(char_id)
        level = int(row["level"]) if row else 1
        _, counts = self._retrieve_ledger(char_id)
        blobs = []
        for r in GD.retrieve_rows():
            rid = str(r.get("ID"))
            unlock = int((r.get("UnlockLevel") or "").strip() or 0)
            saved = int(counts.get(rid, 0))
            if unlock and level < unlock:
                state = 1                # below the level gate -> hidden
            elif saved >= 1:
                state = 2                # already collected today -> complete
            else:
                state = 0                # available
            blobs.append(P._enc.encode_object(
                {0: rid, 1: state, 2: saved}))
        return blobs

    def _push_retrieve_info(self, s: Session, char_id: int) -> None:
        s.push(P.RET_REQUEST_RETRIEVE_INFO,
               {0: sproto.encode_object_array(self._retrieve_info_blobs(
                   char_id))})

    async def h_request_retrieve_info(self, s: Session, msg) -> None:
        # Answer only with the ret_request_retrieve_info(658) push; 278 has no
        # client response class so echoing a frame on it would be dropped.
        row = self._require_char(s)
        if row is not None:
            self._push_retrieve_info(s, row["id"])

    async def h_request_retrieve(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        rid = str(msg.body.get(0) or "")
        pricetype = int(msg.body.get(1) or 0)
        day, counts = self._retrieve_ledger(char_id)

        def close_ui() -> None:
            # Always re-push the panel state so the wait box is closed even
            # on a malformed/insufficient-funds request.
            self._push_retrieve_info(s, char_id)
            s.respond(msg, {})

        if counts.get(rid, 0) >= 1:
            close_ui()                     # already collected today
            return
        r = GD.retrieve_row(rid)
        if not r:
            close_ui()                     # unknown activity
            return
        unlock = int((r.get("UnlockLevel") or "").strip() or 0)
        if unlock and int(row["level"]) < unlock:
            close_ui()                     # level gate not reached
            return
        # PriceType1 = perfect (diamond), PriceType2 = normal (ingot); the
        # client sends the MONEY_TYPE value (1 gold / 2 diamond) as `Type`.
        # Cost climbs as CountCost + AddCost * count, capped at MaxCost; the
        # count is 0 before the first daily collection so the base cost has
        # no additive term yet.
        saved = int(counts.get(rid, 0))
        if pricetype == 1:
            cost = int((r.get("PriceCost2") or "").strip() or 0) \
                + int((r.get("AddCost2") or "").strip() or 0) * saved
            cost = min(cost, int((r.get("MaxCost2") or "").strip() or 0))
            currency = economy.CURRENCY_INGOT
        else:
            cost = int((r.get("PriceCost1") or "").strip() or 0) \
                + int((r.get("AddCost1") or "").strip() or 0) * saved
            cost = min(cost, int((r.get("MaxCost1") or "").strip() or 0))
            currency = economy.CURRENCY_DIAMOND
        if db.get_currency(char_id, currency) < cost:
            close_ui()                     # not enough currency
            return
        db.add_currency(char_id, currency, -cost)
        items = GD.retrieve_items(int(row["level"]), r)
        granted = self._grant_reward_items(char_id, items)
        counts[rid] = counts.get(rid, 0) + 1
        db.set_retrieve_state(char_id, day, counts)
        self._sync_backpack(s, char_id)
        if any(iid == self._EXP_ITEM
               or GD.currency_item_currency(iid) is not None
               for iid, _ in items):
            self._refresh_attr_push(s, char_id)   # exp/money HUD sync
        if granted:
            s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(items))
        close_ui()
        log.info("char %d retrieved %s (price %d currency %d, %d items)",
                 char_id, rid, cost, currency, len(items))

    # ItemData 2001 = 经验 (character EXP): ShowRewardData rows grant it as
    # character exp, not a backpack stack.
    _EXP_ITEM = 2001

    def _grant_reward_items(self, char_id: int, items: list) -> list:
        """Grant [(item_id, count)] (currency/exp -> balances/progress, others
        -> backpack) and return the granted `item` blobs for a reward toast.

        The CLIENT crashes on an unknown id: `RewardItem.UpdateItem` ->
        `new GameItem(id, ...)` -> `GetItemDataByID(id).Type` (NullReference),
        so anything that is neither a granted token nor a REAL ItemData row
        is dropped AND excluded from the returned toast blobs. Currency rows
        (1001..1004) and exp/honor tokens (2001/2002) are ItemData rows in
        this bundle, so toasts carry only ids the client can dereference.
        """
        db = self.server.db
        granted = []
        for item_id, count in items:
            if item_id == self._EXP_ITEM:
                db.add_exp(char_id, count)
            elif item_id == 2002:                 # 荣誉 -> title exp
                self._add_title_exp(char_id, count)
            elif GD.currency_item_currency(item_id) is not None:
                db.add_currency(char_id, GD.currency_item_currency(item_id),
                                count)
            elif item_id in economy.ITEMS:
                db.add_item(char_id, item_id, count)
            else:
                log.warning("reward grant: dropping id %s (no ItemData row)",
                            item_id)
                continue
            granted.append(P._enc.encode_object(
                {0: str(item_id), 1: count}))
        return granted

    async def h_req_level_reward(self, s: Session, msg) -> None:
        # Client fires this empty request when entering a scene / opening the
        # welfare UI; the actual data rides the ret_level_reward push (296 has
        # no client response class, so nothing may be echoed on 296).
        row = self._require_char(s)
        if row is not None:
            self._push_level_rewards(s, row["id"])

    async def h_request_level_pack(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is not None:
            self._push_level_packs(s, row["id"])
        s.respond(msg, {})

    async def h_receive_level_reward(self, s: Session, msg) -> None:
        """receive_level_reward (297): {ID, index} — claim level-reward line
        (0..2) or the big reward (3) from the earn-at-level panel."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        reward_id = sproto.as_str(msg.body.get(0))
        index = self._int(msg.body.get(1), -1)
        r = GD.level_reward_row(reward_id)
        if not r:
            log.warning("%s level reward %r unknown", row["name"], reward_id)
            return
        if index not in (0, 1, 2, 3):
            return
        states = db.get_level_rewards(char_id)
        state = int(states.get(str(reward_id), 0) or 0)
        bit = 1 << index
        prof = int(row["profession"])
        show_key = {0: "XDShowReward", 1: "QJShowReward",
                    2: "NQSShowReward"}.get(prof, "NQSShowReward")
        if index == 3:
            target = int((r.get("TargetLevel") or "").strip() or 0)
            reward_item = (r.get("RewardItem") or "").strip()
            num = int((r.get("RewardNum") or "").strip() or 0)
            items = [(int(reward_item), num)] if reward_item.isdigit() else []
        else:
            target = int((r.get("TargetLevel%d" % (index + 1)) or "").strip()
                         or 0)
            items = GD.show_reward_items(
                r.get("%s%d" % (show_key, index + 1), ""))
        if state & bit:
            return                               # already claimed
        if int(row["level"]) < target:
            return                               # level gate not reached
        if index == 3 and state & 0x7 != 0x7:
            return                               # all 3 lines must be claimed
        # line rewards can cost a price (GetType==1: PriceType/PriceNum);
        # the big reward is free once all lines are claimed.
        if index != 3:
            gettype = int((r.get("GetType%d" % (index + 1)) or "").strip()
                          or 0)
            pricetype = int((r.get("PriceType%d" % (index + 1)) or "")
                            .strip() or 0)
            pricenum = int((r.get("PriceNum%d" % (index + 1)) or "").strip()
                           or 0)
            if gettype == 1 and pricenum > 0:
                currency = {0: economy.CURRENCY_GOLD,
                            1: economy.CURRENCY_INGOT,
                            2: economy.CURRENCY_DIAMOND}.get(
                                pricetype, economy.CURRENCY_GOLD)
                if db.get_currency(char_id, currency) < pricenum:
                    return                        # not enough currency
                db.add_currency(char_id, currency, -pricenum)
        granted = self._grant_reward_items(char_id, items)
        db.set_level_reward_state(char_id, str(reward_id), state | bit)
        self._sync_backpack(s, char_id)
        self._push_level_rewards(s, char_id)
        s.push(P.GET_LEVEL_REWARD, {
            0: sproto.encode_object_array(self._level_reward_blobs(char_id)),
            1: sproto.encode_object_array(granted),
        })
        self._refresh_attr_push(s, char_id)
        log.info("%s claimed level reward %s#%s (state %d -> %d, %d items)",
                 row["name"], reward_id, index, state, state | bit,
                 len(granted))

    async def h_require_level_reward(self, s: Session, msg) -> None:
        """require_level_reward (262): {ID} — claim a LevelPackageData pack
        (state 1 -> granted -> state 2). The bundle marks LevelPackageData
        obsolete, but keep the client's flow alive with the real row."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        pack_id = sproto.as_str(msg.body.get(0))
        if not GD.level_package_row(pack_id):
            log.warning("%s level pack %r unknown", row["name"], pack_id)
            return
        states = db.get_level_packs(char_id)
        state = int(states.get(str(pack_id), 0) or 0)
        if state != 1:
            return                               # locked or already claimed
        items = GD.level_package_items(pack_id)
        self._grant_reward_items(char_id, items)
        db.set_level_pack_state(char_id, str(pack_id), 2)
        self._sync_backpack(s, char_id)
        self._push_level_packs(s, char_id)
        self._refresh_attr_push(s, char_id)
        log.info("%s claimed level pack %s (%d items)", row["name"],
                 pack_id, len(items))

    async def h_facebook_link(self, s: Session, msg) -> None:
        """facebook_link (5): bind a Facebook identity to the guest account.

        Facebook login is a third-party social feature on the dead official
        backend; the revival server has no Facebook graph access, so this is
        a documented no-op ack (state 0) that lets the client's linking UI
        close cleanly. Not persisted; see docs/FEATURE_COVERAGE.md.
        """
        s.respond(msg, {0: 0, 1: sproto.as_str(msg.body.get(2)) or ""})
        log.info("facebook_link no-op ack for account %s",
                 sproto.as_str(msg.body.get(2)))

    async def h_facebook_unlink(self, s: Session, msg) -> None:
        """facebook_unlink (6): clear the Facebook binding.

        Same no-op acknowledgement as h_facebook_link — no third-party token
        exists to revoke on the revival server (see FEATURE_COVERAGE.md)."""
        s.respond(msg, {0: 0, 1: self._int(msg.body.get(4), 0)})
        log.info("facebook_unlink no-op ack for %s",
                 sproto.as_str(msg.body.get(0)))

    async def h_sync_skill_info(self, s: Session, msg) -> None:
        # Client acks the server's sync_skill_info (540) push with
        # {isLevelUp(0)}. Nothing to do server-side; consume the ack so it is
        # not logged as an unhandled tag.
        pass

    async def h_ask_confirm(self, s: Session, msg) -> None:
        # ask_confirm(601) is a server->client confirm prompt
        # {type(0), id(1 STRING), parm1(2), param2(3)}. The client's wired
        # handler (ask_confirm_handler) is an EMPTY STUB that returns null,
        # so the server never pushes it and the client never replies with the
        # {state} response class. Consume the inbound tag so the protocol
        # coverage audit's RPC list is empty; no dialog state exists to drive.
        pass

    async def h_update_game_server(self, s: Session, msg) -> None:
        servers = [P.encode_game_server(
            server_id=config.SERVER_ID,
            name=config.SERVER_NAME,
            ip=self.server.advertise_ip or s.local_ip,
            port=config.ADVERTISE_PORT,
            state=0,
            player_state=0,
            area=0,
            rank=1,
            tz=8,
            weight=0,
            new_server=0,
        )]
        s.respond(msg, {2: sproto.encode_object_array(servers)})

    async def h_visitor(self, s: Session, msg) -> None:
        account_id, key = self.server.db.get_or_create_account()
        s.account_id = account_id
        log.info("visitor login account %d (stable)", account_id)
        # response {id(0), key(1), state(2)}
        s.respond(msg, {
            0: str(account_id),
            1: key,
            2: VERIFY_OK,
        })

    async def h_verfiy(self, s: Session, msg) -> None:
        account_id = int(msg.body.get(0, "0"))
        key = msg.body.get(1, "")
        # tag 2 = versionCode (string) — accepted but not enforced
        row = self.server.db.verify_account(account_id, key)
        if row is None:
            log.info("verfiy failed for account %s", account_id)
            s.respond(msg, {0: 1})   # state 1 = bad account
            return
        s.account_id = account_id
        s.verified = True
        session_id = self.server.next_session()
        log.info("verfiy ok account %d session %d", account_id, session_id)
        servers = [P.encode_game_server(
            server_id=config.SERVER_ID,
            name=config.SERVER_NAME,
            ip=self.server.advertise_ip or s.local_ip,
            port=config.ADVERTISE_PORT,
        )]
        # response {state(0), session(1), game_server(2), user_server(3),
        #           facebook_bind(4), versionCode(5), dataVersionCode(6),
        #           downloadFlag(7), notice(8), notice_version(9)}
        # user_server is a '#'-separated list of SERVER IDS the client
        # int.Parse()s (MenuSceneController.SaveUseServer) — not a name.
        s.respond(msg, {
            0: VERIFY_OK,
            1: session_id,
            2: sproto.encode_object_array(servers),
            3: str(config.SERVER_ID),
            4: 0,
            5: config.GAME_VERSION,
            6: config.DATA_VERSION,
            7: 0,
        })

    # ------------------------------------------------------------------
    # game server (port 9555)
    # ------------------------------------------------------------------
    async def h_login(self, s: Session, msg) -> None:
        account_id = int(msg.body.get(1, "0"))
        # login.request {session(0), id(1), logintype(2), version(3),
        #                unityVersion(4), serverId(5), time(6)}
        # The game server trusts the connection: account id comes from the
        # verfiy step on the gate. Here we just accept and record.
        s.account_id = account_id or s.account_id
        s.logged_in = True
        log.info("login account %s logintype=%s", account_id,
                 msg.body.get(2))
        # Concurrent-login cap (config.MAX_ONLINE). The client's
        # login_max_count(578) handler shows the "#{200063}" too-many-players
        # notice; the login never completes (no response) and the session is
        # dropped shortly after.
        if (config.MAX_ONLINE is not None
                and self.server.online_count() > config.MAX_ONLINE):
            log.info("login account %s rejected: online=%d exceeds MAX_ONLINE=%d",
                     account_id, self.server.online_count(),
                     config.MAX_ONLINE)
            s.push(P.LOGIN_MAX_COUNT, {})
            asyncio.create_task(self._close_after(s, 1.0))
            return
        # response {type(0), versionCode(1), dataVersionCode(2), serverLevel(3)}
        # login.response.type drives NetManager.LoginResponse:
        #   type >= 2 -> CharacterListRequest / role-select UI in the Login
        #                scene (normal initial login).
        #   type == 1 -> IDENTICAL role-select behaviour when the client is on
        #                the Login scene; when NOT on the Login scene (i.e. the
        #                NetManager.ReConnectSuccess reconnect path, which
        #                sends logintype=0) it AUTO character_picks
        #                MainPlayerServerId + StartReconnecting and jumps
        #                straight back into the world.
        #   type == 0 -> treated as connection-lost (LeaveGame -> login reload).
        # So the reconnect path needs type=1 (auto-pick); every normal login
        # needs type>=2. A fresh login whose MainPlayerServerId is still -1
        # must NEVER get type=1 (auto-picking -1 would hang the client), hence
        # the current_character guard.
        logintype = int(msg.body.get(2, 0) or 0)
        auto_pick = (logintype == 0
                     and self.server.db.get_current_character(s.account_id)
                     is not None)
        s.respond(msg, {
            0: 1 if auto_pick else 2,
            1: config.GAME_VERSION,
            2: config.DATA_VERSION,
            3: 0,
        })

    async def h_character_list(self, s: Session, msg) -> None:
        rows = self.server.db.list_characters(s.account_id or 0)
        # character_list.response {character(0)} — read_map of
        # character_overview objects (same wire layout as an object array).
        # The client dereferences .general.profession, .attribute_other.level
        # and .visual on each — a flat {id,name,level,sex} blob crashes it.
        chars = [W.encode_character_overview(
            r, tutorial=1 if self.server.db.get_progress(
                r["id"], "tutorial_done") else 0,
            power=self.server.db.get_char_data(r["id"]).get("power"),
            equip=self.server.db.list_equipped_quality(r["id"]))
            for r in rows]
        s.respond(msg, {0: sproto.encode_object_array(chars)})

    async def h_character_create(self, s: Session, msg) -> None:
        # character_create.request {character: general{...}(0)}
        # The client sends a `general` object; we extract name/sex and the
        # profession (field 2: 0 Batfighter, 1 Boxer, 2 Gunner — the three
        # playable classes; PROFESSIONS maps them to weapon class + skills).
        name = None
        sex = 0
        profession = 0
        raw = msg.body.get(0)
        if isinstance(raw, (bytes, bytearray)):
            g = sproto.decode_fields(bytes(raw))
            name = g.get(0) if isinstance(g.get(0), str) else None
            # `general` has no surviving class in the decompiled dump. Accept
            # the profession on field 1 (preferred) with field 2 as fallback;
            # sex falls back to field 2 when 1 carries the profession.
            prof1 = g.get(1)
            prof2 = g.get(2)
            if isinstance(prof1, int) and prof1 in economy.PROFESSIONS:
                profession = prof1
                if isinstance(prof2, int):
                    sex = prof2
            elif isinstance(prof2, int) and prof2 in economy.PROFESSIONS:
                profession = prof2
        name_given = name is not None
        if not name:
            name = "Gangster%d" % (self.server.next_session() % 100000)
        # The client reaches character_create from two places: a brand-new
        # account (ChooseRole empty -> CreateRoleRootLogic, name typed) and
        # the choose-role screen's empty-slot "create" button
        # (ChooseRoleRootLogic -> ShowCreateRole(false)). Both expect a REAL
        # new character: create it. The only reuse is the cold-relaunch
        # idempotent case where the client re-enters create WITHOUT a name
        # (server default) or with the SAME name as an existing character —
        # there, returning the existing overview keeps the save intact
        # instead of minting a duplicate with the same gear.
        existing = self.server.db.list_characters(s.account_id or 0)
        if existing:
            if not name_given or any(r["name"] == name for r in existing):
                cur = self.server.db.get_current_character(
                    s.account_id or 0) or existing[0]
                power = self.server.db.get_char_data(cur["id"]).get("power")
                overview = W.encode_character_overview(
                    cur, tutorial=1 if self.server.db.get_progress(
                        cur["id"], "tutorial_done") else 0, power=power,
                    equip=self.server.db.list_equipped_quality(cur["id"]))
                s.respond(msg, {0: overview, 1: 0})
                return
        start_level = config.START_LEVEL
        row = self.server.db.create_character(s.account_id or 0, name, sex=sex,
                                              level=start_level,
                                              profession=profession,
                                              gold=config.STARTING_GOLD)
        if row is None:
            s.respond(msg, {1: 1})  # errno: name taken
            return
        # Start the main-story tutorial chain: the working dev server's
        # world-entry sync_mission carried mission 1001 already ACCEPTED, so a
        # fresh character must own it from the first spawn (otherwise the
        # client's mission panel/HUD have no main quest to drive and the
        # player sees "no missions" until they happen to talk to an NPC).
        self.server.db.accept_mission(row["id"], 1001)
        # seed a full starting outfit (weapon + helmet/chest/leggings/belt/
        # necklace) where every piece carries a random quality tier and a set
        # of random attributes scaled by the character level; then learn the
        # profession's real skill group.
        gear, attrs = self._seed_starting_gear(row["id"], profession, start_level)
        for skill_id in economy.PROFESSIONS[profession]["skills"]:
            self.server.db.learn_skill(row["id"], skill_id)
        # learn the starting weapon's signature skill so it appears in
        # Chara/Skills (and the bar slot 1) — the client's item panel shows it
        # on the weapon, but only learn_skill'd entries show in the skill book.
        weapon_id = next((iid for _slot, (iid, _q) in gear.items()
                          if _slot == 0), None)
        if weapon_id:
            ws = GD.weapon_skill_id(weapon_id)
            if ws:
                self.server.db.learn_skill(row["id"], int(ws))
        power, hp = W.compute_power(
            start_level, [(s, iid, q) for s, (iid, q) in gear.items()],
            profession=profession, attrs=attrs)
        self.server.db.set_char_data(row["id"], {
            "equip_quality": {str(slot): q for slot, (_id, q) in gear.items()},
            "power": power, "hp": hp,
        })
        self.server.db.set_max_hp(row["id"], hp)
        self.server.db.set_hp(row["id"], hp)
        row = self.server.db.get_character(row["id"])
        # character_create.response {character(0), errno(1)} — the client
        # reads .general.profession, .createtime and .attribute_other.level
        # off a character_overview, then immediately sends character_pick.
        overview = W.encode_character_overview(
            row, power=power,
            equip=self.server.db.list_equipped_quality(row["id"]))
        s.respond(msg, {0: overview, 1: 0})

    # random attribute pool: attribute id -> per-level value factor
    _RANDOM_ATTR_FACTORS = {
        1001: 1.2,     # ATK
        1002: 12.0,    # HP
        1003: 0.9,     # DEF
        1004: 3.0,     # HIT
        1005: 0.6,     # DGE
        1006: 1.0,     # CRI
        1007: 0.7,     # RES
    }

    def _roll_random_attrs(self, level: int, item_class: int = 1) -> list:
        """Roll an equipment piece's random attributes (the server is
        authoritative; the client only reveals them on appraise).

        Attributes are rolled FIRST; the item's quality tier is then derived
        from their combined AttInitialScore (GameItem.GetQualityByScore), so
        quality always reflects the attributes rather than being an unrelated
        die roll. The attribute quality tier is centred on the item's Class
        (EquipData.Class, 1..8): a class-1 piece lands on white/green tiers
        while a class-7+ piece lands on purple/orange/red tiers, making its
        values and its colour match its star tier instead of recycling the
        class-1 roll the way the old flat distribution did.
        """
        cls = min(8, max(1, int(item_class)))
        n = random.choice([2, 2, 3, 3, 4])
        ids = random.sample(sorted(self._RANDOM_ATTR_FACTORS),
                            k=min(n, len(self._RANDOM_ATTR_FACTORS)))
        lo = max(0, cls - 3)
        hi = min(5, cls + 1)
        boost = 0.12 + 0.05 * cls
        entries = []
        for idx, attid in enumerate(ids):
            tier = random.randint(lo, hi)
            if tier < hi and random.random() < boost:
                tier += 1
            factor = self._RANDOM_ATTR_FACTORS[attid]
            class_scale = 0.7 + 0.4 * (cls - 1) / 7.0
            value = max(1, int(level * factor * (0.5 + 0.3 * tier)
                              * class_scale * random.uniform(0.9, 1.1)))
            entries.append({"index": idx, "id": attid, "value": value,
                            "quality": tier})
        return entries

    def _ensure_weapon_skill(self, item_id: int, ra: list) -> list:
        """Attach the weapon's signature skill to its random attributes.

        The item-info popup shows SKILLS for weapons (SubType 0, from
        random_attri.skillId) and ATTRIBUTES for armor, so every weapon needs
        one skill-carrying entry or it reads as "not holding a skill". The
        skill takes index 0 so the panel maps it to the player's first attack
        slot (GetPlayerSkillLevelByPos(index + 4)).
        """
        idef = economy.ITEMS.get(item_id, {})
        if idef.get("type") != "equipment" or idef.get("slot") != 0:
            return ra
        if any(e.get("skill_id") for e in ra):
            return ra
        skill = GD.weapon_skill_id(item_id)
        if not skill:
            return ra
        ra = [dict(e, index=i + 1) for i, e in enumerate(ra)]
        # quality=99 keeps the skill entry OUT of _appraised_quality's score
        # table (> len(qrows)) so it never inflates the weapon's tier.
        ra.insert(0, {"index": 0, "id": 0, "value": 1, "quality": 99,
                      "skill_id": skill, "quality_id": ""})
        return ra

    def _seed_starting_gear(self, char_id: int, profession: int,
                            level: int) -> tuple:
        """Full random starting outfit (real EquipData rows): a class weapon
        at a random tier plus the matching helmet/chest/leggings/belt/
        necklace. Each piece's random attributes are rolled first and its
        quality tier is derived from their score (GD._appraised_quality), so
        a piece's colour/quality always matches its attributes. The worn
        pieces live in equip_slots only — never duplicated into the bag."""
        # Starter gear tier follows the starting level (LVL1 at level 1-10,
        # up to LVL8 at 71-80) so a fresh character gets age-appropriate gear
        # that scales with its world-entry stats instead of a random top-tier
        # hand-out.
        tier = min(8, max(1, (level + 9) // 10))
        base = (profession + 1) * 10000 + (tier - 1) * 100
        gear = {}
        attrs = {}
        for slot in (0, 1, 2, 3, 4, 5):
            item_id = base + slot + 1   # +1 weapon, +2..+6 head..necklace
            if item_id not in economy.ITEMS:
                continue
            random_attri = self._roll_random_attrs(level, item_class=tier)
            if slot == 0:
                random_attri = self._ensure_weapon_skill(item_id, random_attri)
            quality = GD._appraised_quality(item_id, random_attri)
            gear[slot] = (item_id, quality)
            attrs[item_id] = {"quality": quality, "level": 0, "appraise": 1,
                              "random_attri": random_attri}
            self.server.db.set_equipped(char_id, slot, item_id)
            self.server.db.set_item_attr(char_id, item_id, **attrs[item_id])
        return gear, attrs

    async def h_character_pick(self, s: Session, msg) -> None:
        char_id = msg.body.get(0)
        row = self.server.db.get_character(char_id)
        if row is None or (row["account_id"] != (s.account_id or 0)):
            s.respond(msg, {0: 1})  # errno 1: not found
            return
        s.picked_character = row
        self.server.register_session(row["id"], s)
        self.server.db.set_current_character(row["account_id"], char_id)
        # v235 pick success reply. The dev server's captured frame is {0:1}:
        # PickResponse does NOT act on errno=1, so the client stays connected
        # and consumes the world-entry pushes below, then the gate handoff
        # close forces the fresh game connection (which auto-picks back in via
        # the logintype=0 -> login.type=1 rule in h_login). errno=0 would make
        # PickResponse LeaveGame() at once and DROP the pipelined pushes; an
        # EMPTY body leaves PickResponse without its completion.
        s.respond(msg, {0: config.PICK_RESPONSE_ERRNO})
        # Legacy saves created before the mission-seed fix have an EMPTY
        # mission table, so the quest HUD/panel would show nothing (the main
        # quest is driven by an accepted Class-1 mission). Backfill the
        # chain start for low-level empty saves once, here at pick time (NOT
        # in every _sync_missions — that would re-grant a just-completed
        # mission before the completion handler accepts its successor).
        # h_character_create already seeds 1001 for new characters.
        if not self.server.db.list_missions(row["id"]) \
                and int(row["level"] or 1) <= 5:
            self.server.db.accept_mission(row["id"], 1001)
        # baseline syncs right after pick: skills + friends + storage
        self._sync_skills(s, row["id"])
        await self._push_friend_info(s)
        rows_storage = self.server.db.list_storage(row["id"])
        s.push(P.RET_REQUEST_UPDATE_STORAGEPACK,
               {0: sproto.encode_object_array(
                   [P.encode_item_stack(r["item_id"], r["count"])
                    for r in rows_storage])})
        # Gate-side world entry: the client loads the map scene on THIS
        # connection (enter_map buffers main_player_create; the real client
        # answers map_ready here or on a fresh game connection).
        self._begin_world_entry(s, row)
        # Gate -> game handoff. The v235 client does NOT finish the scene load
        # on the gate connection — it opens a fresh game connection only after
        # the gate closes, then re-logs-in and sends map_ready (h_map_ready
        # re-kicks the world entry there). Without the close the loading bar
        # parks at 90-98% forever (boot-stuck). If the client DID enter the
        # world on this connection (map_ready/h_enter_map) the close is
        # skipped so an in-world session is never torn down.
        if config.GATE_HANDOFF_CLOSE:
            asyncio.create_task(self._close_after(s, 1.5))

    def _ensure_weapon_skill_learned(self, char_id: int, weapon_item_id: int) -> None:
        """Learn the equipped weapon's signature skill if it is missing.

        The client shows a weapon's skill in its item panel (random attrs),
        but the skill bar/book only lists CHARACTER skill_info entries, so a
        weapon skill that was never learn_skill'd stays invisible (empty bar).
        """
        ws = GD.weapon_skill_id(weapon_item_id)
        if ws and not self.server.db.get_skill(char_id, int(ws)):
            self.server.db.learn_skill(char_id, int(ws))

    def _push_main_player_create(self, s: Session, wp) -> None:
        # encode_main_player_create returns the complete main_player_create
        # .request body ({0: character, 1: movement}). Push it verbatim:
        # wrapping it again in {0: ...} made the client decode that inner
        # object as `character` (reading the blob length as an int size ->
        # "read invalid integer size"), so the player never spawned and the
        # loading bar parked at the 0.9 cap.
        # The weapon's signature skill must be in the learned set or the bar
        # stays empty; heal pre-fix characters that predate weapon-skill
        # learning at creation.
        equipped_weapon = self.server.db.get_equipped(wp.char_id, 0)
        if equipped_weapon:
            self._ensure_weapon_skill_learned(wp.char_id, equipped_weapon)
        skill_rows = self.server.db.list_skills(wp.char_id)
        skills = [(r["skill_id"], r["level"]) for r in skill_rows]
        equip = self.server.db.list_equipped_quality(wp.char_id)
        attr_map = self.server.db.list_item_attrs(wp.char_id)
        refine = self.server.db.get_refine_levels(wp.char_id)
        power, hp = W.compute_power(wp.level, equip,
                                    profession=wp.profession, attrs=attr_map,
                                    refine=refine)
        data = self.server.db.get_char_data(wp.char_id)
        data["power"] = power
        self.server.db.set_char_data(wp.char_id, data)
        done = bool(self.server.db.get_progress(wp.char_id, "download_done"))
        gm = self.server.db.get_guild_by_member(wp.char_id)
        guild_id = gm["id"] if gm else 0
        # persisted bar-slot assignments (change_skill_position) override the
        # dev-default layout; the spawn blob and the skill sync must agree.
        skill_pos = GD.build_skill_positions(
            [r["skill_id"] for r in skill_rows],
            persisted_pos={r["skill_id"]: r["pos"] for r in skill_rows})
        s.push_raw(P.MAIN_PLAYER_CREATE, W.encode_main_player_create(
            wp, skills=skills, equip=equip, equip_attrs=attr_map,
            power=power, hp=hp, download=2 if done else 0,
            refine=refine, guild_id=guild_id, skill_positions=skill_pos,
            skill_index=int(data.get("skill_index", 0) or 0),
            pk_mode=wp.pk_mode, title_level=wp.title_level,
            title_exp=wp.title_exp, dance_state=wp.dance_state,
            dance_id=wp.dance_id,
            potion_index=wp.potion_index if wp.potion_index else None,
            mount_id=wp.mount_id, mount_color=wp.mount_color))
        # the HUD's MaxHP/ATK come from attribute_all, not the spawn blob, so
        # sync the character's real hp/max_hp/level right after spawn, plus
        # the weapon item id so the in-world character shows the equipped gun
        gold = self.server.db.get_currency(wp.char_id, economy.CURRENCY_GOLD)
        diamond = self.server.db.get_currency(
            wp.char_id, economy.CURRENCY_DIAMOND)
        ingot = self.server.db.get_currency(wp.char_id, economy.CURRENCY_INGOT)
        weapon_id = next((iid for s, iid, _q in equip if s == 0), None)
        s.push_raw(P.AOI_UPDATE_ATTRIBUTE, P.encode_aoi_update_attribute(
            wp.char_id, hp, 0, wp.level, hp, gold, diamond, power, weapon_id,
            W._equip_visual_parts(equip, wp.profession), ingot=ingot,
            mount_id=wp.mount_id, mount_color=wp.mount_color))
        # sync_common_data -> PlayerCommonData.SyncCommonData ->
        # ResetFunctionUnlockData(): populates the per-function unlock state that
        # the Bag/Gang/Ranking buttons read (PlayerCommonData.IsFunctionUnlock).
        # Without this push those buttons stay hidden even at level 80.
        # server_level(13)/start_time(14) drive PlayerCommonData.
        # ServerLevelSealRatio(): the client assumes ServerLevel=0 when the
        # tags are absent, so past level ~4 it starts INHIBITING displayed exp
        # (LevelSealData ID = level diff, inhibit < 1.0). Send a future
        # start_time (next-seal countdown) so the seal reports inactive
        # (ratio 1.0) across the whole 1..MAX_LEVEL range.
        #
        # WIRE TAGS ARE OFFSET BY +1 for tags 2..14 (tag 1 is deprecated on
        # the wire and the decompiled encode/decode both use 2..14): 2 =
        # time_offset, 3 = daily_mission_refresh_time, 4 = pvp_scale, 9 =
        # func_info (map), 12 = seed (InitRandom), 13 = server_level,
        # 14 = start_time. The old spec used property numbers (1/2/3/12/13),
        # which landed the pvp_scale value in daily_mission_refresh_time and
        # the start_time in server_level — PvpScale read 0 in PvP damage and
        # the seal never reported inactive.
        now = int(time.time())
        s.push(P.SYNC_COMMON_DATA, {
            0: now,
            2: 0,                       # time_offset
            3: 10000,                   # daily_mission_refresh_time (dev value)
            4: 10000,                   # pvp_scale (1.0)
            12: random.getrandbits(31),  # seed feeds the client LCG
            13: config.MAX_LEVEL,       # server_level (no active seal)
            14: now + 31536000,         # start_time in the future
        })
        # populate the EQUIP_BACKPACK container (the Bag) with the character's
        # items; without this the bag is empty at spawn.
        self._sync_backpack(s, wp.char_id)
        # Only characters that already finished the download get start_enter_game
        # here: it sets PlayerData.IsFinishDownload=true (closing the download
        # panel) and refreshes the function buttons. New characters must see the
        # download panel, so they get this push from h_download_finish instead.
        if done:
            s.push(P.START_ENTER_GAME, {0: 1})

    async def _close_after(self, s: Session, delay: float) -> None:
        """Close the gate connection to trigger the client's game handoff.

        Skipped once the client proved it entered the world on this connection
        (map_ready / enter_map) — an in-world session must stay alive.
        """
        await asyncio.sleep(delay)
        if not s.closed and not s.world_entered:
            await s.close()

    def _push_video_info(self, s: Session, char_id: int) -> None:
        """sync_watch_video_info(692) — initialise the rewarded-ad counters.

        The client's menu "watch video" button is disabled until
        VideoTimes < VideoMaxTimes and stays blank (+0) without the
        per-ad diamond, so every world entry must re-sync
        {cur_times, max_times, every_time} or the button is dead.
        """
        db = self.server.db
        v = economy.VIDEO_REWARD
        cap, diamond = v["daily_cap"], v["diamond_per_ad"]
        if (db.get_progress(char_id, "ad_day") or 0) != economy.day_key():
            db.set_progress(char_id, "ad_day", economy.day_key())
            db.set_progress(char_id, "ad_watched", 0)
        cur = db.get_progress(char_id, "ad_watched") or 0
        s.push(P.SYNC_WATCH_VIDEO_INFO,
               {0: min(cur, cap), 1: cap, 2: diamond})

    async def h_map_ready(self, s: Session, msg) -> None:
        # This is the client's answer to enter_map. It does NOT prove the
        # scene finished loading: the v235 client sends map_ready
        # unconditionally right after the game-server login
        # (NetManager._OnConnectToGameServer -> LoadingWindow.isSendMapReady),
        # and again when OnLoadingOver fires. So here we must (re)kick the
        # world entry ourselves when this connection hasn't been through the
        # gate pick (the reconnect/game connection in our single-port setup).
        wp = getattr(s, "pending_world_player", None)
        from_db = wp is None and bool(s.account_id)
        if from_db:
            # The game connection: reproduce the dev's world-entry sequence
            # (enter_map -> main_player_create -> world data) on THIS
            # connection. The scene loads only when enter_map is processed
            # here; the gate connection's earlier pushes are dropped on the
            # reconnect, which is what left the loading bar parked at 98%.
            row = self.server.db.get_current_character(s.account_id)
            if row is not None:
                wp = W.WorldPlayer(s, row["id"], row["name"], row["level"],
                                   row["sex"], row["profession"])
                wp.map_id, wp.pos = entry_spawn(row)
                wp.potion_index = int(row["potion_index"] or 0)
                wp.line_index = 0
                wp.weapon_item_id = self.server.db.get_equipped(row["id"], 0)
                wp.equip = self.server.db.list_equipped_quality(row["id"])
                wp.pk_mode = int(row["pk_mode"] or 0)
                wp.mount_id, wp.mount_color = self._mounted_state(row["id"])
                _t = self.server.db.get_title(row["id"])
                wp.title_level, wp.title_exp = _t["level"], _t["exp"]
        if wp is None:
            return
        # map_ready for a COPY scene (enter_copy_scene pushed enter_map to
        # the copy's map): the copy manager drives the scene locally, so just
        # acknowledge — re-entering the world here would drag the client back
        # to the city mid-copy.
        if s.copy_scene is not None:
            s.pending_world_player = None
            s.world_player = wp
            s.world_entered = True
            return
        s.pending_world_player = None
        s.world_player = wp
        s.world_entered = True
        if from_db:
            s.push(P.ENTER_MAP,
                   {0: wp.map_id, 1: wp.line_index, 2: config.LINE_COUNT})
            self._push_main_player_create(s, wp)
            # The gate's post-pick skill sync is dropped on the game reconnect,
            # and the spawn blob carries the template's (gunner) skills, so
            # resend this character's real skill set here (buffered + applied
            # after the scene loads, in order after main_player_create).
            self._sync_skills(s, wp.char_id)
        self._push_video_info(s, wp.char_id)
        for other in self.server.world.others(wp.map_id, wp.char_id):
            s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
        for npc in self.server.world.npcs_in(wp.map_id):
            s.push(P.NPC_CREATE, {0: npc.blob()})
        self.server.world.join(wp)
        # tell everyone already here about the newcomer
        self.server.world.broadcast_raw(wp.map_id, P.AOI_ADD,
                                    	W.encode_aoi_add(wp),
                                    exclude=wp.char_id)
        self._check_daily_mission_map(s, wp.char_id, wp.map_id)
        # the client's mission dictionary is populated ONLY from pushes: at
        # world entry it is still empty (the replayed dev burst is gone), so
        # without this sync a returning player's accepted missions (and the
        # HUD current-mission target / mission-NPC accept states) stay blank
        # until the first move. Push the full list every entry.
        self._sync_missions(s, wp.char_id)
        log.info("%s entered map %s (line %s)", wp.name, wp.map_id,
                 wp.line_index)

    def _begin_world_entry(self, s: Session, row) -> None:
        """Start the server-driven world entry for a picked character.

        Real client flow (NetReceiver / LoadingUIRoot / ObjManager):
        the SERVER pushes enter_map(503) {mapInfoId, line_index,
        line_count} and then main_player_create(504) immediately after.
        enter_map makes the client stop processing frames
        (NetLogic.CanProcessPack = false in enter_map_handler) and load the
        map scene; the buffered main_player_create is processed once the
        scene's SceneController.Awake re-enables the packet pump, spawning
        the main player (ObjManager.CreateMainPlayer ->
        GameManager.IsSceneReady = true). Only THEN does the loading bar
        pass 90% (LoadingUIRoot caps it at 0.9 while !IsSceneReady), fire
        OnLoadingOver and send map_ready(100) — so a server that waits for
        map_ready before sending main_player_create deadlocks the loading
        screen at exactly 90% with only the BGM playing. The aoi/npc bursts
        go out after map_ready, when the scene is truly ready for them.
        """
        # 0 means "never entered the world yet"; fall back to the main city.
        # NEVER default to map "1" — in the client's MapInfoData table that is
        # the LoadingScene placeholder, and entering it hangs the loader.
        map_id, pos = entry_spawn(row)
        wp = W.WorldPlayer(s, row["id"], row["name"], row["level"],
                           row["sex"], row["profession"])
        wp.map_id = map_id
        wp.potion_index = int(row["potion_index"] or 0)
        wp.line_index = 0
        wp.pos = pos
        wp.weapon_item_id = self.server.db.get_equipped(row["id"], 0)
        wp.equip = self.server.db.list_equipped_quality(row["id"])
        wp.pk_mode = int(row["pk_mode"] or 0)
        wp.mount_id, wp.mount_color = self._mounted_state(row["id"])
        _t = self.server.db.get_title(row["id"])
        wp.title_level, wp.title_exp = _t["level"], _t["exp"]
        s.pending_world_player = wp
        # Match the original (working) server: push ONLY enter_map then
        # main_player_create here. The 50 verbatim dev pushes are not replayed
        # — they were responses/pushes that must not be injected as
        # session-less pushes before the scene exists. AOI/NPC go out on
        # map_ready (h_map_ready) once the client reports the scene is ready.
        s.push(P.ENTER_MAP, {
            0: map_id,          # mapInfoId (string)
            1: 0,               # line_index
            2: config.LINE_COUNT,
        })
        # main_player_create follows enter_map: the client buffers it while
        # the scene loads and spawns the player from it (releases the 90% cap).
        self._push_main_player_create(s, wp)

    async def h_enter_map(self, s: Session, msg) -> None:
        # Legacy request form (tests / reconnect helpers). The real client
        # never requests enter_map — the server pushes it after pick, and
        # the client answers with map_ready.
        map_id = msg.body.get(0, economy.MAIN_CITY_MAP)
        line_index = msg.body.get(1, 0)
        row = getattr(s, "picked_character", None)
        if row is None:
            rows = self.server.db.list_characters(s.account_id or 0)
            row = rows[0] if rows else None
        if row is None:
            return
        # re-read live state (pk_mode / potion_index / pos / hp) — the cached
        # picked_character row is a login-time snapshot.
        row = self.server.db.get_character(row["id"]) or row
        if isinstance(map_id, int):
            map_id = str(map_id)
        wp = W.WorldPlayer(s, row["id"], row["name"], row["level"],
                           row["sex"], row["profession"])
        wp.map_id = map_id
        wp.line_index = line_index
        wp.pos = {
            "x": row["pos_x"], "y": row["pos_y"],
            "z": row["pos_z"], "o": row["pos_o"],
        }
        # A city respawn with an all-zero DB pos must land on the canonical
        # birth point, not whatever the client's navmesh picks for 0,0,0.
        if map_id == economy.MAIN_CITY_MAP and \
                wp.pos == {"x": 0, "y": 0, "z": 0, "o": 0}:
            wp.pos = dict(economy.MAIN_CITY_SPAWN)
        wp.weapon_item_id = self.server.db.get_equipped(row["id"], 0)
        wp.equip = self.server.db.list_equipped_quality(row["id"])
        wp.pk_mode = int(row["pk_mode"] or 0)
        _t = self.server.db.get_title(row["id"])
        wp.title_level, wp.title_exp = _t["level"], _t["exp"]
        s.pending_world_player = wp
        refine = self.server.db.get_refine_levels(row["id"])
        gm = self.server.db.get_guild_by_member(row["id"])
        s.respond(msg, {0: W.encode_main_player_create(
            wp, refine=refine, guild_id=gm["id"] if gm else 0,
            pk_mode=wp.pk_mode, title_level=wp.title_level,
            title_exp=wp.title_exp,
            potion_index=int(row["potion_index"] or 0),
            mount_id=wp.mount_id, mount_color=wp.mount_color)})
        for other in self.server.world.others(map_id, row["id"]):
            s.push_raw(P.AOI_ADD, W.encode_aoi_add(other))
        for npc in self.server.world.npcs_in(map_id):
            s.push(P.NPC_CREATE, {0: npc.blob()})
        self.server.world.broadcast_raw(map_id, P.AOI_ADD,
                                    	W.encode_aoi_add(wp),
                                    exclude=row["id"])
        self.server.world.join(wp)
        s.world_player = wp
        s.world_entered = True
        self._check_daily_mission_map(s, row["id"], map_id)
        self._sync_missions(s, row["id"])
        log.info("%s entered map %s (line %s)", row["name"], map_id, line_index)

    async def h_move(self, s: Session, msg) -> None:
        wp = s.world_player
        if wp is None:
            return
        # move.request {pos(0), moving(1), index(2), parm(3)}
        pos_raw = msg.body.get(0)
        if isinstance(pos_raw, (bytes, bytearray)):
            wp.pos = P.decode_position(bytes(pos_raw))
        moving = bool(msg.body.get(1, False))
        wp.moving = moving
        wp.walk = moving
        # The client only broadcasts while the position actually changes
        # (SynPlayerPosition sends moving=base.IsMoving); when the mover's
        # frame reports not-moving the observers must STOP the ghost, so the
        # server relays aoi_stop_move(513) (aoi_update_move only queues
        # AddMovePoint — it never stops). Both bodies are a FULL
        # `{0: character_aoi_move}` push; wrapping them again in `{0: blob}`
        # makes the client read the blob length as `id` and drop the frame.
        if moving:
            self.server.world.broadcast_raw(
                wp.map_id, P.AOI_UPDATE_MOVE, W.encode_aoi_update_move(wp),
                exclude=wp.char_id,
            )
        else:
            self.server.world.broadcast_raw(
                wp.map_id, P.AOI_STOP_MOVE, W.encode_aoi_update_move(wp),
                exclude=wp.char_id,
            )
        self._progress_visit_missions(s, wp.char_id, wp.map_id)

    def _progress_visit_missions(self, s: Session, char_id: int,
                                 map_id: str) -> None:
        """Advance active 'visit' missions whose target map the player entered."""
        for row in self.server.db.list_missions(char_id):
            if row["state"] != 0:
                continue
            mdef = economy.MISSIONS.get(row["mission_id"])
            if not mdef or mdef.get("type") != "visit":
                continue
            if str(mdef.get("map_id")) != str(map_id):
                continue
            target = mdef.get("count", 1)
            progress = min(row["progress"] + 1, target)
            self.server.db.set_mission_progress(
                char_id, row["mission_id"], progress,
                1 if progress >= target else 0)
        self._check_daily_mission_map(s, char_id, map_id)
        self._sync_missions(s, char_id)

    def _chat_sender_payload(self, wp, row: dict) -> tuple:
        """(comb_value, guild_id, guild_name) for a chat sender."""
        db = self.server.db
        equip = db.list_equipped_quality(wp.char_id)
        attr_map = db.list_item_attrs(wp.char_id)
        power, _ = W.compute_power(row["level"], equip,
                                   profession=row["profession"],
                                   attrs=attr_map,
                                   refine=db.get_refine_levels(wp.char_id))
        guild = db.get_guild_by_member(wp.char_id)
        return power, (guild["id"] if guild else 0), (guild["name"] if guild else "")

    @staticmethod
    def _chat_item_from_row(row: dict) -> bytes:
        try:
            intdata = json.loads(row["intdata"] or "[]")
        except ValueError:
            intdata = []
        try:
            stringdata = json.loads(row["stringdata"] or "[]")
        except ValueError:
            stringdata = []
        return P.encode_chat_item(
            row["sender_id"], row["sender_name"], row["chat_info"],
            row["chattype"], profession=row["profession"],
            level=row["level"], comb_value=row["comb_value"],
            tell_id=row["target_id"], linktype=row["linktype"],
            intdata=intdata, stringdata=stringdata,
            guild_id=row["guild_id"], guild_name=row["guild_name"])

    def _ret_chat_body(self, items) -> dict:
        return {0: sproto.encode_object_array(list(items))}

    async def h_chat(self, s: Session, msg) -> None:
        # chat.request {0 tellId, 1 tellName, 2 chatInfo, 3 chattype,
        #               4 linktype, 5 intdata, 6 stringdata}
        wp = s.world_player
        if wp is None:
            return
        row = self.server.db.get_character(wp.char_id)
        if row is None:
            return
        chattype = int(msg.body.get(3, 0) or 0)
        linktype = int(msg.body.get(4, -1) if msg.body.get(4) is not None else -1)
        tell_id = int(msg.body.get(0, 0) or 0)
        tell_name = msg.body.get(1) or ""
        chat_info = msg.body.get(2) or ""
        intdata = msg.body.get(5) or []
        stringdata = msg.body.get(6) or []

        power, guild_id, guild_name = self._chat_sender_payload(wp, row)
        item_blob = P.encode_chat_item(
            wp.char_id, row["name"], chat_info, chattype,
            profession=row["profession"], level=row["level"],
            comb_value=power, tell_id=tell_id, tell_name=tell_name,
            linktype=linktype, intdata=intdata, stringdata=stringdata,
            guild_id=guild_id, guild_name=guild_name)
        body = self._ret_chat_body([item_blob])
        db = self.server.db
        if chattype == 5:   # PRIVATE — live to recipient, queued when offline
            if tell_id != wp.char_id:
                db.add_chat(wp.char_id, row["name"], row["profession"],
                            row["level"], power, guild_id, guild_name,
                            chattype, linktype, chat_info, intdata, stringdata,
                            target_id=tell_id)
                target = self.server.world.get_player_anywhere(tell_id)
                if target is not None and target.char_id != wp.char_id:
                    target.conn.send_raw(P.encode_frame(P.RET_CHAT, None, body))
            # echo to the sender so their own line shows up
            s.push(P.RET_CHAT, body)
        elif chattype == 4:   # GUILD — members only; drops when guildless
            if not guild_id:
                log.info("char %d chat dropped: no guild", wp.char_id)
                return
            db.add_chat(wp.char_id, row["name"], row["profession"],
                        row["level"], power, guild_id, guild_name,
                        chattype, linktype, chat_info, intdata, stringdata)
            member_ids = {m["char_id"] for m in db.list_guild_members(guild_id)}
            for p in self.server.world.players():
                if p.char_id in member_ids:
                    p.conn.send_raw(P.encode_frame(P.RET_CHAT, None, body))
        elif chattype == 2:   # WORLD — global broadcast via loudspeaker 5026
            # ChatUIRootLogic.UpdateSendInfo disables the WORLD send button
            # when the bag holds no item 5026 (loudspeaker) and never spends
            # it; the server must consume one per message or the counter stays
            # forever. Drop the send when the player ran out (the UI won't
            # let it happen, but a stale frame could).
            if db.get_item_count(wp.char_id, 5026) <= 0:
                return
            db.add_item(wp.char_id, 5026, -1)
            idx = db.get_item_index(wp.char_id, 5026)
            remaining = db.get_item_count(wp.char_id, 5026)
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_ITEM_BACKPACK, idx,
                P.encode_gameitem(idx, 5026, stack=remaining)))
            db.add_chat(wp.char_id, row["name"], row["profession"],
                        row["level"], power, guild_id, guild_name,
                        chattype, linktype, chat_info, intdata, stringdata)
            self.server.world.broadcast_all(P.RET_CHAT, body)
        elif chattype == 0:   # SYSTEM — server-generated, not a player send
            db.add_chat(wp.char_id, row["name"], row["profession"],
                        row["level"], power, guild_id, guild_name,
                        chattype, linktype, chat_info, intdata, stringdata)
            self.server.world.broadcast_all(P.RET_CHAT, body)
        else:   # NORMAL(1) / TEAM(3) / NOTIFY(6) / BROADCAST(7) — local map
            db.add_chat(wp.char_id, row["name"], row["profession"],
                        row["level"], power, guild_id, guild_name,
                        chattype, linktype, chat_info, intdata, stringdata)
            self.server.world.broadcast(wp.map_id, P.RET_CHAT, body)

    async def h_req_offline_chat(self, s: Session, msg) -> None:
        # req_offline_chat (168): client asks ONCE at init for channel history
        # + undelivered private messages. Serve pending private mail plus the
        # recent WORLD/GUILD history so the tabs re-populate after restart.
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        items = []
        priv = db.pending_private_chat(char_id)
        for r in priv:
            items.append(self._chat_item_from_row(r))
        for r in db.recent_chat(2, limit=20):
            items.append(self._chat_item_from_row(r))
        guild = db.get_guild_by_member(char_id)
        if guild is not None:
            for r in db.recent_chat(4, guild_id=guild["id"], limit=20):
                items.append(self._chat_item_from_row(r))
        db.clear_private_chat(char_id)
        if items:
            s.push(P.RET_OFFLINE_CHAT, self._ret_chat_body(items))
        # The mailbox has NO fetch request (FriendInfo.UserMailList is
        # populated ONLY by mail_update(531) pushes), so re-deliver every
        # persisted mail here — the client's one-and-only init call.
        self._push_mail_updates(s, char_id)

    def _push_mail_updates(self, s: Session, char_id: int) -> None:
        # mail_update.request tags (FriendInfo.UpdateMailData): mailId(0)
        # sendertype(1) title(3) senderTime(4) receiveId(5) readTime(6)
        # context(7) mailState(8) sortTime(9) items(10 map) expireday(11).
        # readTime>0 = read; mailState mirrors the client's ReadMail turn.
        for m in self.server.db.list_mails(char_id):
            read = 1 if m["read"] else 0
            s.push_raw(P.MAIL_UPDATE, P.encode_mail_update(
                m["id"], 5, m["title"], m["created_at"], char_id,
                read, m["body"], read, m["created_at"]))

    async def h_heart_beat(self, s: Session, msg) -> None:
        # heart_beat.request {time(0), time2(1)}
        client_time = msg.body.get(0, 0)
        s.respond(msg, {0: client_time, 1: int(time.time())})

    async def h_leave_game(self, s: Session, msg) -> None:
        wp = s.world_player
        if wp is not None:
            row = self.server.db.get_character(wp.char_id)
            if row is not None:
                self.server.db.save_position(
                    wp.char_id, wp.map_id,
                    wp.pos["x"], wp.pos["y"], wp.pos["z"], wp.pos["o"])
            self.server.world.leave(wp)
            s.world_player = None
        s.respond(msg, {})
        await s.close()

    async def h_refresh_online_state(self, s: Session, msg) -> None:
        s.respond(msg, {})

    async def h_update_client_state(self, s: Session, msg) -> None:
        s.respond(msg, {})

    async def h_game_check(self, s: Session, msg) -> None:
        s.respond(msg, {})

    async def h_retrieve_account(self, s: Session, msg) -> None:
        # Not supported in the revival (Facebook/Google bind unavailable).
        s.respond(msg, {0: 1})

    # ------------------------------------------------------------------
    # economy helpers
    # ------------------------------------------------------------------
    def _require_char(self, s: Session):
        """Return the picked character row, or None (client not ready).

        The pick-time snapshot goes stale the moment the world mutates the
        character (exp/level-ups, currency spends): level-gated handlers
        (level rewards, retrieve, shop windows, big packs) must read the live
        row, so re-fetch by id and keep the session handle fresh.
        """
        row = getattr(s, "picked_character", None)
        if row is not None:
            fresh = self.server.db.get_character(row["id"]) or row
            s.picked_character = fresh
            return fresh
        rows = self.server.db.list_characters(s.account_id or 0)
        return rows[0] if rows else None

    @staticmethod
    def _int(value, default=None):
        """Coerce a decoded field to int (client sends ids as strings)."""
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _ack(self, s: Session, msg: P.IncomingMessage, status: int = 0):
        """Acknowledge a request whose client tag registers ONLY a request
        class (no response class). Every frame on such a tag — reply or push
        — is decoded by the client with that request class, and its field 0
        is a STRING, so an int status there makes read_string() throw and
        desync the session. Mirror the status into a string field 0."""
        s.respond(msg, {0: str(int(status))})

    async def h_start_download(self, s: Session, msg) -> None:
        # Client asks to begin downloading the missing asset bundles. Ack so
        # its wait box closes; the actual download runs against the resource
        # CDN (see tools/assets) which hosts the bundles at mServerUrl.
        s.respond(msg, {})

    async def h_download_finish(self, s: Session, msg) -> None:
        # Client finished downloading and clicked "Claim Reward". The client
        # opens a 10s wait box on tag 270 (DownLoadResRootLogic.
        # OnClickDownloadFinishBtn), so ALWAYS answer it first.
        s.respond(msg, {})
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        if db.get_progress(row["id"], "download_done"):
            return  # reward + download flag are one-shot per character
        db.set_progress(row["id"], "download_done", 1)
        # Exact DownloadRewardData id "1" reward (what the client previews):
        # 9301 x1 (q0), 9011 x10 (q2), 9001 x20 (q0), 5026 x5 (q1).
        reward = [(9301, 1, 0), (9011, 10, 2), (9001, 20, 0), (5026, 5, 1)]
        for item_id, count, _q in reward:
            db.add_item(row["id"], item_id, count)
        stacks = [P.encode_reward_item(iid, cnt, q) for iid, cnt, q in reward]
        s.push(P.SHOW_REWARD_ITEMS_TIPS, {0: sproto.encode_object_array(stacks)})
        self._sync_backpack(s, row["id"])
        # download complete: close the download UI, set IsFinishDownload=true and
        # refresh the function buttons (Bag/Gang/Ranking unlock now that
        # CanCheckFunction's IsDownload gate is satisfied).
        s.push(P.START_ENTER_GAME, {0: 1})
        log.info("%s claimed download reward", row["name"])

    def _grant_mission_rewards(self, s: Session, char_id: int,
                               reward: dict) -> None:
        db = self.server.db
        # Real MissionData rewards resolve through ShowRewardData as a flat
        # [(item_id, count)] list mixing currency/exp ids (1001/2001...);
        # `_grant_reward_items` routes those to balances and real rows to the
        # bag. The toast blobs are returned encoded, so push the panel only.
        raw_items = reward.get("_items")
        if raw_items is not None:
            self._grant_reward_items(char_id, raw_items)
            tips = [(int(iid), cnt) for iid, cnt in raw_items if cnt]
            if tips:
                s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(tips))
            # exp (2001) / honor (2002) / currency rewards change combat
            # level or title; push the refreshed attributes so the HUD catches
            # up
            if any(iid in (self._EXP_ITEM, 2002) or
                   GD.currency_item_currency(iid) is not None
                   for iid, _ in raw_items):
                self._refresh_attr_push(s, char_id)
            return
        gold = reward.get("gold", 0)
        diamond = reward.get("diamond", 0)
        items = reward.get("items", {})
        if gold:
            db.add_currency(char_id, economy.CURRENCY_GOLD, gold)
        if diamond:
            db.add_currency(char_id, economy.CURRENCY_DIAMOND, diamond)
        for item_id, count in items.items():
            db.add_item(char_id, item_id, count)
        tips = ([(1001, gold)] if gold else []) + \
               ([(1003, diamond)] if diamond else []) + \
               [(int(k), v) for k, v in items.items()]
        s.push(P.SHOW_REWARD_ITEMS_TIPS, P.encode_reward_tips(tips))

    def _sync_missions(self, s: Session, char_id: int) -> None:
        """Push sync_mission(519): every active mission (ownmission map).

        The client's sync_mission.request also carries last_missionId(1) and
        sidedone_mission(2): the world-entry capture from the working dev
        server used last_missionId="-1" alongside a map that already held the
        player's current (Class-1) main mission, so the SyncMissionList
        auto-accept of `last_missionId.NextID` was correctly skipped. Mirror
        that here — the server always pushes the current mission, so a
        sentinel last_missionId prevents the client from self-advancing to a
        row the server hasn't granted yet.
        """
        rows = self.server.db.list_missions(char_id)
        # DB state 0=active/1=done maps onto the client's MISSION_STATE
        # ACCEPTED=1/COMPLETE=2; claimed rows are deleted from the table.
        blobs = [P.encode_mission_state(
                     r["mission_id"], r["progress"],
                     1 if r["state"] == 0 else 2,
                     server_time=r["accepted_at"])
                 for r in rows]
        active_main = max((int(r["mission_id"]) for r in rows
                           if int(r["mission_id"]) < 10000
                           and int(r["mission_id"])
                           not in economy.DAILY_MISSION_IDS),
                          default=None)
        s.push(P.SYNC_MISSION, {
            0: sproto.encode_object_array(blobs),
            1: str(active_main if active_main is not None else -1),
            2: sproto.encode_integer_array([]),
        })

    def _sync_backpack(self, s: Session, char_id: int) -> None:
        """Sync every bag container the client owns: equipment -> EQUIP_BACKPACK,
        badges -> BADGE_BACKPACK, fashion -> FASHION_BACKPACK, everything else
        (potions etc.) -> ITEM_BACKPACK. Items carry their stored quality /
        level / appraise / random attrs so the Bag shows real attributes."""
        attrs = self.server.db.list_item_attrs(char_id)
        equip_rows, badge_rows, fashion_rows, item_rows = [], [], [], []
        for r in self.server.db.list_items(char_id):
            if r["item_id"] not in economy.VALID_ITEM_IDS:
                # The Bag's sub-tab filters dereference the real ItemData row
                # for EVERY slot (ItemContainerTool.GetTargetTypeItem), so a
                # bag item with no synchronized ItemData row is a client
                # NullReference on tab click. Legacy fixture ids must stay
                # server-side; keep the DB counts but don't mirror them.
                log.info("hiding untabbed item %s from the backpack",
                         r["item_id"])
                continue
            idef = economy.ITEMS.get(r["item_id"], {})
            stack = attrs.get(r["item_id"], {})
            blob = P.encode_item_stack(
                r["item_id"], r["count"], r["id"],
                quality=stack.get("quality", 0),
                level=stack.get("level", 0),
                appraise=stack.get("appraise", 0),
                random_attri=stack.get("random_attri"),
                parm=stack.get("parm"))
            itype = idef.get("type")
            if itype == "equipment":
                equip_rows.append(blob)
            elif itype == "badge":
                badge_rows.append(blob)
            elif itype == "fashion":
                fashion_rows.append(blob)
            else:
                item_rows.append(blob)
        s.push(P.SYNC_BACKPACK_ITEM,
               {0: sproto.encode_object_array(equip_rows)})
        s.push(P.SYNC_BADGEPACK_ITEM,
               {0: sproto.encode_object_array(badge_rows)})
        s.push(P.SYNC_FASHION_BACKPACK_ITEM,
               {0: sproto.encode_object_array(fashion_rows)})
        s.push(P.SYNC_ITEM_PACK, {0: sproto.encode_object_array(item_rows)})

    def _check_auto_complete(self, s: Session, char_id: int,
                             mission_row) -> None:
        """Flip a mission to 'complete' when its progress target is met."""
        mdef = economy.MISSIONS.get(mission_row["mission_id"])
        if mdef is None or mission_row["state"] != 0:
            return
        target = mdef.get("count", 1)
        if mission_row["progress"] >= target:
            self.server.db.set_mission_progress(
                char_id, mission_row["mission_id"], mission_row["progress"], 1)

    def _progress_buy_missions(self, s: Session, char_id: int,
                               item_id: int, count: int) -> None:
        """Advance any active 'buy' missions matching a shop purchase."""
        for row in self.server.db.list_missions(char_id):
            if row["state"] != 0:
                continue
            mdef = economy.MISSIONS.get(row["mission_id"])
            if not mdef or mdef.get("type") != "buy" or mdef.get("item_id") != item_id:
                continue
            progress = min(row["progress"] + count, mdef.get("count", 1))
            self.server.db.set_mission_progress(
                char_id, row["mission_id"], progress,
                1 if progress >= mdef.get("count", 1) else 0)
        self._sync_missions(s, char_id)

    # ------------------------------------------------------------------
    # missions
    # ------------------------------------------------------------------
    async def h_accept_mission(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        # the client sends missionId as a STRING (SprotoType.accept_mission)
        mission_id = self._int(msg.body.get(0))
        # accept_mission.onlineId (field 1, string) marks a scuffle online
        # mission (Class-7 kill mission); route to the online-mission state.
        online_id = msg.body.get(1)
        if online_id:
            om = self._online_mission_state(s, char_id)
            if (om is not None and om["online_id"] == str(online_id)
                    and om["mission_id"] == mission_id):
                if self._accept_online_mission(s, char_id, mission_id,
                                               online_id):
                    return
            s.push(P.RET_ACCEPT_MISSION, {0: str(mission_id), 1: 0, 2: 3})
            return
        mdef = economy.mission_def(mission_id)
        if mdef is None:
            # ret_accept_mission(520) {missionId s, missionquality, ret}
            s.push(P.RET_ACCEPT_MISSION, {0: str(mission_id), 1: 0, 2: 2})
            return
        # Class-4/5 escort/robbery runs draw from the SAME day-scoped pool
        # the activity panel shows as CurNum (MaxPlayNum - used today): the
        # server rejects the accept once the pool is spent, so a player
        # cannot start more runs than the daily allowance. The token is
        # consumed only AFTER the accept lands, so a duplicate-accept (ret 3)
        # or any other rejection never drains the pool.
        if mdef.get("type") == "escort":
            escort_did = mdef.get("reward", {}).get("escort", "")
            if economy.escort_pool(self.server.db, char_id,
                                   escort_did)[1] <= 0:
                s.push(P.RET_ACCEPT_MISSION, {0: str(mission_id), 1: 0, 2: 4})
                return
        if not self.server.db.accept_mission(char_id, mission_id):
            s.push(P.RET_ACCEPT_MISSION, {0: str(mission_id), 1: 0, 2: 3})
            return
        if mdef.get("type") == "escort":
            economy.escort_pool_consume(self.server.db, char_id, escort_did)
            # Start the convoy: spawn the real EscortNPC (NpcData 99999) on the
            # EscortData.MapId line and push send_escort_info(621) so the
            # client's escort-mission params point at it and its camp flips to
            # PLAYER_FRIEND_NPC (send_escort_info_handler sets params 1-3 and
            # finds/refriends the scene obj). Harmless when the player is not
            # on that map yet — the handler only SetParams + FindObjInScene.
            import server.game_data as _GDA
            erow = _GDA.escort_by_id(
                mdef.get("reward", {}).get("escort", ""))
            e_map = str((erow or {}).get("MapId") or "109")
            try:
                economy.npc_kind_for_row("99999")
                convoy = self.server.world.spawn_npc(
                    99999, e_map, {"x": 10.0, "y": 0.0, "z": 0.0, "o": 0.0})
                self.server.world.broadcast_raw(
                    e_map, P.NPC_CREATE,
                    P.encode_npc_create(convoy.blob()))
                s.push(P.SEND_ESCORT_INFO, {
                    0: convoy.npc_id, 1: 1, 2: e_map})
            except (KeyError, ValueError):
                log.warning("escort accept: convoy spawn unavailable")
        # v235 (dataVersion >= 184) AcceptMissionSuccess(request.mission):
        # field 3 MUST carry the ownmission blob or the accept handler NREs.
        s.push(P.RET_ACCEPT_MISSION, {
            0: str(mission_id), 1: 0, 2: 0,
            3: P.encode_ownmission(str(mission_id), 1, 0, [0, 0, 0, 0])})
        self._sync_missions(s, char_id)
        log.info("char %d accepted mission %d", char_id, mission_id)

    async def h_complete_mission(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        mission_id = self._int(msg.body.get(0))
        # Daily missions (economy.DAILY_MISSION_IDS) live in the day-scoped
        # progress keys, not the per-character mission table; the client
        # auto-sends complete_mission when a Class-0 mission flips to
        # COMPLETE. Only take the daily path when the char has NOT accepted
        # this id as a regular mission (tests/other tables may reuse the id).
        if mission_id in economy.DAILY_MISSION_IDS and \
                self.server.db.get_mission(char_id, mission_id) is None:
            self._claim_daily_mission(s, char_id, mission_id)
            return
        mrow = self.server.db.get_mission(char_id, mission_id)
        # Class-7 online missions have no economy.MISSIONS entry; the client
        # auto-claims them on COMPLETE (MissionManager.SetMissionState): pay
        # the ShowRewardData items and clear the row + online state.
        om = self._online_mission_state(s, char_id)
        if (om is not None and om["state"] == 2
                and om["mission_id"] == mission_id):
            if mrow is None or mrow["progress"] < economy.online_mission_require(
                    om["online_id"]):
                s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 3})
                return
            self.server.db.finish_mission(char_id, mission_id)
            reward = self._online_mission_reward(char_id)
            if reward:
                self._grant_reward_items(char_id, reward)
                self._sync_backpack(s, char_id)
            s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 0})
            self._sync_missions(s, char_id)
            log.info("char %d claimed online mission %s (reward %r)",
                     char_id, om["online_id"], reward)
            return
        mdef = economy.mission_def(mission_id)
        if mrow is None or mdef is None:
            # ret_complete_mission(521) {missionId s, ret}
            s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 2})
            return
        # Escort/robbery (Class-4/5): the client only submits complete_mission
        # AFTER the convoy result was shown (the run is client/UIn-authoritative
        # — grant_activity_reward(620) / ret_complete_mission flip the mission
        # COMPLETE on the client). The server's mission row stays ACCEPTED, so
        # honor the completion directly and pay the EscortData ShowRewardId
        # items resolved for the player's CURRENT level.
        if mdef.get("type") == "escort":
            s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 0})
            self.server.db.finish_mission(char_id, mission_id)
            items = self._grant_escort_reward(
                s, char_id, mdef.get("reward", {}).get("escort", ""))
            # grant_activity_reward(620): the run's convoy-result push. The
            # client's grant_activity_reward_handler shows MissionPass/CopyFail
            # with these item blobs for type 1 (escort) / 2 (robbery), then
            # marks the mission COMPLETE locally.
            if items:
                import server.game_data as _GD620
                erow = _GD620.escort_by_id(
                    mdef.get("reward", {}).get("escort", ""))
                atype = 2 if int((erow or {}).get("Type") or 1) == 2 else 1
                s.push(P.GRANT_ACTIVITY_REWARD, {
                    0: atype, 1: 1, 2: True,
                    3: sproto.encode_object_array(
                        [P.encode_reward_item(i, c) for i, c in items])})
            self._sync_missions(s, char_id)
            self._sync_backpack(s, char_id)
            log.info("char %d completed escort/robbery mission %d",
                     char_id, mission_id)
            return
        target = mdef.get("count", 1)
        if mrow["progress"] < target or mrow["state"] != 1:
            s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 3})
            return
        s.push(P.RET_COMPLETE_MISSION, {0: str(mission_id), 1: 0})
        # Class-8 time-limit chain: complete_mission.parm is the earned star
        # score (GetTimeLimitMissionStar); stack the milestone bundles (R1..R3)
        # onto the base TimeLimit ShowRewardId payout before granting.
        if int(mdef.get("class") or 0) == 8:
            star = self._int(msg.body.get(1)) or 0
            star = max(0, min(3, star))
            bonus = economy.time_limit_mission_bonus(mission_id, star)
            if bonus:
                base = list(mdef.get("reward", {}).get("_items") or [])
                mdef["reward"]["_items"] = base + bonus
        # pay out and remove the mission (rewards push after the response)
        self.server.db.finish_mission(char_id, mission_id)
        self._grant_mission_rewards(s, char_id, mdef.get("reward", {}))
        self._sync_missions(s, char_id)
        self._sync_backpack(s, char_id)
        nxt = mdef.get("next")
        # chain to the next real MissionData row (curated or table-driven);
        # the client auto-accepts it locally on COMPLETE, so mirror it.
        if nxt is not None and economy.mission_def(nxt) is not None:
            self.server.db.accept_mission(char_id, nxt)
            self._sync_missions(s, char_id)
        log.info("char %d completed mission %d", char_id, mission_id)

    def _grant_escort_reward(self, s: Session, char_id: int,
                             escort_did: str) -> None:
        """Grant an EscortData run's ShowRewardId payout for the player's
        level (the '_drop_hs'-style DorpKeyDic key resolves per level through
        AdaptData to a ShowRewardData row of exp + gold-bar items)."""
        import server.game_data as _GD
        erow = _GD.escort_by_id(escort_did)
        if not erow:
            return
        crow = self.server.db.get_character(char_id)
        level = int(crow["level"]) if crow else 1
        show_id = _GD.adapt_show_id(level, erow.get("ShowRewardId") or "")
        items = _GD.show_reward_items(show_id)
        if not items:
            return items
        self._grant_reward_items(char_id, items)
        if any(iid == self._EXP_ITEM
               or _GD.currency_item_currency(iid) is not None
               for iid, _ in items):
            self._refresh_attr_push(s, char_id)
        return items

    async def h_abandon_mission(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        mission_id = self._int(msg.body.get(0))
        if self.server.db.get_mission(char_id, mission_id) is None:
            # ret_abandon_mission(522) {missionId s, ret}
            s.push(P.RET_ABANDON_MISSION, {0: str(mission_id), 1: 2})
            return
        # scuffle online missions abandon via _abandon_online_mission so the
        # copy scene's online state flips back to idle.
        if self._abandon_online_mission(s, char_id, mission_id):
            return
        self.server.db.finish_mission(char_id, mission_id)
        s.push(P.RET_ABANDON_MISSION, {0: str(mission_id), 1: 0})
        self._sync_missions(s, char_id)

    async def h_update_misison_parm(self, s: Session, msg) -> None:
        """Multi-delivery / survey step advance (tag 178, fire-and-forget).

        DialogMissionUIRoot.DialogUILogic.OnClickOkBtn (multi-delivery
        missions not on the last step) and SurveyItemManager.FinishSurveyItem
        send update_misison_parm {missionId, paramType:1, paramValue:1} to
        advance one sub-step. No response class; the server bumps the
        mission's progress up to its target and flips it to 'complete';
        the explicit update_misison_complete then pays out.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        mission_id = self._int(msg.body.get(0))
        mrow = self.server.db.get_mission(char_id, mission_id)
        mdef = economy.mission_def(mission_id)
        if mrow is None or mdef is None or mrow["state"] == 1:
            return
        value = self._int(msg.body.get(2), 1) or 1
        target = mdef.get("count", 1)
        progress = min(mrow["progress"] + value, target)
        self.server.db.set_mission_progress(
            char_id, mission_id, progress,
            1 if progress >= target else 0)
        self._sync_missions(s, char_id)
        log.info("char %d mission %s param bump -> %d/%d", char_id,
                 mission_id, progress, target)

    async def h_update_misison_complete(self, s: Session, msg) -> None:
        """Dialog / story mission completion (tag 182, fire-and-forget).

        DialogMissionUIRoot.DialogUILogic.OnClickOkBtn, OnClickCompleteBtn
        and StoryDialogRootLogic send update_misison_complete {missionId
        string} when the player finishes a mission (or the last sub-delivery
        of a multi-delivery mission). No response class; the server
        authoritatively completes it ONLY when the objectives are met
        (state 1), grants the MissionData reward and auto-accepts the next
        mission, pushing the state + reward updates.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        mission_id = self._int(msg.body.get(0))
        mrow = self.server.db.get_mission(char_id, mission_id)
        mdef = economy.mission_def(mission_id)
        if mrow is None or mdef is None:
            log.info("char %d update_misison_complete: not accepted/unknown %s",
                     char_id, msg.body.get(0))
            return
        if mrow["state"] != 1 or mrow["progress"] < mdef.get("count", 1):
            log.info("char %d update_misison_complete: %s not complete",
                     char_id, mission_id)
            return
        self.server.db.finish_mission(char_id, mission_id)
        self._grant_mission_rewards(s, char_id, mdef.get("reward", {}))
        self._sync_missions(s, char_id)
        self._sync_backpack(s, char_id)
        nxt = mdef.get("next")
        if nxt is not None and economy.mission_def(nxt) is not None:
            self.server.db.accept_mission(char_id, nxt)
            self._sync_missions(s, char_id)
        log.info("char %d completed mission %s (dialog)", char_id,
                 mission_id)

    # ------------------------------------------------------------------
    # items
    # ------------------------------------------------------------------
    async def h_use_item(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        brow = self.server.db.get_item_by_index(char_id, index_id)
        if brow is None:
            # ret_use_item(526) {success, indexId}; success==1 means used
            s.push(P.RET_USE_ITEM, {0: 0, 1: index_id})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id, {})
        if idef.get("type") in ("equipment", "badge", "fashion"):
            # never let use_item destroy gear; the client only sends it for
            # consumables/packs and sends equip via equip_item instead.
            s.push(P.RET_USE_ITEM, {0: 0, 1: index_id})
            return
        # SprotoType.use_item is {indexId(0), x(1), z(2)} — field 1/2 are the
        # DANCE_TOOL placement position (ObjMainPlayer.UseDanceItem), NOT a
        # quantity. Every other use sends only {0: indexId}; a use always
        # consumes exactly one item (the real client has no bulk-use RPC).
        count = 1
        if brow["count"] < count:
            s.push(P.RET_USE_ITEM, {0: 0, 1: index_id})
            return
        self.server.db.add_item(char_id, item_id, -count)
        s.push(P.RET_USE_ITEM, {0: 1, 1: index_id})
        left = self.server.db.get_item_count(char_id, item_id)
        if left > 0:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_ITEM_BACKPACK, index_id,
                P.encode_gameitem(index_id, item_id, stack=left)))
        else:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_ITEM_BACKPACK, index_id))
        if idef.get("item_type") == "28":
            # DANCE_TOOL: place the world sound box (Function -> CityDanceData
            # NpcID) at the reported x/z; _apply_item_use has no branch for
            # it (no server-side stat change on consumption).
            self._place_sound_box(s, row, idef,
                                  self._int(msg.body.get(1)),
                                  self._int(msg.body.get(2)))
        else:
            self._apply_item_use(s, char_id, item_id)
        self._sync_backpack(s, char_id)

    def _place_sound_box(self, s: Session, row, idef: dict, x, z) -> None:
        """Place a dance-tool sound box (ItemData 6001/6002) at x/z.

        The item's Function column is the CityDanceData id (102 个人尬舞 /
        104 公会尬舞) whose NpcID (80001/80002 = Sound1/Sound2, NpcData
        FunctionType 3) is the world object other players see. We spawn that
        NPC, broadcast npc_create to everyone on the map (including the
        placer — the client itself never creates a local box), and remove it
        after the dance's DurationTime via a scheduled local_npc_die.
        """
        wp = s.world_player
        if wp is None or x is None or z is None:
            return
        dance_id = str(idef.get("use_effect") or "")
        cd = next((r for r in GD.city_dance_rows()
                   if str(r.get("ID")) == dance_id), None)
        npcid = str((cd or {}).get("NpcID") or "")
        if not npcid:
            return
        try:
            economy.npc_kind_for_row(npcid)
        except KeyError:
            return
        pos = {"x": x / 100.0, "y": 0.0, "z": z / 100.0, "o": 0.0}
        npc = self.server.world.spawn_npc(int(npcid), wp.map_id, pos)
        self.server.world.broadcast_raw(wp.map_id, P.NPC_CREATE,
                                        P.encode_npc_create(npc.blob()))
        delay = max(30, int((cd or {}).get("DurationTime") or 1800))
        asyncio.create_task(self._despawn_sound_box(wp.map_id, npc.npc_id,
                                                    delay))
        self._record_tool_dance(s, row, dance_id, delay)
        log.info("%s placed sound box %s@(%.2f,%.2f) npc=%s (%ds)",
                 row["name"], dance_id, pos["x"], pos["z"], npcid, delay)

    def _record_tool_dance(self, s: Session, row, dance_id: str,
                           delay: int) -> None:
        """Persist the tool-dance active window for the dance-button CD.

        CityDanceData 102 (personal tool) rides the character's welfare dance
        ledger; 104 (guild tool) is guild-scoped and re-pushed to every online
        guild member so their GangToolItem CD starts together.
        """
        db = self.server.db
        end = int(time.time()) + delay
        if dance_id == "102":
            d = self._dance_ledger(row["id"])
            tool = dict(d.get("tool_end") or {})
            tool["102"] = end
            d["tool_end"] = tool
            self._save_dance_ledger(row["id"], d)
            self._push_dance_state(s, row["id"])
        elif dance_id == "104":
            g = db.get_guild_by_member(row["id"])
            if g is None:
                return
            db.set_guild_dance_tool_end(g["id"], end)
            for wp in self.server.world.players():
                if db.get_guild_member(g["id"], wp.char_id) is not None:
                    self._push_dance_state(wp.conn, wp.char_id)

    async def _despawn_sound_box(self, map_id: str, npc_id: int,
                                 delay: int = 1800) -> None:
        await asyncio.sleep(int(delay))
        npc = self.server.world.npcs.get(map_id, {}).pop(npc_id, None)
        if npc is not None:
            npcid = economy.NPC_KINDS.get(npc.kind, {}).get("npcdataid", "")
            self.server.world.broadcast(map_id, P.LOCAL_NPC_DIE,
                                        {0: npcid, 3: 0})

    def _apply_item_use(self, s: Session, char_id: int, item_id: int) -> None:
        """Apply a use_item's server-side effect from its real ItemData.

        The client only consumes the stack on ret_use_item success; the
        actual HP/currency/exp change rides an aoi_update_attribute push
        (ExpLineRootLogic.UpdateExp reads level/exp, the HUD money reads
        money1, the HP frame reads hp/max_hp). The granted amount is the
        ItemData `Function` column (stored as `use_effect`).
        """
        idef = economy.ITEMS.get(item_id)
        if not idef:
            return
        itype = idef.get("item_type", "")
        amount = int(idef.get("use_effect") or 0)
        if amount <= 0:
            return
        db = self.server.db
        if itype == "3":
            # POTION: restore ItemData Function HP flat, capped at max_hp.
            hp, max_hp = db.get_hp(char_id)
            new_hp = min(hp + amount, max_hp)
            if new_hp != hp:
                db.set_hp(char_id, new_hp)
                # heal_broadcast keeps in-world observers' HP bars and damage
                # boards in sync with the restore (aoi + 687 HP_UP popup).
                self._refresh_attr_push(s, char_id, heal_broadcast=True)
        elif itype == "27":
            # POTION_2: percent potions (9004-9006: 30%/50%/60% of total HP —
            # "能够回复HP总量的X%" from the real item Description; the Function
            # column is NOT the restored amount for these).
            pct = GD.potion_percent(item_id)
            if pct:
                hp, max_hp = db.get_hp(char_id)
                new_hp = min(hp + max_hp * pct // 100, max_hp)
                if new_hp != hp:
                    db.set_hp(char_id, new_hp)
                    self._refresh_attr_push(s, char_id, heal_broadcast=True)
            elif amount > 0:
                hp, max_hp = db.get_hp(char_id)
                new_hp = min(hp + amount, max_hp)
                if new_hp != hp:
                    db.set_hp(char_id, new_hp)
                    self._refresh_attr_push(s, char_id, heal_broadcast=True)
        elif itype == "7":        # ADD_COIN -> money1
            db.add_currency(char_id, economy.CURRENCY_CASH, amount)
            self._refresh_attr_push(s, char_id)
        elif itype == "8":        # ADD_GOLD -> gold bars
            db.add_currency(char_id, economy.CURRENCY_INGOT, amount)
            self._refresh_attr_push(s, char_id)
        elif itype == "9":        # ADD_DIAMOND
            db.add_currency(char_id, economy.CURRENCY_DIAMOND, amount)
            self._refresh_attr_push(s, char_id)
        elif itype == "12":       # DKP -> guild contribution
            db.add_currency(char_id, economy.CURRENCY_CONTRIBUTE, amount)
            self._refresh_attr_push(s, char_id)
        elif itype == "11":       # ADD_EXP
            _level, exp_left = db.add_exp(char_id, amount)
            self._refresh_attr_push(s, char_id, exp=exp_left)
        elif itype == "10":       # ADD_HONOR -> title exp
            t_level, t_exp = self._add_title_exp(char_id, amount)
            self._refresh_attr_push(s, char_id,
                                    title_level=t_level, title_exp=t_exp)
        elif itype == "19":
            # EXCHANGE (car voucher, ItemData 9301..9307): the Function
            # column is the CarData mount id; persist it as the owned mount so
            # request_mount_info still lists it after the client's local
            # GetCarUIRoot exchange (the client's SetMountState is volatile).
            if economy.mount_data(amount):
                db.buy_car(char_id, amount)
                fresh = db.get_character(char_id)
                if fresh is not None:
                    s.push(P.RET_MOUNT_INFO, {
                        0: sproto.encode_object_array(
                            self._mount_blobs(fresh))})
                self._refresh_attr_push(s, char_id)
                log.info("char %s exchanged voucher %d -> mount %d",
                         char_id, item_id, amount)

    async def h_sell_item(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        brow = self.server.db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})   # unknown item
            return
        item_id = brow["item_id"]
        count = msg.body.get(1, 1)
        if brow["count"] < count:
            s.respond(msg, {0: 2})
            return
        self.server.db.add_item(char_id, item_id, -count)
        # vendor price comes from the real ItemData table; items without a
        # table row keep the legacy flat placeholder value.
        idef = economy.ITEMS.get(item_id, {})
        unit = idef.get("sell_price") or idef.get("price")
        gold = (unit or 0) * count or 500 * count
        self.server.db.add_currency(char_id, economy.CURRENCY_GOLD, gold)
        s.respond(msg, {0: 0})
        left = self.server.db.get_item_count(char_id, item_id)
        container = self._bag_container(item_id)
        if left > 0:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                container, index_id,
                P.encode_gameitem(index_id, item_id, stack=left)))
        else:
            s.push(P.UPDATE_ITEM, P.encode_update_item(container, index_id))
        # push the new gold balance (aoi_update_attribute carries property money1)
        self._refresh_attr_push(s, char_id)
        self._sync_backpack(s, char_id)

    # ------------------------------------------------------------------
    # consign auction house
    # ------------------------------------------------------------------
    _CONSIGN_COMMISSION = (1000, 1500, 2000)  # cash per listing, client commisions[]
    _CONSIGN_PAGE = 10

    def _bag_container(self, item_id: int) -> int:
        """ITEM_CONTAINER_TYPE for a bag update_item: the four backpack
        containers (equip 0, item 2, badge 3, fashion 5) are separate in the
        client's PlayerData, and update_item looks the index up in exactly the
        container named by containertype — a badge/fashion pushed as "item
        backpack" is silently dropped."""
        itype = economy.ITEMS.get(item_id, {}).get("type")
        if itype == "equipment":
            return P.CONTAINER_EQUIP_BACKPACK
        if itype == "badge":
            return P.CONTAINER_BADGE_BACKPACK
        if itype == "fashion":
            return P.CONTAINER_FASHION_BACKPACK
        return P.CONTAINER_ITEM_BACKPACK

    def _consign_expired(self, listing: dict, now: int) -> bool:
        dur = (1 << int(listing["time_type"])) * 12 * 3600
        return now - int(listing["start_time"]) >= dur

    def _auto_cancel_consign(self, char_id: int) -> None:
        """Return expired listings of a seller to their backpack. Listings
        stay in the DB until the owner fetches them (ask_my_items)."""
        db = self.server.db
        now = int(time.time())
        for r in db.list_consign_seller(char_id):
            if self._consign_expired(r, now):
                db.delete_consign(r["id"])
                db.add_item(char_id, r["item_id"], r["item_count"])

    async def h_consign_sale_item(self, s: Session, msg) -> None:
        """consign_sale_item {indexId, itemCount, price, timeType, itemType}:
        remove the item stack from the backpack, pay the listing commission in
        CASH and open the auction-house listing. Push ret_consign_sale_item
        with the remaining bag element (or empty when fully sold)."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id, db = row["id"], self.server.db
        index_id = self._int(msg.body.get(0))
        count = self._int(msg.body.get(1, 1))
        price = self._int(msg.body.get(2))
        time_type = self._int(msg.body.get(3, 0))
        item_type = self._int(msg.body.get(4, 0))
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None or index_id >= 10000 or count <= 0 or price <= 0 \
                or brow["count"] < count:
            s.respond(msg, {})
            return
        if not (0 <= time_type <= 2):
            time_type = 0
        commission = self._CONSIGN_COMMISSION[time_type]
        if db.get_currency(char_id, economy.CURRENCY_CASH) < commission:
            # client shows "#{101243}" when success == 3
            s.respond(msg, {})
            s.push(P.RET_CONSIGN_SALE_ITEM,
                   {0: index_id, 1: 3, 3: item_type})
            return
        item_id = brow["item_id"]
        if item_id not in economy.VALID_ITEM_IDS:
            # the auction list rides the real item id to every buyer's bag;
            # a non-ItemData id would NullReference the Bag tabs.
            s.respond(msg, {})
            s.push(P.RET_CONSIGN_SALE_ITEM, {0: index_id, 1: 3, 3: item_type})
            return
        attrs = db.get_item_attr(char_id, item_id)
        quality = attrs.get("quality") or \
            (economy.ITEMS.get(item_id, {}) or {}).get("quality") or 0
        db.add_currency(char_id, economy.CURRENCY_CASH, -commission)
        db.add_item(char_id, item_id, -count)
        lid = db.create_consign(char_id, item_id, count, price, time_type,
                                item_type, quality, attrs.get("level") or 0)
        s.respond(msg, {})
        left = db.get_item_count(char_id, item_id)
        if left > 0:
            s.push(P.RET_CONSIGN_SALE_ITEM, {
                0: index_id, 1: 0, 2: P.encode_gameitem(
                    index_id, item_id, quality=quality, stack=left),
                3: item_type})
        else:
            s.push(P.RET_CONSIGN_SALE_ITEM, {0: index_id, 1: 0, 3: item_type})
        self._refresh_attr_push(s, char_id)
        self._sync_backpack(s, char_id)
        log.info("char %d listed item %s x%d @%d (listing %d, commission %d)",
                 char_id, item_id, count, price, lid, commission)

    async def h_consign_cancel_sale(self, s: Session, msg) -> None:
        """consign_cancel_sale {id}: pull the listing and return the item."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id, db = row["id"], self.server.db
        lid = self._int(msg.body.get(0))
        listing = db.get_consign(lid)
        if listing is None or listing["char_id"] != char_id:
            s.respond(msg, {})
            s.push(P.RET_CONSIGN_CANCEL_SALE, {0: lid, 1: 2})
            return
        db.delete_consign(lid)
        db.add_item(char_id, listing["item_id"], listing["item_count"])
        s.respond(msg, {})
        s.push(P.RET_CONSIGN_CANCEL_SALE, {0: lid, 1: 0})
        self._sync_backpack(s, char_id)

    async def h_consign_ask_my_items(self, s: Session, msg) -> None:
        """consign_ask_my_items {}: push all active listings of the caller.
        Expired listings are cancelled on the spot (items returned)."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id, db = row["id"], self.server.db
        self._auto_cancel_consign(char_id)
        blobs = [P.encode_consign_item(r)
                 for r in db.list_consign_seller(char_id)]
        s.respond(msg, {})
        s.push(P.RET_CONSIGN_ASK_MY_ITEMS, {
            0: sproto.encode_object_array(blobs), 1: 0,
            2: int(time.time())})

    async def h_consign_ask_items_info(self, s: Session, msg) -> None:
        """consign_ask_items_info {type, subType, quality, levelRange, use,
        curPage, profession}: browse the auction house with the client's
        tab/quality/level/profession filters, 10 per page."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        db = self.server.db
        ftype = self._int(msg.body.get(0), -1)
        quality = self._int(msg.body.get(2), -1)
        levelrange = self._int(msg.body.get(3), -1)
        profession = self._int(msg.body.get(6), -1)
        cur_page = max(1, self._int(msg.body.get(5, 1)))
        now = int(time.time())
        rows = []
        for r in db.list_consign_market():
            if self._consign_expired(r, now):
                continue
            if ftype >= 0 and r["item_type"] != ftype:
                continue
            if quality >= 0 and r["quality"] != quality:
                continue
            if levelrange >= 0 and r["level"] != levelrange:
                continue
            if profession > 0:
                idef = economy.ITEMS.get(r["item_id"], {}) or {}
                if idef.get("profession") not in (None, profession):
                    continue
            rows.append(r)
        max_page = max(1, (len(rows) + self._CONSIGN_PAGE - 1)
                       // self._CONSIGN_PAGE)
        page = rows[(cur_page - 1) * self._CONSIGN_PAGE:
                    cur_page * self._CONSIGN_PAGE]
        s.respond(msg, {})
        s.push(P.RET_CONSIGN_ASK_ITEMS_INFO, {
            0: sproto.encode_object_array(
                [P.encode_consign_item(r) for r in page]),
            1: cur_page, 2: max_page, 3: 0, 4: now})

    async def h_consign_buy_item(self, s: Session, msg) -> None:
        """consign_buy_item {id, itemId}: pay DIAMOND * count and move the
        stack to the buyer; the seller is credited the diamond proceeds."""
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id, db = row["id"], self.server.db
        lid = self._int(msg.body.get(0))
        item_id = str(msg.body.get(1, ""))
        listing = db.get_consign(lid)
        now = int(time.time())
        if listing is None:
            s.push(P.RET_CONSIGN_BUY_ITEM, {0: lid, 1: 2, 2: item_id})
            s.respond(msg, {})
            return
        if self._consign_expired(listing, now):
            db.delete_consign(lid)
            db.add_item(listing["char_id"], listing["item_id"],
                        listing["item_count"])
            s.push(P.RET_CONSIGN_BUY_ITEM, {0: lid, 1: 2, 2: item_id})
            s.respond(msg, {})
            return
        total = int(listing["price"]) * int(listing["item_count"])
        if db.get_currency(char_id, economy.CURRENCY_DIAMOND) < total:
            s.push(P.RET_CONSIGN_BUY_ITEM, {0: lid, 1: 1, 2: item_id})
            s.respond(msg, {})
            return
        db.add_currency(char_id, economy.CURRENCY_DIAMOND, -total)
        buy_id = int(listing["item_id"])
        db.add_item(char_id, buy_id, int(listing["item_count"]))
        db.copy_item_attrs(listing["char_id"], char_id, buy_id)
        db.delete_consign(lid)
        db.add_currency(listing["char_id"], economy.CURRENCY_DIAMOND, total)
        s.respond(msg, {})
        s.push(P.RET_CONSIGN_BUY_ITEM, {0: lid, 1: 0, 2: str(buy_id)})
        self._refresh_attr_push(s, char_id)
        self._sync_backpack(s, char_id)
        seller = self.server.world.get_player_anywhere(listing["char_id"])
        if seller is not None:
            self._refresh_attr_push(seller.conn, listing["char_id"])
        log.info("char %d bought listing %d (item %s x%d for %d diamond)",
                 char_id, lid, buy_id, listing["item_count"], total)

    # ------------------------------------------------------------------
    # shop
    # ------------------------------------------------------------------

    @staticmethod
    def _sell_to_profession(item_id) -> int | None:
        """Profession an equip row is locked to (EquipData.job 0/1/2), or None
        for class-free goods (starter crates, badges, weapons via class? no —
        weapons are class-locked too but never appear in the equip shop).
        h_ask_shop_list uses this to serve only the buyer's own armor set."""
        idef = economy.ITEMS.get(int(item_id), {})
        if idef.get("type") == "equipment":
            job = idef.get("job")
            if job is not None and int(job) >= 0:
                return int(job)
            row = GD.equip_row(int(item_id))
            if row is not None and row.get("job") is not None:
                job = int(row["job"])
                if job >= 0:
                    return job
        return None

    def _encode_shop_item(self, good: dict, cur_num: int = 0) -> bytes:
        """One shop_item blob (client shop_item.cs): tags 0=ID, 1=ItemID,
        2=Quality, 3=PriceType, 4=Price, 5=Limit, 7=curNum, 8=Discount,
        9=Class (wire tag 6 is unused). Quality is ShopData.Quality (the
        EQUIP_QUALITY tier the ShopItemBtnLogic sprite casts for equip goods)
        falling back to the ItemData quality; Discount is sent only for real
        sale rows."""
        return P.encode_shop_item(
            good["goods_id"], good["item_id"],
            economy.PRICE_TYPE_BY_CURRENCY.get(good["currency"], 0),
            good["price"],
            limit=good.get("limit", 0),
            cur_num=cur_num,
            discount=good.get("discount", 0),
            quality=good.get("quality")
            or economy.ITEMS.get(good["item_id"], {}).get("quality", 0))

    async def h_ask_shop_list(self, s: Session, msg) -> None:
            shop_type = msg.body.get(0, 0)
            cur_page = max(1, int(msg.body.get(1, 1)))
            if shop_type == 3:
                goods = economy.GUILD_SHOP
            else:
                shop = economy.SHOPS.get(shop_type)
                goods = shop["goods"] if shop else None
            if goods is None:
                # type 4 = "Buy Diamond" recharge tab
                # (ShopUIRootLogic.OnClickBuyDiamondBtn -> ask_shop_list{type=4}
                # -> ret_ask_shop_list_handler.Reset on BuyDiamond/PopDiamondBuy):
                # each shop_item.ID maps to a client-side PurchaseData via
                # DataManager.GetPurchaseDataBuyId, and BuyDiamondItem.Reset
                # dereferences it unguarded. The stripped APK ships NO
                # PurchaseData table, so ANY non-empty shop list would hand the
                # client a null row and crash the panel. Empty (no shop_list,
                # HasShop_list=false) is the correct, safe shape here: the
                # wait box closes and the panel renders with no products.
                # ret_ask_shop_list(554) {type, curPage, maxPage, shop_list, subType}
                # The shop_list field (3) is OMITTED, not None: encode_object
                # raises on None and the client reads an absent field as
                # HasShop_list=false (see the type-4 note above).
                s.push(P.RET_ASK_SHOP_LIST, {0: shop_type, 1: 1, 2: 1, 4: 0})
                return
            if shop_type == 1:
                # EQUIP_SHOP has no client-side class filter (ShopTabRootLogic
                # renders whatever ask_shop_list returns): serve only the
                # buyer's own profession armor plus class-free rows.
                row = self._require_char(s)
                prof = int(row["profession"]) if row is not None else 0
                goods = [g for g in goods
                         if self._sell_to_profession(g["item_id"])
                         in (None, prof)]
            page_size = 20
            start = (cur_page - 1) * page_size
            page = goods[start:start + page_size]
            row = self._require_char(s)
            db = self.server.db if row is not None else None
            blobs = [self._encode_shop_item(
                        g, db.get_progress(row["id"],
                                           economy.shop_purchase_key(g["goods_id"]))
                        if db is not None else 0)
                     for g in page]
            max_page = max(1, -(-len(goods) // page_size))
            s.push(P.RET_ASK_SHOP_LIST, {
                0: shop_type, 1: cur_page, 2: max_page,
                3: sproto.encode_object_array(blobs), 4: 0,
            })

    async def h_buy_shop_item(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {})
            return
        char_id = row["id"]
        db = self.server.db
        # client sends goods "ID" as a STRING (SprotoType.buy_shop_item)
        goods_id = self._int(msg.body.get(0))
        count = max(1, msg.body.get(1, 1))
        shop_type = msg.body.get(2, 0)
        if shop_type == 3:
            goods = economy.GUILD_SHOP
        else:
            shop = economy.SHOPS.get(shop_type)
            goods = shop["goods"] if shop else []
        good = next((g for g in goods if g["goods_id"] == goods_id), None)
        if good is None:
            # fall back to a global search (buy_shop_item may omit field 2,
            # and the legacy test goods live on the BIGSALE tab)
            good = economy.goods_by_id(goods_id)
        if good is None or "item_id" not in good:
            s.respond(msg, {})
            # Every ret_buy_shop_item(652) reply MUST carry a shop_item blob:
            # ret_buy_shop_item_handler dereferences `shop_item.ItemID` through
            # DataManager.GetItemDataByID UNGUARDED, so an absent/null field
            # null-refs the client on ANY plain error. The attempted goods id
            # isn't a real row here; fall back to a real, non-BOX ItemData id
            # (1001 cash) purely so the dereference succeeds and the wait box
            # closes.
            s.push(P.RET_BUY_SHOP_ITEM, {
                0: 2, 2: shop_type, 3: count,
                1: P.encode_shop_item(goods_id, economy.SHOP_ERROR_FALLBACK_ITEM,
                                      0, 0, count=count, limit=0, cur_num=0),
            })
            return
        # Purchase cap (ShopData.Limit / client remainCount = Limit - curNum):
        # the count is clamped to the remaining allowance so the displayed
        # limit is authoritative, and today's tally is recorded per goods.
        limit = good.get("limit", 0)
        bought = 0
        if limit:
            bought = db.get_progress(
                char_id, economy.shop_purchase_key(goods_id))
        if row["level"] < good.get("min_level", 0) or \
                (good.get("max_level", 0) and row["level"] > good["max_level"]):
            s.respond(msg, {})
            s.push(P.RET_BUY_SHOP_ITEM, {
                0: 6, 2: shop_type, 3: count,
                1: self._encode_shop_item(good, bought)})
            return
        if limit:
            before = count
            count = min(count, max(0, limit - bought))
            if count < before:
                log.info("char %d goods %d capped %d->%d (limit %d, bought %d)",
                         char_id, goods_id, before, count, limit, bought)
            if count < 1:
                s.respond(msg, {})
                s.push(P.RET_BUY_SHOP_ITEM, {
                    0: 4, 2: shop_type, 3: 0,
                    1: self._encode_shop_item(good, bought)})
                return
        total = good["price"] * count
        if db.get_currency(char_id, good["currency"]) < total:
            s.respond(msg, {})
            s.push(P.RET_BUY_SHOP_ITEM, {
                0: 3, 2: shop_type, 3: count,
                1: self._encode_shop_item(good, bought)})
            return
        db.add_currency(char_id, good["currency"], -total)
        if good["currency"] == economy.CURRENCY_CONTRIBUTE:
            # guild-shop buys spend the member's contribution balance too
            g = db.get_guild_by_member(char_id)
            if g is not None:
                db.add_guild_member_contribute(g["id"], char_id, -total)
        new_count = db.add_item(char_id, good["item_id"], good["count"] * count)
        idx = db.get_item_index(char_id, good["item_id"])
        container = self._bag_container(good["item_id"])
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            container, idx,
            P.encode_gameitem(idx, good["item_id"], stack=new_count)))
        self._sync_backpack(s, char_id)
        self._progress_buy_missions(s, char_id, good["item_id"],
                                    good["count"] * count)
        # record today's tally so the shop's curNum (Limit - remain) reflects
        # it across reconnects; reset naturally via the day-scoped key.
        if limit:
            db.set_progress(char_id, economy.shop_purchase_key(goods_id),
                            bought + count)
        # the client consumes ret_buy_shop_item(652): state + updated item
        s.respond(msg, {})
        s.push(P.RET_BUY_SHOP_ITEM, {
            0: 0,
            1: self._encode_shop_item(good, bought + count if limit else 0),
            2: shop_type,
            3: count,
        })
        log.info("char %d bought goods %d x%d for %d", char_id, goods_id,
                 count, total)

    # ------------------------------------------------------------------
    # inventory / equipment
    # ------------------------------------------------------------------
    def _sync_badges(self, s: Session, char_id: int) -> None:
        badges = [item for item in self.server.db.list_items(char_id)
                  if economy.ITEMS.get(item["item_id"], {}).get("type") == "badge"]
        blobs = [P.encode_item_stack(r["item_id"], r["count"], r["id"])
                 for r in badges]
        s.push(P.SYNC_BADGEPACK_ITEM, {0: sproto.encode_object_array(blobs)})

    def _sync_fashion(self, s: Session, char_id: int) -> None:
        fashion = [item for item in self.server.db.list_items(char_id)
                   if economy.ITEMS.get(item["item_id"], {}).get("type") == "fashion"]
        blobs = [P.encode_item_stack(r["item_id"], r["count"]) for r in fashion]
        s.push(P.SYNC_FASHION_BACKPACK_ITEM,
               {0: sproto.encode_object_array(blobs)})

    def _mounted_state(self, char_id: int) -> tuple:
        """(mount_id, mount_color) the char is riding: characters.using_car
        + that mount's selected color. Empty string when on foot."""
        row = self.server.db.get_character(char_id)
        if row is None:
            return "", ""
        mid = row["using_car"]
        if not mid:
            return "", ""
        colors = (self.server.db.get_car_colors(char_id)
                  or {}).get(str(mid)) or {}
        select = str(colors.get("select") or "")
        if not select:
            # a never-visited car rides its MountData default color (the car
            # UI selects it for free at purchase)
            select = str((economy.mount_data(int(mid)) or {})
                         .get("DefaultColorId") or "")
        return str(mid), select

    def _refresh_attr_push(self, s: Session, char_id: int,
                           notify_comb: bool = False,
                           exp: int = None,
                           title_level: int = None,
                           title_exp: int = None,
                           heal_broadcast: bool = False,
                           broadcast: bool = False,
                           mount_id: str = None,
                           mount_color: str = None) -> tuple:
        """Recompute the equipped-set combat value, persist it and push an
        aoi_update_attribute so the character panel's combValue and the
        in-world weapon model refresh after equipping/unequipping/appraising.
        `exp` / `title_level` / `title_exp` override the pushed values when
        the caller granted experience/honor (use_item packs, mission rewards).
        `mount_id`/`mount_color` paint the ridden car onto the visual (auto-
        read from the DB when left None); `broadcast` relays the same frame to
        every map observer so they see mount/gear changes live."""
        db = self.server.db
        row = db.get_character(char_id)
        equip = db.list_equipped_quality(char_id)
        attr_map = db.list_item_attrs(char_id)
        power, hp = W.compute_power(row["level"], equip,
                                    profession=row["profession"],
                                    attrs=attr_map,
                                    refine=db.get_refine_levels(char_id))
        data = db.get_char_data(char_id)
        old_power = int(data.get("power", 0) or 0)
        data["power"] = power
        db.set_char_data(char_id, data)
        db.set_max_hp(char_id, hp)
        cur_hp = db.get_hp(char_id)[0]
        if cur_hp > hp:
            cur_hp = hp
            db.set_hp(char_id, cur_hp)
        gold = db.get_currency(char_id, economy.CURRENCY_GOLD)
        diamond = db.get_currency(char_id, economy.CURRENCY_DIAMOND)
        ingot = db.get_currency(char_id, economy.CURRENCY_INGOT)
        weapon_id = next((iid for sl, iid, _q in equip if sl == 0), None)
        wp = getattr(s, "world_player", None)
        if wp is not None:
            wp.weapon_item_id = weapon_id
            wp.equip = equip
        if mount_id is None:
            mount_id, mount_color = self._mounted_state(char_id)
        if wp is not None:
            wp.mount_id = mount_id
            wp.mount_color = mount_color
        if exp is None:
            exp = row["exp"]
        if title_level is None or title_exp is None:
            _t = db.get_title(char_id)
            title_level = _t["level"]
            title_exp = _t["exp"]
        blob = P.encode_aoi_update_attribute(
            char_id, cur_hp, exp, row["level"], hp, gold, diamond, power,
            weapon_id, W._equip_visual_parts(equip, row["profession"]),
            ingot=ingot, title_level=title_level, title_exp=title_exp,
            mount_id=mount_id, mount_color=mount_color)
        s.push_raw(P.AOI_UPDATE_ATTRIBUTE, blob)
        if broadcast:
            frame = P.encode_frame_raw(P.AOI_UPDATE_ATTRIBUTE, blob)
            for other in self.server.world.others(wp.map_id, char_id) \
                    if wp is not None else ():
                other.conn.send_raw(frame)
        if heal_broadcast:
            # the healing char's own session got the aoi above; keep every
            # map observer's HP bar authoritative and play the HEALTH_UP
            # popup (show_player_damage_board 687, DAMAGEBOARD_TYPE.PLAYER_HP_UP).
            wp = getattr(s, "world_player", None)
            if wp is not None:
                self.server.world.broadcast_raw(
                    wp.map_id, P.AOI_UPDATE_ATTRIBUTE, blob,
                    exclude=char_id)
                self.server.world.broadcast(
                    wp.map_id, P.SHOW_PLAYER_DAMAGE_BOARD,
                    {0: char_id, 1: cur_hp})
        if notify_comb and power > old_power:
            # comb_value_up_tip reuses the level-up overlay for gear gains:
            # it counts up from the previous combat value to the new one.
            s.push(P.COMB_VALUE_UP_TIP, {0: old_power, 1: power})
        return power, hp

    async def h_request_change_pk_mode(self, s: Session, msg) -> None:
        """request_change_pk_mode(226): the player switched PK mode (0 peace,
        1 all, 2 guild, 3 team). Persist it and repaint the flag for every
        nearby client via aoi_update_attribute (attribute_other.pkMode 16).
        The requesting client already applied the mode locally
        (PlayerData.SetPKModeState).
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        pk = self._int(msg.body.get(0), 0)
        pk = db.set_pk_mode(row["id"], pk)
        wp = getattr(s, "world_player", None)
        if wp is not None:
            wp.pk_mode = pk
            map_id = wp.map_id
        else:
            map_id = str(row["map_id"] or economy.MAIN_CITY_MAP)
        hp, max_hp = db.get_hp(row["id"])
        data = db.get_char_data(row["id"]) or {}
        power = int(data.get("power", 0) or 0)
        gold = db.get_currency(row["id"], economy.CURRENCY_GOLD)
        diamond = db.get_currency(row["id"], economy.CURRENCY_DIAMOND)
        ingot = db.get_currency(row["id"], economy.CURRENCY_INGOT)
        weapon_id = db.get_equipped(row["id"], 0)
        blob = P.encode_aoi_update_attribute(
            row["id"], hp, 0, row["level"], max_hp, gold, diamond, power,
            weapon_id, None, ingot=ingot, pk_mode=pk)
        frame = P.encode_frame_raw(P.AOI_UPDATE_ATTRIBUTE, blob)
        seen = 0
        for p in self.server.world.others(map_id, row["id"]):
            p.conn.send_raw(frame)
            seen += 1
        if wp is not None:
            s.send_raw(frame)
        log.info("pk_mode char %s -> %s (broadcast %d nearby)",
                 row["id"], pk, seen)

    async def h_change_potion(self, s: Session, msg) -> None:
        """change_potion(185): PotionLogic sends the IndexId of the potion the
        player just selected. Persist it so the quick-use slot survives
        reconnects; the potionIndex rides the spawn blob (character tag 12).
        Fire-and-forget — change_potion has no response class in the client.
        """
        row = self._require_char(s)
        if row is None:
            return
        idx = max(0, self._int(msg.body.get(0), 0))
        self.server.db.set_potion_index(row["id"], idx)
        wp = s.world_player
        if wp is not None:
            wp.potion_index = idx
        log.info("potion char %s -> %d", row["id"], idx)

    async def h_request_top_rank_list(self, s: Session, msg) -> None:
        """request_top_rank_list(191): the leaderboard screen
        (PlayerRankInfoRootLogic.OnClickRankType). Responds with
        ret_top_rank_list(598) {sort_items(0) obj[], sortType(1) int}.
        Rank boards the server tracks data for are served from real state:
        FIGHT = combat value, LEVEL = character level, GUILD = members;
        boards with no server-side metric (ladder/car/sex/cash/tower
        without progress) come back empty and the client just shows no rows.
        """
        sort_type = self._int(msg.body.get(0), 0)
        # ret_top_rank_list(598) {sort_items(0) obj[], sortType(1) int}
        s.push(P.RET_TOP_RANK_LIST,
               {0: P.encode_sort_item_list(self._rank_items(sort_type)),
                1: sort_type})

    def _rank_items(self, sort_type: int) -> list:
        """Top-50 sort_item tuples (id, score, name, profession, sortType)."""
        db = self.server.db
        if sort_type == 1:            # RANK_TYPE.FIGHT — combat value
            rows = []
            for c in db.list_all_characters():
                data = db.get_char_data(c["id"]) or {}
                power = int(data.get("power", 0) or 0)
                if not power:
                    equip = db.list_equipped_quality(c["id"])
                    attrs = db.list_item_attrs(c["id"])
                    refine = db.get_refine_levels(c["id"])
                    power, _ = W.compute_power(c["level"], equip,
                                               profession=c["profession"],
                                               attrs=attrs, refine=refine)
                rows.append((c["id"], power, c["name"], c["profession"], ""))
            rows.sort(key=lambda r: (r[1], r[0]), reverse=True)
            return rows[:50]
        if sort_type == 2:            # RANK_TYPE.LEVEL
            rows = [(c["id"], c["level"], c["name"], c["profession"], "")
                    for c in db.list_all_characters()]
            rows.sort(key=lambda r: (r[1], r[0]), reverse=True)
            return rows[:50]
        if sort_type == 6:            # RANK_TYPE.GUILD
            out = []
            for g in db.list_guilds():
                members = db.guild_member_count(g["id"])
                out.append((g["id"], members, g["name"], 0, ""))
            out.sort(key=lambda r: (r[1], r[0]), reverse=True)
            return out[:50]
        if sort_type == 8:            # RANK_TYPE.SEX — sexy mini-game score
            rows = []
            for char_id, score in db.list_top_sex_mini():
                c = db.get_character(char_id)
                if c:
                    rows.append((char_id, score, c["name"],
                                 c["profession"], ""))
            return rows[:50]
        if sort_type == 3:            # RANK_TYPE.LADDER — rank-pvp score
            return [(r["char_id"], r["score"], r["name"], r["profession"], "")
                    for r in db.top_pvp_scores(50)]
        if sort_type == 5:            # RANK_TYPE.TOWER — cleared tower floors
            rows = []
            for c in db.list_all_characters():
                floor = int(db.get_progress(c["id"], "tower_floor") or 0)
                if floor:
                    rows.append((c["id"], floor, c["name"],
                                 c["profession"], ""))
            rows.sort(key=lambda r: (r[1], r[0]), reverse=True)
            return rows[:50]
        if sort_type == 7:            # RANK_TYPE.CAR — best chase time (asc)
            rows = []
            for c in db.list_all_characters():
                best = int(db.get_progress(c["id"], "car_chase_best") or 0)
                if best:
                    rows.append((c["id"], best, c["name"],
                                 c["profession"], ""))
            rows.sort(key=lambda r: (r[1], r[0]))   # lower time ranks first
            return rows[:50]
        return []

    async def h_equip_item(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})   # unknown bag item
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "equipment":
            s.respond(msg, {0: 2})
            return
        slot = idef["slot"]
        # real EquipData Job rule: the piece is locked to the character's class
        if not (idef.get("slot") in (0,) and idef.get("job") == -1) \
                and "job" in idef and idef["job"] in (0, 1, 2):
            prof = db.get_character(char_id)["profession"]
            if idef["job"] != prof:
                s.respond(msg, {0: 4})   # wrong profession
                return
        # move the bag item to the worn EQUIPPACK slot; the previously worn
        # item (if any) returns to the bag
        old = db.get_equipped(char_id, slot)
        db.add_item(char_id, item_id, -brow["count"])
        db.set_equipped(char_id, slot, item_id)
        attr = db.get_item_attr(char_id, item_id)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIP_BACKPACK, index_id))
        if old is not None and old != item_id:
            db.add_item(char_id, old, 1)
            old_attr = db.get_item_attr(char_id, old)
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_EQUIP_BACKPACK, db.get_item_index(char_id, old),
                P.encode_gameitem(db.get_item_index(char_id, old), old,
                                  quality=old_attr.get("quality", 0),
                                  level=old_attr.get("level", 0),
                                  appraise=old_attr.get("appraise", 0),
                                  random_attri=old_attr.get("random_attri"),
                                  parm=old_attr.get("parm"))))
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIPPACK, 10000 + slot,
            P.encode_gameitem(10000 + slot, item_id,
                              quality=attr.get("quality", 0),
                              level=attr.get("level", 0),
                              appraise=1,
                              random_attri=attr.get("random_attri"))))
        self._refresh_attr_push(s, char_id, notify_comb=True)
        self._sync_backpack(s, char_id)
        log.info("char %d equipped %s on slot %d", char_id, item_id, slot)

    async def h_unequip_item(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)         # worn EQUIPPACK indexId = 10000+slot
        if index_id is None:
            s.respond(msg, {0: 2})
            return
        slot = int(index_id) - 10000
        if slot not in (0, 1, 2, 3, 4, 5):
            s.respond(msg, {0: 2})
            return
        item_id = db.get_equipped(char_id, slot)
        if item_id is None:
            s.respond(msg, {0: 2})
            return
        db.set_equipped(char_id, slot, None)
        db.add_item(char_id, item_id, 1)
        attr = db.get_item_attr(char_id, item_id)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIPPACK, int(index_id)))
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIP_BACKPACK, db.get_item_index(char_id, item_id),
            P.encode_gameitem(db.get_item_index(char_id, item_id), item_id,
                              quality=attr.get("quality", 0),
                              level=attr.get("level", 0),
                              appraise=attr.get("appraise", 0),
                              random_attri=attr.get("random_attri"),
                              parm=attr.get("parm"))))
        self._refresh_attr_push(s, char_id)
        self._sync_backpack(s, char_id)
        log.info("char %d unequipped slot %d (%s)", char_id, slot, item_id)

    async def h_equip_appraise(self, s: Session, msg) -> None:
        """equip_appraise (303): reveal the random attributes of an
        equipment item in the bag (charging a level-based gold fee). The item
        keeps its revealed random attributes (and may gain a higher quality
        tier from their accumulated score) exactly like the client's
        GetQualityByScore flow."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        if index_id is None or int(index_id) >= 10000:
            # appraise applies only to NEW backpack items, never worn gear
            s.respond(msg, {0: 2})
            return
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "equipment":
            s.respond(msg, {0: 2})
            return
        attr = db.get_item_attr(char_id, item_id)
        if attr.get("appraise") != 1:
            cost = 20 * row["level"] + 100 * idef.get("tier", 1)
            if db.get_currency(char_id, economy.CURRENCY_GOLD) < cost:
                s.respond(msg, {0: 3})   # not enough gold
                return
            db.add_currency(char_id, economy.CURRENCY_GOLD, -cost)
        ra = attr.get("random_attri")
        if not ra:
            ra = self._roll_random_attrs(row["level"],
                                         item_class=idef.get("tier", 1))
        ra = self._ensure_weapon_skill(item_id, ra)
        quality = GD._appraised_quality(item_id, ra)
        attr["quality"] = quality
        attr["appraise"] = 1
        db.set_item_attr(char_id, item_id, quality=quality, appraise=1,
                         random_attri=ra)
        s.respond(msg, {0: 0})
        container = (P.CONTAINER_EQUIPPACK if index_id >= 10000
                     else P.CONTAINER_EQUIP_BACKPACK)
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            container, index_id,
            P.encode_gameitem(index_id, item_id, quality=quality,
                              appraise=1, random_attri=ra)))
        # push the new gold balance (appraise fee); refresh power if the piece
        # is worn so its improved quality is reflected live
        self._refresh_attr_push(s, char_id, notify_comb=True)
        self._sync_backpack(s, char_id)
        log.info("char %d appraised %s", char_id, item_id)

    async def h_equip_refine(self, s: Session, msg) -> None:
        """equip_refine (183): refine (equip-strengthen) one accessory part.

        Evidence: analysis/RefineUIRootLogic.cs OnClickRefineUpgradeBtn sends
        {Id(0)=target RefineData ID string, preId(1)=current-1 row ID,
        curId(2)=current row ID, partId(3), level(4)=target Lv, safe(5)}
        after checking cash + materials. RefineData rows carry MoneyType/
        MoneyCost/CostId1/Cost1/CostId2/Cost2 and the safety variant
        SaftyId/SaftyCost + a Chance % success rate; safe mode always
        succeeds using the Safty materials. Response fields (SprotoType
        equip_refine.response): {state(0) 0 success / 2 fail, partId(1),
        level(2), allstar(3)=sum of all part levels}. The client applies
        response.level to the part, so failure keeps the current level.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        part = self._int(msg.body.get(3))
        level = self._int(msg.body.get(4))          # target level (cur+1)
        safe = bool(msg.body.get(5, False))
        profession = row["profession"]
        if part not in db.REFINE_PARTS or level is None or level < 1:
            s.respond(msg, {0: 2, 1: part or 0, 2: level or 0})
            return
        current = db.get_refine_levels(char_id).get(str(part), 0)
        cur_row = GD.refine_data(part, level - 1, profession)
        if cur_row is None:
            # nothing to upgrade from (part already maxed or bad profession)
            s.respond(msg, {0: 2, 1: part, 2: level})
            return
        # materials: normal attempt uses CostId1/Cost2; safe uses SaftyId.
        cost_items = {}      # item_id -> count
        money_type = self._int(cur_row.get("MoneyType"), 0)
        money_cost = self._int(cur_row.get("MoneyCost"), 0)
        if safe:
            if cur_row.get("SaftyId"):
                cost_items[int(cur_row["SaftyId"])] = \
                    self._int(cur_row.get("SaftyCost"), 0)
        else:
            if cur_row.get("CostId1"):
                cost_items[int(cur_row["CostId1"])] = \
                    max(1, self._int(cur_row.get("Cost1"), 1))
            if cur_row.get("CostId2"):
                cost_items[int(cur_row["CostId2"])] = \
                    self._int(cur_row.get("Cost2"), 0)
        currency = (economy.CURRENCY_GOLD if money_type == 0
                    else economy.CURRENCY_DIAMOND)
        if db.get_currency(char_id, currency) < money_cost:
            log.info("refine fail: %s lacks money (need %d)",
                     row["name"], money_cost)
            s.respond(msg, {0: 2, 1: part, 2: current})
            return
        for iid, cnt in cost_items.items():
            if db.get_item_count(char_id, iid) < cnt:
                log.info("refine fail: %s lacks item %d (need %d)",
                         row["name"], iid, cnt)
                s.respond(msg, {0: 2, 1: part, 2: current})
                return
        # consume the attempt (money always; materials as above)
        if money_cost:
            db.add_currency(char_id, currency, -money_cost)
        for iid, cnt in cost_items.items():
            db.add_item(char_id, iid, -cnt)
        chance = self._int(cur_row.get("Chance"), 0)
        success = safe or (chance >= 100) \
            or random.randint(1, 100) <= chance
        if not success:
            self._refresh_attr_push(s, char_id)
            self._sync_backpack(s, char_id)
            log.info("char %s refine part %d failed at lvl %d",
                     row["name"], part, level)
            s.respond(msg, {0: 2, 1: part, 2: current})
            return
        db.set_refine_level(char_id, part, level)
        refine = db.get_refine_levels(char_id)
        allstar = sum(int(v) for v in refine.values())
        # refine bonuses feed the displayed attributes, not the combat value,
        # so no comb_value_up_tip here
        self._refresh_attr_push(s, char_id)
        self._sync_backpack(s, char_id)
        s.respond(msg, {0: 0, 1: part, 2: level, 3: allstar})
        self._bump_daily_active(char_id, 9)      # DAILY_ACTIVE_TYPE.REFINE_UPGRADE
        log.info("char %s refine part %d -> lvl %d (allstar %d)",
                 row["name"], part, level, allstar)

    async def h_equip_badge(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "badge":
            s.respond(msg, {0: 2})
            return
        db.add_item(char_id, item_id, -brow["count"])
        data = db.get_char_data(char_id)
        data["worn_badge"] = item_id
        db.set_char_data(char_id, data)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_BADGE_BACKPACK, index_id))
        self._sync_badges(s, char_id)

    async def h_unequip_badge(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        data = db.get_char_data(char_id)
        old = data.pop("worn_badge", None)
        if old is None:
            s.respond(msg, {0: 2})
            return
        db.set_char_data(char_id, data)
        db.add_item(char_id, old, 1)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_BADGE_BACKPACK, db.get_item_index(char_id, old),
            P.encode_gameitem(db.get_item_index(char_id, old), old)))
        self._sync_badges(s, char_id)

    async def h_badge_merge(self, s: Session, msg) -> None:
        """badge_merge (199): merge `UpgradeCount` copies of badge N + cash
        into one badge N+1 (the BadgeMergeRootLogic flow).

        Evidence: BadgeMergeRootLogic.ClickMergeOne/All sends {indexId(0),
        nextItemId(1)=source id+1 as STRING, count(2)} and considers
        state==0 a success. Costs come from the source row's BadgeData
        UpgradeCost (cash) and UpgradeCount (copies consumed per merge).
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        index_id = msg.body.get(0)
        next_id = sproto.as_str(msg.body.get(1))
        count = self._int(msg.body.get(2), 0)
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None or count < 1:
            s.respond(msg, {0: 2})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "badge":
            s.respond(msg, {0: 2})
            return
        try:
            next_int = int(next_id)
        except (TypeError, ValueError):
            next_int = 0
        if next_int != item_id + 1:
            # merges only advance to the immediately higher badge id
            s.respond(msg, {0: 2})
            return
        src = GD.badge_rows().get(str(item_id))
        if src is None:
            s.respond(msg, {0: 2})
            return
        per = self._int(src.get("UpgradeCount"), 0)
        cost = self._int(src.get("UpgradeCost"), 0)
        need_src = per * count
        need_cash = cost * count
        if brow["count"] < need_src:
            s.respond(msg, {0: 2})
            return
        if db.get_currency(char_id, economy.CURRENCY_GOLD) < need_cash:
            s.respond(msg, {0: 3})  # not enough cash
            return
        db.add_item(char_id, item_id, -need_src)
        db.add_item(char_id, next_int, count)
        db.add_currency(char_id, economy.CURRENCY_GOLD, -need_cash)
        s.respond(msg, {0: 0})
        left = db.get_item_count(char_id, item_id)
        if left > 0:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_BADGE_BACKPACK, index_id,
                P.encode_gameitem(index_id, item_id, stack=left)))
        else:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_BADGE_BACKPACK, index_id))
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_BADGE_BACKPACK, db.get_item_index(char_id, next_int),
            P.encode_gameitem(db.get_item_index(char_id, next_int), next_int,
                              stack=db.get_item_count(char_id, next_int))))
        self._sync_badges(s, char_id)
        log.info("%s merged %d badges into %s",
                 row["name"], count, next_id)

    async def h_equip_inhert(self, s: Session, msg) -> None:
        """equip_inhert (184): transfer an equipment item's upgrade EXP onto
        another item of the same slot. Both items survive.

        Evidence: analysis/InhertUIRootLogic.cs ClickInhertBtn sends
        {containertype1, indexId1, containertype2, indexId2} after picking a
        level-DOWN (source) piece and a level-UP (target) piece; the response
        {state(0), containertype1(1), containertype2(2), item1(3), item2(4)}
        updates BOTH GameItems in place (response.state != 0 shows "#{100922}");
        a consumed source would leave item1 a stale container ref.

        The client previews the target's new level with
        EquipData.GetUpgradeLevelByExp(levelUpItem.ItemLevel,
        levelDownItem.Parm[0]) and prices the transfer at costCoinsN(==1)
        gold per EXP point actually consumed. The server mirrors that:
        the source's stored upgrade EXP (gameitem.parm[0]) is fed through
        GD.upgrade_levels_from_exp on the target, the charged gold equals the
        EXP consumed, and both items keep their post-transfer EXP/level.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        c1 = self._int(msg.body.get(1))
        index1 = self._int(msg.body.get(0))
        c2 = self._int(msg.body.get(3))
        index2 = self._int(msg.body.get(2))

        def _locate(container, index):
            """(item_id, bag_index_or_None) for a (containerType, indexId)."""
            if index is None:
                return None, None
            if container == 1:                     # EQUIPPACK: 10000+slot
                item_id = db.get_equipped(char_id, index - 10000)
                return item_id, None
            if container == 0:                     # EQUIP_BACKPACK (bag)
                b = db.get_item_by_index(char_id, index)
                return (b["item_id"], index) if b else (None, None)
            return None, None

        src_id, src_bag = _locate(c1, index1)
        dst_id, dst_bag = _locate(c2, index2)
        if src_id is None or dst_id is None:
            s.respond(msg, {0: 2})
            return
        sdef = economy.ITEMS.get(src_id, {})
        ddef = economy.ITEMS.get(dst_id, {})
        if sdef.get("type") != "equipment" or ddef.get("type") != "equipment":
            s.respond(msg, {0: 2})
            return
        if sdef.get("subtype") != ddef.get("subtype"):
            # inherit only applies within the same equip slot family
            s.respond(msg, {0: 2})
            return
        attrs = db.list_item_attrs(char_id)
        src_a = attrs.get(src_id, {})
        dst_a = attrs.get(dst_id, {})
        src_level = int(src_a.get("level", 0) or 0)
        dst_level = int(dst_a.get("level", 0) or 0)
        # The source item's stored upgrade EXP (gameitem.parm[0]) is what gets
        # inherited — InhertUIRootLogic.UpdateInfo does
        # GetUpgradeLevelByExp(levelUpItem.ItemLevel, levelDownItem.Parm[0]).
        # Items leveled before EXP was tracked (legacy saves / tests) imply the
        # exp they must have spent to reach their stored level.
        erow = GD.equip_row(dst_id) or {}
        part_id = int(erow.get("position", -1)) \
            if erow.get("position") is not None else ddef.get("subtype", 0)
        if part_id < 0:
            part_id = ddef.get("subtype", 0)
        src_parm = src_a.get("parm") or [0, 0, 0, 0, 0, 1, 0, 0]
        src_exp = int(src_parm[0]) if src_parm else 0
        src_exp = max(src_exp,
                      GD.upgrade_exp_for_levels(part_id, 0, src_level))
        new_dst_level, used = GD.upgrade_levels_from_exp(
            part_id, dst_level, src_exp)
        if used <= 0:
            s.respond(msg, {0: 2})  # source has no EXP to give
            return
        cost = used                     # costCoinsN == 1 gold per exp
        if db.get_currency(char_id, economy.CURRENCY_GOLD) < cost:
            s.respond(msg, {0: 3})
            return
        db.add_currency(char_id, economy.CURRENCY_GOLD, -cost)
        # BOTH items survive: the donor keeps the un-transferred EXP and its
        # level drops to the highest level the remaining EXP still covers —
        # the client's EquipInhertResponse updates item1 AND item2 in place
        # (GameItem.UpdateItem(response.item1)), so a consumed/destroyed
        # source would leave the level-down piece as a stale container ref.
        src_remaining = max(0, src_exp - used)
        new_src_level, _ = GD.upgrade_levels_from_exp(part_id, 0,
                                                      src_remaining)
        src_parm = list(src_a.get("parm") or [0, 0, 0, 0, 0, 1, 0, 0])
        src_parm[0] = src_remaining
        db.set_item_attr(char_id, src_id, level=new_src_level, parm=src_parm)
        dst_parm = list(dst_a.get("parm") or [0, 0, 0, 0, 0, 1, 0, 0])
        dst_parm[0] = int(dst_parm[0] or 0) + used
        db.set_item_attr(char_id, dst_id, level=new_dst_level, parm=dst_parm)
        dst_index = dst_bag if dst_bag is not None \
            else db.get_item_index(char_id, dst_id)
        src_index = src_bag if src_bag is not None else index1
        s.respond(msg, {0: 0, 1: c1, 2: c2,
                        3: P.encode_gameitem(src_index, src_id,
                                             level=new_src_level,
                                             parm=src_parm),
                        4: P.encode_gameitem(dst_index, dst_id,
                                             level=new_dst_level,
                                             parm=dst_parm)})
        # live-update the client's copies of both items, then refresh power
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            c1, src_index,
            P.encode_gameitem(src_index, src_id, level=new_src_level,
                              parm=src_parm)))
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            c2, dst_index,
            P.encode_gameitem(dst_index, dst_id, level=new_dst_level,
                              parm=dst_parm)))
        self._refresh_attr_push(s, char_id, notify_comb=True)
        self._sync_backpack(s, char_id)
        log.info("%s inherited %s exp (%s) from %s onto %s (lv %s->%s)",
                 row["name"], used, src_exp, src_id, dst_id, dst_level,
                 new_dst_level)

    def _find_inhert_attr(self, char_id: int, src_id: int, dst_id: int,
                          src_slot: int, dst_slot: int, weapon: bool) -> dict:
        """Validate an attribute/weapon-inhert request and locate the source
        attribute entry.

        `weapon` picks weapon_inhert (SubType 0 pieces) vs attribute_inhert
        (armor); both pieces must be equipment of the same family. Returns the
        source random_attri entry to move, or None when the request is
        invalid (different families, missing slot, same item).
        """
        db = self.server.db
        sdef = economy.ITEMS.get(src_id, {})
        ddef = economy.ITEMS.get(dst_id, {})
        if sdef.get("type") != "equipment" or ddef.get("type") != "equipment":
            return None
        src_is_weapon = (sdef.get("slot") == 0)
        if src_is_weapon != (ddef.get("slot") == 0) or src_is_weapon != weapon:
            # weapon_inhert/attribute_inhert must match the piece family
            return None
        if src_id == dst_id:
            return None
        sa = db.get_item_attr(char_id, src_id)
        for e in (sa.get("random_attri") or []):
            if int(e.get("index", 0)) == src_slot:
                return e
        return None

    async def _handle_inhert_move(self, s: Session, msg, weapon: bool) -> None:
        """Shared body for attribute_inhert(302) / weapon_inhert(305).

        Request: {index1(0) source IndexId (equipped piece), index2(1) target
        IndexId (bag piece), attribute_index1(2) 1-based source attr slot,
        attribute_index2(3) 1-based target slot}. The reply is just
        {state(0)}; the client's update_item handler then refreshes the panel
        via EquipInhertRootLogic.UpdateInhertItem.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        src_index = self._int(msg.body.get(0))
        dst_index = self._int(msg.body.get(1))
        src_slot = self._int(msg.body.get(2))
        dst_slot = self._int(msg.body.get(3))
        if None in (src_index, dst_index, src_slot, dst_slot):
            s.respond(msg, {0: 2})
            return
        src = db.get_item_by_index(char_id, src_index)
        dst = db.get_item_by_index(char_id, dst_index)
        if src is None or dst is None or dst_index >= 10000:
            # source may be worn or bagged; target must be a bag piece
            s.respond(msg, {0: 2})
            return
        src_id, dst_id = src["item_id"], dst["item_id"]
        entry = self._find_inhert_attr(char_id, src_id, dst_id, src_slot,
                                       dst_slot, weapon)
        if entry is None:
            s.respond(msg, {0: 2})
            return
        # fee: GameItem.GetInhertPrice(target quality, isweapon) — the gold
        # price the client showed (QualityData.EquipInherit/WeaponInherit)
        dst_attr = db.get_item_attr(char_id, dst_id)
        fee = GD.inherit_price(dst_id, int(dst_attr.get("quality", 0)),
                               weapon)
        if db.get_currency(char_id, economy.CURRENCY_GOLD) < fee:
            s.respond(msg, {0: 3})
            return
        # MOVE: source loses the attribute, target slot takes a copy of it
        sa = db.get_item_attr(char_id, src_id)
        src_ra = [dict(e) for e in (sa.get("random_attri") or [])
                  if int(e.get("index", 0)) != src_slot]
        new_entry = dict(entry)
        new_entry["index"] = dst_slot
        dst_ra = [dict(e) for e in (dst_attr.get("random_attri") or [])
                  if int(e.get("index", 0)) != dst_slot]
        dst_ra.append(new_entry)
        # re-derive the target's quality tier from its new attribute set so the
        # colour always matches the attributes (repo convention; the client
        # also recomputes GetQualityByScore on the next item sync)
        db.set_item_attr(char_id, src_id, random_attri=src_ra)
        db.set_item_attr(char_id, dst_id,
                         random_attri=dst_ra,
                         quality=GD._appraised_quality(dst_id, dst_ra))
        db.add_currency(char_id, economy.CURRENCY_GOLD, -fee)
        s.respond(msg, {0: 0})
        # live-update client copies of both items (update_item handler feeds
        # EquipInhertRootLogic.UpdateInhertItem and the equip bag)
        src_attr = db.get_item_attr(char_id, src_id)
        dst_attr = db.get_item_attr(char_id, dst_id)
        dst_index_id = dst["id"] if dst_index < 10000 else dst_index
        if src_index >= 10000:
            slot = src_index - 10000
            if db.get_equipped(char_id, slot) == src_id:
                s.push(P.UPDATE_ITEM, P.encode_update_item(
                    P.CONTAINER_EQUIPPACK, src_index,
                    P.encode_gameitem(src_index, src_id,
                                      quality=src_attr.get("quality", 0),
                                      level=src_attr.get("level", 0),
                                      appraise=src_attr.get("appraise", 0),
                                      random_attri=src_attr.get(
                                          "random_attri"),
                                      parm=src_attr.get("parm"))))
        else:
            s.push(P.UPDATE_ITEM, P.encode_update_item(
                P.CONTAINER_EQUIP_BACKPACK, src_index,
                P.encode_gameitem(src_index, src_id,
                                  quality=src_attr.get("quality", 0),
                                  level=src_attr.get("level", 0),
                                  appraise=src_attr.get("appraise", 0),
                                  random_attri=src_attr.get("random_attri"),
                                  parm=src_attr.get("parm"))))
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIP_BACKPACK, dst_index_id,
            P.encode_gameitem(dst_index_id, dst_id,
                              quality=dst_attr.get("quality", 0),
                              level=dst_attr.get("level", 0),
                              appraise=dst_attr.get("appraise", 0),
                              random_attri=dst_attr.get("random_attri"),
                              parm=dst_attr.get("parm"))))
        self._sync_backpack(s, char_id)
        self._refresh_attr_push(s, char_id, notify_comb=True)
        log.info("%s %s-inherit %s->%s (attrs %d->%d, fee %d)",
                 row["name"], "weapon" if weapon else "armor",
                 src_id, dst_id, src_slot, dst_slot, fee)

    async def h_attribute_inhert(self, s: Session, msg) -> None:
        await self._handle_inhert_move(s, msg, weapon=False)

    async def h_weapon_inhert(self, s: Session, msg) -> None:
        await self._handle_inhert_move(s, msg, weapon=True)

    async def h_equip_enhance(self, s: Session, msg) -> None:
        """equip_enhance (167): raise a bag equipment item's upgrade level.

        Evidence: analysis/EnhanceUIRootLogic.cs. OnClickUpLevelBtn sends
        {indexId} to go +1; OnClickAllLevelBtn sends {indexId, level} with the
        max affordable level. The client pre-validates level (< character
        level) and affordability (enhance material item 3001 + gold) using
        EquipData.GetUpgradeExpValByLevel/GetUpgradeMoneyByQualityAndLevel
        (replicas live in game_data.upgrade_*_cost against the real
        EquipmentUpgradeData table). The response is NOT wired on the client:
        the result reaches it through the update_item push below, whose
        gameitem.level handler calls SetEquipEnhanceLevel(subType, level) and
        refreshes the enhance window.
        """
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        char_id = row["id"]
        index_id = self._int(msg.body.get(0))
        item = db.get_item_by_index(char_id, index_id)
        if item is None:
            log.warning("%s enhance: unknown item index %s",
                        row["name"], index_id)
            return
        item_id = item["item_id"]
        worn = index_id >= 10000
        sdef = economy.ITEMS.get(item_id, {})
        if sdef.get("type") != "equipment":
            log.warning("%s enhance: item %s not equipment", row["name"],
                        item_id)
            return
        # EquipData position drives the EquipmentUpgradeData part (0 weapon,
        # 1..5 armor); for items without a real row fall back to the subtype.
        erow = GD.equip_row(item_id) or {}
        part_id = int(erow.get("position", -1)) \
            if erow.get("position") is not None else sdef.get("subtype", 0)
        if part_id < 0:
            part_id = sdef.get("subtype", 0)
        attrs = db.list_item_attrs(char_id)
        a = attrs.get(item_id, {})
        cur_level = max(0, int(a.get("level", 0) or 0))
        player_level = int(row["level"])
        requested = self._int(msg.body.get(1), 0)
        # OnClickUpLevelBtn sends only the indexId (no level field); treat an
        # absent/zero level as a single upgrade.
        target = cur_level + 1 if requested <= 0 else requested
        target = min(target, player_level)          # client caps enhance at lv
        if target <= cur_level:
            return                                   # no level to gain
        quality = int(a.get("quality", 0) or 0)
        need_exp = GD.upgrade_exp_for_levels(part_id, cur_level, target)
        need_money = GD.upgrade_money_for_levels(part_id, cur_level, target)
        if need_exp <= 0 and need_money <= 0:
            log.warning("%s enhance %s: no upgrade table for part %s up to %s",
                        row["name"], item_id, part_id, target)
            return
        # enhance material is ItemData 3001 ("零散配件"): one unit per exp point
        have_material = db.get_item_count(char_id, 3001)
        have_gold = db.get_currency(char_id, economy.CURRENCY_GOLD)
        if have_material < need_exp or have_gold < need_money:
            log.info("%s enhance %s -> lv %s blocked: need %s mat/%s gold, "
                     "have %s/%s", row["name"], item_id, target, need_exp,
                     need_money, have_material, have_gold)
            return
        db.add_item(char_id, 3001, -need_exp)
        db.add_currency(char_id, economy.CURRENCY_GOLD, -need_money)
        prev_exp = max(0, int((
            (a.get("parm") or [0])[0] if isinstance(a.get("parm"), (list, tuple))
            and len(a.get("parm")) else 0) or 0))
        db.set_item_attr(char_id, item_id, level=target,
                         parm=[prev_exp + need_exp] +
                              list(a.get("parm") or [0])[1:])
        a = db.list_item_attrs(char_id).get(item_id, {})
        # live-update the item (client derives EquipEnhanceList[subType] from
        # the pushed gameitem.level) and refresh combat/power. The gameitem
        # MUST carry appraise + random_attri: update_item_handler nulls
        # Appraise/Random_AttriDic when the fields are absent, which turns the
        # item "unappraised" (raw stored quality shows as the colour) and
        # strips its rolled attributes until the next full backpack sync.
        self._sync_backpack(s, char_id)
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_EQUIPPACK if worn else P.CONTAINER_EQUIP_BACKPACK,
            index_id,
            P.encode_gameitem(index_id, item_id, quality=quality,
                              level=target,
                              appraise=int(a.get("appraise", 0) or 0),
                              random_attri=a.get("random_attri"),
                              parm=[prev_exp + need_exp] +
                                   list(a.get("parm") or [0])[1:])))
        self._refresh_attr_push(s, char_id, notify_comb=True)
        s.respond(msg, {0: 0})
        self._bump_daily_active(char_id, 8)      # DAILY_ACTIVE_TYPE.EQUIP_UPGRADE
        log.info("%s enhanced %s (part %s) %s -> lv %s (exp +%s, gold -%s)",
                 row["name"], item_id, part_id, cur_level, target,
                 need_exp, need_money)

    async def h_equip_fashion(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = msg.body.get(0)
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "fashion":
            s.respond(msg, {0: 2})
            return
        db.add_item(char_id, item_id, -brow["count"])
        data = db.get_char_data(char_id)
        data["worn_fashion"] = item_id
        db.set_char_data(char_id, data)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_FASHION_BACKPACK, index_id))
        self._sync_fashion(s, char_id)

    async def h_unequip_fashion(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        data = db.get_char_data(char_id)
        old = data.pop("worn_fashion", None)
        if old is None:
            s.respond(msg, {0: 2})
            return
        db.set_char_data(char_id, data)
        db.add_item(char_id, old, 1)
        s.respond(msg, {0: 0})
        s.push(P.UPDATE_ITEM, P.encode_update_item(
            P.CONTAINER_FASHION_BACKPACK, db.get_item_index(char_id, old),
            P.encode_gameitem(db.get_item_index(char_id, old), old)))
        self._sync_fashion(s, char_id)

    async def h_open_item_package(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        # open_item_package.request {indexId(0), indexId2(1), count(2)} — the
        # client sends the BACKPACK row index, not an item id.
        index_id = msg.body.get(0)
        count = max(1, int(msg.body.get(2, 1)))
        brow = db.get_item_by_index(char_id, index_id)
        if brow is None:
            s.respond(msg, {0: 2})
            return
        item_id = brow["item_id"]
        idef = economy.ITEMS.get(item_id)
        if idef is None or idef.get("type") != "package":
            s.respond(msg, {0: 2})
            return
        if brow["count"] < count:
            s.respond(msg, {0: 3})
            return
        # LOCK boxes: LOCK_KEY (21) alone never opens; a LOCK1 (20) box needs
        # its matching key (ItemData FunLock) at field 1 (indexId2) — the
        # client (ItemInfoRootLogic.OnClickOpenBoxBtn) sends the KEY's BACKPACK
        # index there. Both the box and the key are consumed on success.
        iro = GD.item_table().get(item_id)
        ibe = iro or {}
        it_type = str(idef.get("item_type") or ibe.get("ItemType") or "")
        if it_type == "21":
            s.push(P.RET_OPEN_ITEM_PACKAGE,
                   {0: sproto.encode_object_array([])})
            return
        key_item_id = 0
        if it_type == "20":
            fun_lock = str(ibe.get("FunLock") or "")
            key_index = msg.body.get(1)
            krow = (db.get_item_by_index(char_id, key_index)
                    if key_index is not None else None)
            if (not fun_lock or krow is None
                    or str(krow["item_id"]) != fun_lock):
                s.push(P.RET_OPEN_ITEM_PACKAGE,
                       {0: sproto.encode_object_array([])})
                return
            key_item_id = krow["item_id"]
        # The client ships no box->reward table (the original server rolled the
        # drop offline), so GD.box_reward resolves what IS derivable from the
        # real tables (profession equip/weapon packs, badge case/pack boxes).
        # Curated legacy rows (GAME_ITEM placeholders 4/40...) still feed the
        # fallback below; a real box with no derivable reward is NOT consumed
        # rather than silently destroyed.
        rewards = GD.box_reward(item_id)
        if rewards is None:
            curated = idef.get("contents", {})
            gold = int(idef.get("gold") or 0)
            if not curated and not gold:
                s.push(P.RET_OPEN_ITEM_PACKAGE,
                       {0: sproto.encode_object_array([])})
                return
            bag_grants = sorted(curated.items())
            exp = honor = 0
        else:
            bag_grants = rewards["items"]
            exp = int(rewards.get("exp") or 0)
            honor = int(rewards.get("honor") or 0)
            gold = 0
        db.add_item(char_id, item_id, -count)
        if key_item_id:
            db.add_item(char_id, key_item_id, -1)
        if gold:
            db.add_currency(char_id, economy.CURRENCY_GOLD, gold * count)
        stacks = []
        if gold:
            stacks.append(P.encode_win_item(1001, gold * count))
        for iid, cnt in bag_grants:
            try:
                iid = int(iid)
            except (TypeError, ValueError):
                log.warning("box grant: dropped non-numeric id %r", iid)
                continue
            if iid == self._EXP_ITEM:
                exp += cnt
            elif iid == 2002:
                honor += cnt
            elif GD.currency_item_currency(iid) is not None:
                db.add_currency(char_id, GD.currency_item_currency(iid),
                                cnt * count)
                stacks.append(P.encode_win_item(str(iid), cnt * count))
            elif iid in economy.ITEMS:
                db.add_item(char_id, iid, cnt * count)
                stacks.append(P.encode_win_item(str(iid), cnt * count))
            else:
                log.warning("box grant: dropped id %s (no ItemData row)", iid)
        if exp:
            _level, exp_left = db.add_exp(char_id, exp * count)
            stacks.append(P.encode_win_item(self._EXP_ITEM, exp * count))
        if honor:
            t_level, t_exp = self._add_title_exp(char_id, honor * count)
            stacks.append(P.encode_win_item(2002, honor * count))
        # exp boxes ride the aoi_update_attribute push too (the HUD exp bar
        # reads the same frame the item-panel exp icon shows).
        if exp or honor or gold:
            self._refresh_attr_push(s, char_id,
                                    exp=exp_left if exp else None,
                                    title_level=t_level if honor else None,
                                    title_exp=t_exp if honor else None)
        # ret_open_item_package(617) {items(0) list<item>}
        s.push(P.RET_OPEN_ITEM_PACKAGE,
               {0: sproto.encode_object_array(stacks)})
        self._sync_backpack(s, char_id)

    async def h_request_update_storagepack(self, s: Session, msg) -> None:
        """request_update_storagepack (139) -> ret_request_update_storagepack
        (550) push. The v235 client's Protocol.cs registers ONLY a request
        class for 139 (no response), and NetReceiver routes the storage-panel
        contents through the ret_(550) handler (it rewrites the client's
        EQUIP_BACKPACK container from the `gameitems` map keyed by indexId),
        so a {state}-style echo on 139 would be dropped and the storage panel
        would stay empty. Map key: storage rows are keyed by item_id (the
        storagepack table has no per-row index), matching put/take.
        """
        row = self._require_char(s)
        if row is None:
            return
        self._push_storage(s, row)

    def _push_storage(self, s: Session, row) -> None:
        """Push the storage-pack contents as a ret_request_update_storagepack
        (550) object map. `gameitems` is read by the client with
        read_map((gameitem v) => v.indexId), so every row's indexId must be
        unique and stable — storage rows are keyed by item_id (the storagepack
        table has no per-row index), and take (141) echoes that indexId back."""
        rows = self.server.db.list_storage(row["id"])
        blobs = [P.encode_gameitem(r["item_id"], r["item_id"],
                                   stack=r["count"]) for r in rows]
        s.push(P.RET_REQUEST_UPDATE_STORAGEPACK,
               {0: sproto.encode_object_array(blobs)})

    async def h_put_item_storagepack(self, s: Session, msg) -> None:
        """put_item_storagepack (140): field 0 is the BACKPACK row's indexId
        (the client's request class has only that one field — no count). The
        row is resolved to its item id, then 1 unit is moved to storage. The
        index must resolve to a live bag row; a missing row is a real failure
        (the client only sends indexes it learned from the container)."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        index_id = self._int(msg.body.get(0))
        it = db.get_item_by_index(char_id, index_id) if index_id is not None \
            else None
        if it is None:
            s.respond(msg, {0: 2})
            return
        item_id = it["item_id"]
        count = max(1, self._int(msg.body.get(1), 1))
        if db.get_item_count(char_id, item_id) < count:
            log.warning("char %s storage put rejected (index %s item %s have %s)",
                        char_id, index_id, item_id,
                        db.get_item_count(char_id, item_id))
            s.respond(msg, {0: 2})
            return
        db.add_item(char_id, item_id, -count)
        db.add_storage(char_id, item_id, count)
        s.respond(msg, {0: 0})
        self._sync_backpack(s, char_id)
        self._push_storage(s, row)
        log.info("char %s put item %s x%s into storage (now %s)",
                 char_id, item_id, count, db.get_storage_count(char_id, item_id))

    async def h_take_item_storagepack(self, s: Session, msg) -> None:
        """take_item_storagepack (141): field 0 is the storage row's indexId,
        which the 550 push keyed by ITEM id (the storagepack table has no
        per-row index). Treat it as an item id directly — resolving it against
        the backpack container would mis-map a coincidentally-equal bag row."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        char_id = row["id"]
        item_id = self._int(msg.body.get(0))
        if item_id is None:
            s.respond(msg, {0: 2})
            return
        count = max(1, self._int(msg.body.get(1), 1))
        if db.get_storage_count(char_id, item_id) < count:
            log.warning("char %s storage take rejected (item %s have %s)",
                        char_id, item_id,
                        db.get_storage_count(char_id, item_id))
            s.respond(msg, {0: 2})
            return
        db.add_storage(char_id, item_id, -count)
        db.add_item(char_id, item_id, count)
        s.respond(msg, {0: 0})
        self._sync_backpack(s, char_id)
        self._push_storage(s, row)
        log.info("char %s took item %s x%s from storage (now %s)",
                 char_id, item_id, count, db.get_storage_count(char_id, item_id))

    async def h_request_random_name(self, s: Session, msg) -> None:
        sex = msg.body.get(0, 0)
        first = ["Johnny", "Vito", "Lucky", "Tony", "Frankie", "Sonny"] \
            if not sex else ["Maria", "Angela", "Rosa", "Gina", "Carmela"]
        last = ["Gambino", "Corleone", "Moretti", "Santoro", "Bianchi"]
        import random
        name = "%s %s" % (random.choice(first), random.choice(last))
        s.respond(msg, {0: name})

    async def h_change_item_state(self, s: Session, msg) -> None:
        # change_item_state {0 indexId, 1 type}: the "New" badge is cleared
        # client-side (gameitem.parm[5] -> 1) and the server persists it so
        # re-fetched / re-equipped items don't show "New" again.
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        index_id = msg.body.get(0)
        if index_id is not None:
            self.server.db.mark_item_viewed(row["id"], int(index_id))
        s.respond(msg, {0: 0})

    # ------------------------------------------------------------------
    # combat / npcs
    # ------------------------------------------------------------------
    def _player_attack_power(self, char_id: int) -> int:
        db = self.server.db
        attack = economy.PLAYER_BASE_ATTACK
        weapon = db.get_equipped(char_id, 0)
        if weapon is not None:
            attack += economy.ITEMS.get(weapon, {}).get("power", 0)
        badge = db.get_char_data(char_id).get("worn_badge")
        if badge:
            attack += economy.ITEMS.get(badge, {}).get("power", 0)
        return attack

    def _sync_skills(self, s: Session, char_id: int) -> None:
        # The client parses tag 0 as map<string, skill_info>: an object array
        # of skill_info blobs whose string skillId becomes the dict key.
        # Elements must be skill_info objects (string skillId!) or the client
        # throws "invalid pos" inside read_string and drops the push.
        # indexPos/indexPos2 replicate the dev template (combo attacks off the
        # bar, dodge on slot 0, weapon skill on slot 1; persisted drags win).
        rows = self.server.db.list_skills(char_id)
        pos = GD.build_skill_positions(
            [r["skill_id"] for r in rows],
            persisted_pos={r["skill_id"]: r["pos"] for r in rows})
        blobs = [P.encode_skill_info(
            r["skill_id"], r["level"], index_pos=pos[r["skill_id"]][0],
            index_pos2=pos[r["skill_id"]][1]) for r in rows]
        s.push(P.SYNC_SKILL_INFO, {0: sproto.encode_object_array(blobs)})

    async def h_skill_use(self, s: Session, msg) -> None:
        wp = s.world_player
        if wp is None:
            return
        # skill_use.request {targetId(0), skillId(1 STRING), combo(2 bool)}
        target_id = msg.body.get(0)
        skill_id = msg.body.get(1, "")
        # ret_skill_use {sendderId(0), targetId(1), skillId(2 STRING)}
        self.server.world.broadcast(
            wp.map_id, P.RET_SKILL_USE,
            {0: wp.char_id, 1: target_id, 2: str(skill_id)}, exclude=None)

    async def h_attack_local_npc(self, s: Session, msg) -> None:
        db = self.server.db
        wp = s.world_player
        if wp is None:
            return
        # npcid is an int on attack_local_npc but a STRING on local_npc_die
        npc_id = self._int(msg.body.get(0))
        # skillId arrives as a STRING (SprotoType.attack_local_npc)
        skill_id = self._int(msg.body.get(1), 1)
        npc = self.server.world.get_npc(wp.map_id, npc_id)
        if npc is None:
            s.respond(msg, {0: 2})   # unknown
            return
        if npc.dead:
            # lazy respawn: the NPC is back at full strength for this fight
            self.server.world.respawn_npc(npc)
        skill = economy.SKILLS.get(skill_id, {"damage": 5})
        skill_level = db.get_skill(wp.char_id, skill_id)
        if skill_level is not None:
            skill = dict(skill)
            skill["damage"] += 5 * (skill_level["level"] - 1)
        attack = self._player_attack_power(wp.char_id)
        damage = attack + skill["damage"]
        npc.hp = max(0, npc.hp - damage)
        # damage popup to everyone on the map — show_damage_board carries
        # an object array of acceptdamge at tag 0 (client: request.damges)
        self.server.world.broadcast(
            wp.map_id, P.SHOW_DAMAGE_BOARD,
            {0: P.encode_damage_board([P.encode_acceptdamge(
                npc_id, damage, str(skill_id))])})
        if npc.hp > 0:
            s.respond(msg, {0: 0})
            # the NPC fights back — the popup rides show_damage_board(511),
            # the ONLY damage-board push NetReceiver wires a handler for
            # (accept_damge 111 is client->server only and gets dropped)
            hp, max_hp = db.get_hp(wp.char_id)
            counter = self.server.world.npc_attack(npc)
            hp = db.set_hp(wp.char_id, hp - counter)
            self.server.world.broadcast(
                wp.map_id, P.SHOW_DAMAGE_BOARD,
                {0: P.encode_damage_board([P.encode_acceptdamge(
                    wp.char_id, counter)])})
            if hp <= 0:
                wp.dead = True
                # notice_relife_player: type(0) int, cost(1) int,
                # itemId(2) STRING, characterid(3) int, name(4) STRING.
                # The client dereferences GetItemDataByID(itemId).BackPackIcon,
                # so a valid (string) item id is mandatory — the revive
                # potion row from ItemData.
                self.server.world.broadcast(
                    wp.map_id, P.NOTICE_RELIFE_PLAYER,
                    {0: 1, 1: 0, 2: "9011", 3: wp.char_id, 4: wp.name})
            return
        await self._pay_npc_kill(s, wp, npc)
        s.respond(msg, {0: 0})

    async def _pay_npc_kill(self, s: Session, wp, npc) -> None:
        """Grant exp/gold/items for a dead open-world NPC and sync the
        client (aoi_update_attribute + backpack + drop_item_info)."""
        db = self.server.db
        exp, gold, drops = self.server.world.kill_npc(npc, wp.char_id, wp.name)
        npcid = economy.NPC_KINDS[npc.kind]["npcdataid"]
        # local_npc_die.npcid is a STRING on the client (read_string) — send
        # the npc's NpcData row id, which is also what FindObjInScene keys on
        # via ObjInitNpcData (mServerID is the int id; the death lookup uses
        # the row id, matching what npc_create carried).
        self.server.world.broadcast(
            wp.map_id, P.LOCAL_NPC_DIE, {0: npcid, 3: 0})
        # advance the accepted online mission when its target NPC drops
        self._bump_online_mission(s, wp.char_id, npcid, wp.map_id)
        # advance regular kill/scuffle missions on their LogicID target
        self._bump_kill_missions(s, wp.char_id, npcid, wp.map_id)
        # credit a fight scene board when the killed NPC was its boss/guard
        if npc.npc_id in getattr(s, "battle_targets", ()) and \
                getattr(s, "battle_key", None):
            bk = s.battle_key
            self.server.battle.add_damage(
                bk[0], bk[1], wp.char_id, wp.name, npc.max_hp)
            self.server.battle.set_last_kill(bk[0], bk[1], wp.name)
        # guild city capture: the defending guard died -> resolve ownership
        if getattr(s, "battle_key", None) and \
                s.battle_key[0] == "guildcap":
            self._resolve_guild_capture(s, wp, npc)
        # domin capture: the building's guard died -> the killer's guild
        # takes the building (its row flips to owned on the domin panel)
        if getattr(s, "battle_key", None) and \
                s.battle_key[0] == "domin":
            self._resolve_domin_capture(s, wp, npc)
        for item_id, cnt in drops.items():
            db.add_item(wp.char_id, item_id, cnt)
            # drop_item_info's body IS the flat SprotoType.drop_item_info
            # object (serverId/pos_x/pos_z/type/item/ownServerId) — wrapping
            # it in {0: blob} makes the real client throw on decode and
            # freeze the moment loot drops.
            self.server.world.broadcast(
                wp.map_id, P.DROP_ITEM_INFO,
                P.encode_drop_item_info(npc.npc_id, item_id, cnt,
                                        npc.pos["x"], npc.pos["z"]))
        if gold:
            db.add_currency(wp.char_id, economy.CURRENCY_GOLD, gold)
        title_level, title_exp = self._add_title_exp(
            wp.char_id, economy.TITLE_HONOR_PER_KILL)
        level, exp_left = db.add_exp(wp.char_id, exp)
        gold_total = db.get_currency(wp.char_id, economy.CURRENCY_GOLD)
        ingot = db.get_currency(wp.char_id, economy.CURRENCY_INGOT)
        hp, max_hp = db.get_hp(wp.char_id)
        wp.title_level, wp.title_exp = title_level, title_exp
        # aoi_update_attribute is the client's real exp/level/hp/money sync
        # (ExpLineRootLogic.UpdateExp); sync_common_data is serverTime state
        # and must NOT carry level/exp. comb_value must be the MAIN PLAYER's
        # actual power — aoi_update_attribute_handler calls
        # ChangeLevel(level, combValue) and PlayerModelPageRootLogic.UpdateCombo,
        # so a 0 here collapses the HUD combat value after every kill.
        equip = db.list_equipped_quality(wp.char_id)
        attr_map = db.list_item_attrs(wp.char_id)
        power, _ = W.compute_power(level, equip,
                                   profession=db.get_character(
                                       wp.char_id)["profession"],
                                   attrs=attr_map,
                                   refine=db.get_refine_levels(wp.char_id))
        s.push_raw(P.AOI_UPDATE_ATTRIBUTE, P.encode_aoi_update_attribute(
            wp.char_id, hp, exp_left, level, max_hp, gold_total,
            ingot=ingot, comb_value=power,
            title_level=title_level, title_exp=title_exp))
        self._sync_backpack(s, wp.char_id)
        log.info("char %d killed npc kind %d (exp +%d gold +%d)",
                 wp.char_id, npc.kind, exp, gold)

    async def h_local_npc_die(self, s: Session, msg) -> None:
        """local_npc_die (307, fire-and-forget) — three client shapes.

        * Rob-car MISSION EVENT: CitySimController sends `{type=2}` after
          stealing a random car / `{type=6}` after a TARGET_ROB_CAR theft
          (`isCurMissionTypeEnable(ROB_CAR/TARGET_ROB_CAR)`), with no npcid.
          Field 0 is the STRING npcid in the request class, so the old
          `{0:<int>}` bounce here desynced the Mono decode — ack empty.
        * Ragdoll/impact kill: ObjZombieRagdollPlayer.SendServerDieAction
          sends `{npcid = NpcData row id STRING, x(1), z(2), type(3)=0}` (or
          type=3 for IMPACT_NPC). The server must resolve the ROW id to the
          spawned kind and pay the kill.
        * Mission clear: SceneManager sends `{npcid=missionId STRING, type=4}`.
        """
        wp = s.world_player
        if wp is None:
            return
        ev_type = self._int(msg.body.get(3), 0)
        npcid = msg.body.get(0)
        if not npcid and ev_type in (2, 6):
            log.info("char %d rob-car event type=%d", wp.char_id, ev_type)
            s.respond(msg, {})
            return
        if not npcid:
            s.respond(msg, {})
            return
        # field 0 is the NpcData ROW id (a string), NOT the server npc id:
        # map it back to a kind, then to a spawned instance (prefer the one
        # nearest to the reported x/z so co-located gangs pay out the right
        # victim; fall back to any live one of that kind).
        npcid = str(npcid)
        kind = None
        for k, d in economy.NPC_KINDS.items():
            if d.get("npcdataid") == npcid:
                kind = k
                break
        if kind is None:
            s.respond(msg, {})
            return
        x, z = self._int(msg.body.get(1)), self._int(msg.body.get(2))
        cands = [n for n in self.server.world.npcs.get(wp.map_id, {}).values()
                 if n.kind == kind and not n.dead]
        if cands:
            target = min(cands,
                         key=lambda n: ((n.pos["x"] - (x or 0)) ** 2 +
                                        (n.pos["z"] - (z or 0)) ** 2))
        else:
            target = None
        if target is None:
            target = self.server.world.spawn_npc(
                kind, wp.map_id, {"x": x or 400, "y": 0, "z": z or 400, "o": 0})
        s.respond(msg, {0: 0})
        await self._pay_npc_kill(s, wp, target)

    def _add_title_exp(self, char_id: int, amount: int) -> tuple:
        """Grant title exp (声望). Returns the new (title_level, title_exp).

        Honor only banks — promoting to the next title is an explicit
        title_req_level_up (the client's promote button enables while
        CurTitleExp >= the next row's EXP, so auto-bumping here would
        desync the button state).
        """
        t = self.server.db.get_title(char_id)
        level, exp = t["level"], t["exp"] + int(amount)
        self.server.db.set_title(char_id, level, exp)
        return level, exp

    def _push_title_attr(self, s: Session, wp) -> None:
        """Repaint title_level/exp for the player and every nearby client."""
        db = self.server.db
        hp, max_hp = db.get_hp(wp.char_id)
        data = db.get_char_data(wp.char_id) or {}
        power = int(data.get("power", 0) or 0)
        gold = db.get_currency(wp.char_id, economy.CURRENCY_GOLD)
        diamond = db.get_currency(wp.char_id, economy.CURRENCY_DIAMOND)
        ingot = db.get_currency(wp.char_id, economy.CURRENCY_INGOT)
        weapon_id = db.get_equipped(wp.char_id, 0)
        blob = P.encode_aoi_update_attribute(
            wp.char_id, hp, 0, wp.level, max_hp, gold, diamond, power,
            weapon_id, None, ingot=ingot, title_level=wp.title_level,
            title_exp=wp.title_exp)
        frame = P.encode_frame_raw(P.AOI_UPDATE_ATTRIBUTE, blob)
        for p in self.server.world.others(wp.map_id, wp.char_id):
            p.conn.send_raw(frame)
        s.send_raw(frame)

    async def h_title_req_level_up(self, s: Session, msg) -> None:
        """title_req_level_up(156) -> ret_title_req_level_up(569).

        JSShengWangLogic.OnClickPromoteBtn sends this with an empty body when
        CurTitleExp >= the next title's EXP and CurTitleLevel is exactly one
        below it. Consume the required honor, bump the level and PUSH the
        ret_title_req_level_up(569) frame {title_level(0), title_exp(1)} —
        the client's ret_title_req_level_up handler writes both into
        CurTitleLevel/CurTitleExp, closes the wait box and swaps the head
        icon. The release-then-set split (update the live WorldPlayer first,
        then broadcast the honour via aoi_update_attribute) keeps nearby
        clients' head icons in sync.
        """
        row = self._require_char(s)
        if row is None:
            return
        t = self.server.db.get_title(row["id"])
        level, exp = t["level"], t["exp"]
        need = economy.title_exp_for_level(level)
        if need is None or exp < need:
            # at the cap or short on honor — the client gate should prevent
            # this; ack without the ret push so the wait box just times out
            # instead of faking a promotion toast
            s.respond(msg, {})
            return
        new_exp = exp - need
        new_level = level + 1
        self.server.db.set_title(row["id"], new_level, new_exp)
        wp = getattr(s, "world_player", None)
        if wp is not None:
            wp.title_level, wp.title_exp = new_level, new_exp
            self._push_title_attr(s, wp)
        s.push(P.RET_TITLE_REQ_LEVEL_UP, {0: new_level, 1: new_exp})
        s.respond(msg, {})
        log.info("char %d title %d -> %d (honor %d)",
                 row["id"], level, new_level, new_exp)

    async def h_accept_damage(self, s: Session, msg) -> None:
        wp = s.world_player
        if wp is None:
            return
        # accept_damge body is SprotoType.accept_damge.request: damges(0) is
        # an OBJECT ARRAY of acceptdamge. The client never wires a handler
        # for an accept_damge *push* (NetReceiver only handles
        # show_damage_board 511), so the batch the attacker reports is
        # rebroadcast as show_damage_board for the onlookers.
        entries = msg.body.get(0) or []
        if not entries:
            return
        self.server.world.broadcast(
            wp.map_id, P.SHOW_DAMAGE_BOARD,
            {0: P.encode_damage_board(list(entries))},
            exclude=None)

    @staticmethod
    def _pk_can_attack(attacker_row, attacker_guild, target_guild) -> bool:
        """CampTool.ISPlayerCanAttack for a normal PvP scene (no safe areas
        modeled on the server, no teams in-world): pk_mode 1 (all) attacks
        anyone; pk_mode 2 (guild) attacks anyone outside the attacker's
        guild; peace/team mode never passes the client gate here."""
        mode = int(attacker_row["pk_mode"] or 0)
        if mode == 1:
            return True
        if mode == 2:
            ag = attacker_guild["id"] if attacker_guild else 0
            tg = target_guild["id"] if target_guild else 0
            return ag != tg or ag == 0 or tg == 0
        return False

    async def h_local_character_attack(self, s: Session, msg) -> None:
        """local_character_attack(128): the client reports damage dealt to
        another in-world player (SkillLogic after a hit lands on an
        ObjOtherPlayer, ObjPlayerCar ramming, SustainedRangeObj DoT). The
        damage number is computed by the attacker's client; the server gates
        it by PK mode, applies it to the target's HP and broadcasts the new
        HP to every observer (aoi_update_attribute) so the target's bar stays
        authoritative, plus the damage board for onlookers.
        """
        db = self.server.db
        wp = s.world_player
        if wp is None:
            return
        target_id = self._int(msg.body.get(0))
        damage = abs(self._int(msg.body.get(1), 0))
        if target_id is None or damage <= 0:
            return
        target_wp = self.server.world.get_player_anywhere(target_id)
        if target_wp is None or target_wp is wp or target_wp.dead:
            return
        atk_row = db.get_character(wp.char_id)
        tgt_row = db.get_character(target_id)
        if atk_row is None or tgt_row is None:
            return
        if not self._pk_can_attack(atk_row,
                                   db.get_guild_by_member(wp.char_id),
                                   db.get_guild_by_member(target_id)):
            return
        hp, max_hp = db.get_hp(target_id)
        if hp <= 0:
            return
        new_hp = db.set_hp(target_id, hp - damage)
        if new_hp <= 0:
            target_wp.dead = True
        tgt_data = db.get_char_data(target_id) or {}
        blob = P.encode_aoi_update_attribute(
            target_id, new_hp, 0, tgt_row["level"], max_hp,
            db.get_currency(target_id, economy.CURRENCY_GOLD),
            db.get_currency(target_id, economy.CURRENCY_DIAMOND),
            int(tgt_data.get("power", 0) or 0),
            db.get_equipped(target_id, 0), None,
            ingot=db.get_currency(target_id, economy.CURRENCY_INGOT),
            pk_mode=int(tgt_row["pk_mode"] or 0))
        frame = P.encode_frame_raw(P.AOI_UPDATE_ATTRIBUTE, blob)
        for p in self.server.world.others(wp.map_id, target_id):
            p.conn.send_raw(frame)
        target_wp.conn.send_raw(frame)
        # damage popup for everyone watching — must ride show_damage_board
        # (511, wired in NetReceiver) not accept_damge (111, client-only)
        self.server.world.broadcast(
            wp.map_id, P.SHOW_DAMAGE_BOARD,
            {0: P.encode_damage_board([P.encode_acceptdamge(
                target_id, damage)])})
        if target_wp.dead:
            self.server.world.broadcast(
                wp.map_id, P.NOTICE_RELIFE_PLAYER,
                {0: 1, 1: 0, 2: "9011", 3: target_id, 4: target_wp.name})
        log.info("char %d dealt %d to char %d (hp -> %d)",
                 wp.char_id, damage, target_id, new_hp)

    async def h_relife_player(self, s: Session, msg) -> None:
        db = self.server.db
        wp = s.world_player
        row = self._require_char(s)
        if row is None:
            return
        max_hp = db.get_hp(row["id"])[1]
        db.set_hp(row["id"], max_hp)
        if wp is None:
            return
        wp.dead = False
        # aoi_relife_player.request {character(0)} decodes a nested
        # character_relife object whose layout differs from `character`:
        # id(0), attribute_other(1), MOVEMENT(2). The reviving client's
        # ObjOtherPlayer/ObjMainPlayer handlers read character.movement.pos
        # to place the relived body, so tag 2 (not 7) must carry the blob —
        # tag 7 would decode as unknown data and null out movement.
        char_blob = sproto.encode_object(
            {0: wp.char_id, 2: wp.movement_blob()})
        self.server.world.broadcast(
            wp.map_id, P.AOI_RELIFE_PLAYER, {0: char_blob})
        # revive is a full heal: sync observers' HP bar + play the HP_UP popup
        self._refresh_attr_push(s, row["id"], heal_broadcast=True)

    async def h_skill_level_up(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        char_id = row["id"]
        # skillId travels as a STRING on the wire (skill_level_up.request)
        skill_id = self._int(msg.body.get(0))
        if skill_id not in economy.SKILLS:
            self._ack(s, msg, 2)
            return
        # Cost comes from the real SkillupgradeData table (keyed by the
        # TARGET level) — SkillInfoRootLogic shows
        # GetSkillupgradeDataByLevel(level+1).PriceValue and its
        # GameMoneyHelper.BeforeCheckBuy gate blocks under-funded requests,
        # so an unaffordable level-up here means a desync, not a normal play.
        is_all = int(msg.body.get(2, 0) or 0) == 1
        cur = db.get_skill(char_id, skill_id)
        cur_level = int(cur["level"]) if cur else 0
        player_level = int(row["level"] or 1)
        # client cap: upgrade allowed while level+1 < player level, and
        # GameDefine.SKILL_MAX_LEVEL bounds the displayed ladder.
        max_reach = min(GD.SKILL_MAX_LEVEL, player_level - 1)
        if is_all:
            target = cur_level
            spent = 0
            # spend gold into the ladder as far as it goes (the client's
            # "upgrade all" dumps the purse into the selected skill).
            while target < max_reach:
                _, price = GD.skill_upgrade_cost(target + 1)
                if price <= 0 or db.get_currency(
                        char_id, economy.CURRENCY_GOLD) < spent + price:
                    break
                spent += price
                target += 1
            if target == cur_level:
                # nothing to buy: either already maxed (report success) or
                # the purse cannot cover the first rung (insufficient).
                self._ack(s, msg, 0 if cur_level >= max_reach else 3)
                return
            db.add_currency(char_id, economy.CURRENCY_GOLD, -spent)
            db.set_skill_level(char_id, skill_id, target)
        else:
            if cur_level >= max_reach:
                # already at (or past) the client's cap for this player level
                self._ack(s, msg, 0)
                return
            price_type, price = GD.skill_upgrade_cost(cur_level + 1)
            if price <= 0:
                self._ack(s, msg, 2)
                return
            gold = db.get_currency(char_id, economy.CURRENCY_GOLD)
            if gold < price:
                self._ack(s, msg, 3)
                return
            db.add_currency(char_id, economy.CURRENCY_GOLD, -price)
            db.learn_skill(char_id, skill_id)
        self._ack(s, msg, 0)
        self._bump_daily_active(char_id, 10)     # DAILY_ACTIVE_TYPE.SKILL_UPGRADE
        self._sync_skills(s, char_id)

    async def h_change_skill_position(self, s: Session, msg) -> None:
        """Persist a skill's bar slot (change_skill_position tag 192).

        ObjMainPlayer.ChangeSkillPosition/RemoveSkillPosition send
        {skillId(0) string, indexPos(1) int} whenever the player drags a
        skill onto/off a bar slot; indexPos 10 = unassigned, 4..9 = a slot.
        The client applies the change locally immediately, so this only
        records the assignment for the next spawn/sync (the skill_info blobs
        encode the persisted slot).
        """
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        skill_id = self._int(msg.body.get(0), 0)
        pos = int(msg.body.get(1, 10))
        self.server.db.set_skill_pos(row["id"], skill_id, pos)
        self._ack(s, msg, 0)
        self._sync_skills(s, row["id"])

    async def h_change_skill_index(self, s: Session, msg) -> None:
        """Persist the selected skill plan (change_skill_index tag 316).

        The client flips PlayerData.SkillIndex (0/1) when the player toggles
        plan 1/2 and reports it here; it is stored so the plan survives a
        reconnect.
        """
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        # set_char_data REPLACES the whole JSON blob, so merge into the
        # existing data (a bare {"skill_index": ...} write would wipe the
        # char's title/refine/equip_quality/welfare state on every plan
        # toggle).
        data = self.server.db.get_char_data(row["id"])
        data["skill_index"] = int(msg.body.get(0, 0))
        self.server.db.set_char_data(row["id"], data)
        s.respond(msg, {0: 0})

    # ------------------------------------------------------------------
    # guilds
    # ------------------------------------------------------------------
    # Guild_JOB (client Guild_JOB.cs): NO_JOB=-1 Chief=0 VicePresident=1
    # Elder=2 Member=3 Candidate=4
    _G_JOB_LEADER = 0
    _G_JOB_VICE = 1
    _G_JOB_ELDER = 2
    _G_JOB_MEMBER = 3
    _G_JOB_CANDIDATE = 4

    def _guild_member_blob(self, m, online: bool, char=None) -> bytes:
        db = self.server.db
        char = char or db.get_character(m["char_id"])
        level = char["level"] if char else 1
        prof = char["profession"] if char else 0
        try:
            power = (db.get_char_data(m["char_id"]).get("power")
                     or W.compute_power(level,
                                        db.list_equipped_quality(m["char_id"]),
                                        profession=prof)[0])
        except Exception:
            power = 0
        return P.encode_guild_member_info(
            m["guild_id"], m["char_id"], m["name"],
            vip=0, profession=prof, level=level,
            contribute=m["contribute"] if "contribute" in m.keys() else 0,
            state=1 if online else 0, job=m["job"],
            comb_value=power,
            all_contribute=(m["all_contribute"] if "all_contribute" in m.keys()
                            else 0),
            battle=0)

    def _guild_blob(self, g, job: int = 3) -> bytes:
        """REAL SprotoType.guild_info with all 22 fields; `job` is the
        requesting player's Guild_JOB (playerJob field 19)."""
        db = self.server.db
        members = db.list_guild_members(g["id"])
        chief = next((m for m in members if m["job"] == 0), None)
        vice = sum(1 for m in members if m["job"] == self._G_JOB_VICE)
        elder = sum(1 for m in members if m["job"] == self._G_JOB_ELDER)
        applies = len(db.list_guild_requests(g["id"]))
        level = g["level"]
        return P.encode_guild_info(
            g["id"], g["name"],
            chief["name"] if chief else g["leader"],
            chief["char_id"] if chief else 0,
            exp=g["exp"], skill_point=0, level=level,
            member_num=len(members) + applies, combo=0,
            apply_num=applies, apply_max=20,
            max_player=GD.guild_max_player(level),
            notice=g["notice"],
            is_need_appro=bool(g["is_need_appro"]),
            state=0, job=job, vice_num=vice, elder_num=elder,
            icon=g["icon"] if "icon" in g.keys() else 0)

    def _require_guild(self, s: Session):
        row = self._require_char(s)
        if row is None:
            return None, None
        g = self.server.db.get_guild_by_member(row["id"])
        return row, g

    def _push_guild_info(self, s: Session, g, job: int, row=None) -> None:
        """Push ret_guild_req_info(563) exactly as the client's ret handler
        expects: guild_info + donate_records + all_contribute + exist +
        contribute. `row` may be a characters row (has `id`) or a
        guild_members row (has `char_id`)."""
        db = self.server.db
        char_id = None
        if row is not None:
            char_id = row["id"] if "id" in row.keys() else row["char_id"]
        me = db.get_guild_member(g["id"], char_id) if char_id else None
        used = db.guild_donate_counts(g["id"])
        records = [
            P.encode_donate_record(
                str(dr["ID"]),
                max(0, int(dr.get("DonateCount") or 1)
                    - used.get(str(dr["ID"]), 0)))
            for dr in GD.guild_donate_rows()
        ]
        s.push(P.RET_GUILD_REQ_INFO, {
            0: self._guild_blob(g, job),
            1: sproto.encode_object_array(records),
            2: g["all_contribute"],
            3: True,
            4: me["contribute"] if me else 0,
        })

    async def h_guild_create(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        if db.get_guild_by_member(row["id"]) is not None:
            s.respond(msg, {0: 2})   # already in a guild
            return
        name = msg.body.get(0, "")
        icon = msg.body.get(1, 0)
        notice = msg.body.get(2, "")
        g = db.create_guild(name, row["name"], icon=icon, notice=notice)
        if g is None:
            s.respond(msg, {0: 3})   # name taken
            return
        db.add_guild_member(g["id"], row["id"], row["name"], job=0)
        db.add_guild_log(g["id"], "%s founded the guild" % row["name"])
        # ret_guild_create(567) {guild_info, state, donate_records}
        s.push(P.RET_GUILD_CREATE, {0: self._guild_blob(g, 0), 1: 0})

    async def h_guild_join(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        if db.get_guild_by_member(row["id"]) is not None:
            s.respond(msg, {0: 2})
            return
        guild_id = msg.body.get(0)
        g = db.get_guild(guild_id)
        if g is None:
            s.respond(msg, {0: 3})
            return
        if db.guild_member_count(guild_id) >= GD.guild_max_player(g["level"]):
            s.respond(msg, {0: 4})   # guild full
            return
        # approval-needed guilds admit the player as a Candidate (job 4);
        # open guilds make them a Member (job 3) right away.
        job = (self._G_JOB_CANDIDATE if g["is_need_appro"]
               else self._G_JOB_MEMBER)
        db.add_guild_member(guild_id, row["id"], row["name"], job=job)
        db.add_guild_log(guild_id, "%s joined the guild" % row["name"])
        # ret_guild_join(566) {guildId}
        s.push(P.RET_GUILD_JOIN, {0: guild_id})
        me = db.get_guild_member(guild_id, row["id"])
        self._push_guild_info(s, db.get_guild(guild_id), me["job"], row)
        # notify online leaders of the new (candidate) member so their UI shows
        # a pending application / new member. The push body is the FULL
        # guild_member_info object of the newcomer (client's
        # sync_guild_new_member handler calls AddNewMember(
        # request.guild_member_info)); a bare name string in field 0 would be
        # read as an object and desync the recipient.
        for m in db.list_guild_members(guild_id):
            if m["char_id"] == row["id"]:
                continue
            other = self.server.world.get_player_anywhere(m["char_id"])
            if other is not None:
                other.conn.push(P.SYNC_GUILD_NEW_MEMBER,
                                {0: self._guild_member_blob(me, True)})

    async def h_guild_leave(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        if g is None:
            s.respond(msg, {0: 2})
            return
        db.remove_guild_member(g["id"], row["id"])
        db.add_guild_log(g["id"], "%s left the guild" % row["name"])
        # ret_guild_leave(565) {guildId, dismissTime}
        s.push(P.RET_GUILD_LEAVE, {0: g["id"], 1: 0})

    async def h_guild_kick(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] not in (0, 1):
            s.respond(msg, {0: 2})   # no permission
            return
        # target is a characterId on the wire (SprotoType.guild_kick)
        target_id = self._int(msg.body.get(0))
        target = None
        for m in db.list_guild_members(g["id"]):
            if m["char_id"] == target_id:
                target = m
        if target is None or target["job"] == 0:
            s.respond(msg, {0: 3})
            return
        db.remove_guild_member(g["id"], target["char_id"])
        db.add_guild_log(g["id"], "%s kicked %s" %
                         (row["name"], target["name"]))
        # ret_guild_kick(590) {characterId, state}
        s.push(P.RET_GUILD_KICK, {0: target_id, 1: True})

    async def h_guild_job_change(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] != 0:
            s.respond(msg, {0: 2})   # leader only
            return
        # client sends the member characterId (SprotoType.guild_job_change)
        target_id = self._int(msg.body.get(0))
        job = msg.body.get(1, 2)
        for m in db.list_guild_members(g["id"]):
            if m["char_id"] == target_id:
                db.set_guild_job(g["id"], m["char_id"], job)
                # ret_guild_job_change(589) {characterId, job, state}
                s.push(P.RET_GUILD_JOB_CHANGE,
                       {0: target_id, 1: job, 2: True})
                return
        s.respond(msg, {0: 3})

    async def h_guild_req_list(self, s: Session, msg) -> None:
        """Guild LIST for players without a guild: ret_guild_req_list
        {guild_info map, applyGuildId list, curPage, maxPage, leave_time}."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        cur_page = max(1, int(msg.body.get(1, 1)))
        guilds = db.list_guilds()
        page_size = 20
        start = (cur_page - 1) * page_size
        page = guilds[start:start + page_size]
        applied = db.list_guild_ids_for_char(row["id"])
        blobs = [self._guild_blob(g) for g in page]
        max_page = max(1, -(-len(guilds) // page_size))
        # ret_guild_req_list(562) {guild_info map, applyGuildId, curPage,
        #                         maxPage, leave_time}
        s.push(P.RET_GUILD_REQ_LIST, {
            0: sproto.encode_object_array(blobs),
            1: sproto.encode_integer_array(applied),
            2: cur_page,
            3: max_page,
            4: 0,
        })

    async def h_guild_req_info(self, s: Session, msg) -> None:
        row, g = self._require_guild(s)
        if row is None:
            return
        if g is None:
            # Not in a guild. ret_guild_req_info(563) closes the client's wait
            # box: with guild_info absent and exist=false the ret handler
            # resets the player's guild and opens the guild list. Without it
            # the panel's wait box would stay up forever.
            s.push(P.RET_GUILD_REQ_INFO, {3: False})
            return
        db = self.server.db
        me = db.get_guild_member(g["id"], row["id"])
        job = me["job"] if me else self._G_JOB_MEMBER
        self._push_guild_info(s, g, job, row)

    async def h_guild_approve(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] not in (0, 1, 2):  # leader/vice/elder
            s.respond(msg, {0: 2})
            return
        # the client sends the candidate's characterId
        target_id = self._int(msg.body.get(0))
        approve = msg.body.get(1, 0)
        target = None
        for m in db.list_guild_members(g["id"]):
            if m["char_id"] == target_id and m["job"] == self._G_JOB_CANDIDATE:
                target = m
                break
        if target is None:
            # legacy path: approved from the requests table (pre-candidate DBs)
            for r in db.list_guild_requests(g["id"]):
                if r["char_id"] == target_id:
                    target = r
                    db.remove_guild_request(g["id"], target["char_id"])
                    break
        if target is None:
            s.respond(msg, {0: 3})
            return
        if approve:
            db.set_guild_job(g["id"], target["char_id"], self._G_JOB_MEMBER)
            db.add_guild_log(g["id"], "%s joined the guild" % target["name"])
        else:
            db.remove_guild_member(g["id"], target["char_id"])
            db.add_guild_log(g["id"], "%s was rejected" % target["name"])
        s.respond(msg, {0: 0})
        s.push(P.RET_GUILD_APPROVE_RESVERVE, {
            0: target["char_id"], 1: approve, 2: bool(approve)})

    async def h_req_guild_notice(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        if g is None:
            self._ack(s, msg, 2)
            return
        if msg.body.get(0):
            db.set_guild_notice(g["id"], msg.body[0])
            db.add_guild_log(g["id"], "%s set the notice" % row["name"])
        me = db.get_guild_member(g["id"], row["id"])
        self._push_guild_info(s, db.get_guild(g["id"]),
                              me["job"] if me else self._G_JOB_MEMBER, row)
        self._ack(s, msg, 0)

    async def h_req_guild_member_info(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        members = db.list_guild_members(g["id"])
        blobs = [self._guild_member_blob(
                    m, self.server.world.get_player_anywhere(m["char_id"])
                    is not None)
                 for m in members]
        s.push(P.RET_GUILD_MEMBER_INFO,
               {0: sproto.encode_object_array(blobs)})
        s.respond(msg, {})

    async def h_req_seting_guild_appro(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] not in (0, 1):   # leader/vice only
            s.respond(msg, {0: 2})
            return
        db.set_guild_approval(g["id"], bool(msg.body.get(1)))
        s.respond(msg, {0: 0})

    async def h_req_open_guild_shop(self, s: Session, msg) -> None:
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        goods = [P.encode_shop_item(
                    item["goods_id"], item["item_id"],
                    economy.PRICE_TYPE_BY_CURRENCY.get(item["currency"], 3),
                    item["price"], limit=item.get("limit", 0))
                 for item in economy.GUILD_SHOP]
        # the client receives the catalog via the ret_open_guild_shop (582)
        # push handler; no response class is registered for req 171 itself.
        s.push(P.RET_OPEN_GUILD_SHOP,
               {0: 3, 1: sproto.encode_object_array(goods)})
        s.respond(msg, {})

    async def h_req_buy_guild_goods(self, s: Session, msg) -> None:
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {})
            return
        goods_id = self._int(msg.body.get(0))
        count = max(1, msg.body.get(1, 1))
        good = next((x for x in economy.GUILD_SHOP
                     if x["goods_id"] == goods_id), None)
        if good is None or "item_id" not in good:
            s.respond(msg, {})
            s.push(P.RET_BUY_GUILD_GOODS, {0: "", 1: count, 2: 0, 3: 0})
            return
        cost = good["price"] * count
        if db.get_currency(row["id"], good["currency"]) < cost:
            s.respond(msg, {})
            s.push(P.RET_BUY_GUILD_GOODS,
                   {0: str(good["item_id"]), 1: count, 2: cost, 3: 0})
            return
        db.add_currency(row["id"], good["currency"], -cost)
        if good["currency"] == economy.CURRENCY_CONTRIBUTE:
            db.add_guild_member_contribute(g["id"], row["id"], -cost)
        db.add_item(row["id"], good["item_id"], good["count"] * count)
        self._sync_backpack(s, row["id"])
        s.respond(msg, {})
        s.push(P.RET_BUY_GUILD_GOODS,
               {0: str(good["item_id"]), 1: count, 2: cost, 3: 0})

    async def h_guild_log(self, s: Session, msg) -> None:
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        # GuildLogUIRootLogic.GetLogs splits each entry on '^' and reads the
        # unix-seconds timestamp from array[Length-2] and the display text
        # from array[0], so an entry must be "<text>^<sec>^" (the trailing
        # caret gives it three parts; a bare "text" line renders nothing).
        rows = self.server.db.list_guild_log(g["id"])
        entries = ["%s^%d^" % (r["entry"], r["created_at"]) for r in rows]
        s.respond(msg, {})
        s.push(P.RET_GUILD_LOG, {0: sproto.encode_string_array(entries)})

    async def h_guild_donate(self, s: Session, msg) -> None:
        """guild_donate {id: GuildDonateData.ID}: spend the option's currency,
        gain guild contribution (money4, ItemData 1004) + guild exp. Result is
        pushed as ret_guild_donate {state, id, contribute, all_contribute,
        level, exp}."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            s.push(P.RET_GUILD_DONATE, {0: 1})
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] == self._G_JOB_CANDIDATE:
            s.respond(msg, {0: 1})
            s.push(P.RET_GUILD_DONATE, {0: 1})
            return
        donate_id = str(msg.body.get(0))
        opt = GD.guild_donate_by_id(donate_id)
        if not opt:
            s.respond(msg, {0: 2})
            s.push(P.RET_GUILD_DONATE, {0: 2})
            return
        max_day = max(1, int(opt.get("DonateCount") or 1))
        used = db.guild_donate_counts(g["id"]).get(donate_id, 0)
        if used >= max_day:
            s.respond(msg, {0: 3})
            s.push(P.RET_GUILD_DONATE, {0: 3})
            return
        item_id = int(opt.get("ItemID") or 0)
        cost = int(opt.get("ItemCount") or 0)
        currency = GD.currency_item_currency(item_id)
        if currency is None or db.get_currency(row["id"], currency) < cost:
            s.respond(msg, {0: 4})
            s.push(P.RET_GUILD_DONATE, {0: 4})
            return
        contribute = int(opt.get("Contribute") or 0)
        gexp = int(opt.get("GuildExp") or 0)
        db.add_currency(row["id"], currency, -cost)
        new_contr = db.add_guild_member_contribute(
            g["id"], row["id"], contribute)
        db.add_currency(row["id"], economy.CURRENCY_CONTRIBUTE, contribute)
        db.add_guild_member_all_contribute(g["id"], row["id"], contribute)
        all_contr = db.add_guild_all_contribute(g["id"], contribute)
        new_exp = db.add_guild_exp(g["id"], gexp)
        level = GD.guild_level_for_exp(new_exp)
        db.set_guild_level(g["id"], level)
        db.use_guild_donate(g["id"], donate_id)
        db.add_guild_log(g["id"], "%s donated option %s (guild exp +%d)"
                         % (row["name"], donate_id, gexp))
        s.respond(msg, {0: 0})
        s.push(P.RET_GUILD_DONATE, {
            0: 0, 1: donate_id, 2: new_contr,
            3: all_contr, 4: level, 5: new_exp,
        })
        # refresh the guild infos of other online members (exp/level moved)
        g2 = db.get_guild(g["id"])
        for m in db.list_guild_members(g["id"]):
            if m["char_id"] == row["id"]:
                continue
            other = self.server.world.get_player_anywhere(m["char_id"])
            if other is not None:
                self._push_guild_info(other.conn, g2, m["job"], m)

    async def h_req_guild_skill(self, s: Session, msg) -> None:
        """req_guild_skill {}: pushes ret_req_guild_skill {0: map<guild_skill>}
        — every skill type with its current guild level (GuildSkillRootLogic
        renders the list from the map values)."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        blobs = [P.encode_guild_skill(t, db.get_guild_skill(g["id"], t))
                 for t in GD.guild_skill_types()]
        s.push(P.RET_REQ_GUILD_SKILL,
               {0: sproto.encode_object_array(blobs)})
        s.respond(msg, {})

    async def h_guild_skill_level(self, s: Session, msg) -> None:
        """guild_skill_level {guildSkillType}: spend SkillCost CASH +
        SKILLCost CONTRIBUTION to raise the skill by one level (capped at the
        guild level). Push ret_guild_skill_level {state, type, contribute,
        level}; the session response is a plain ack."""
        def fail(state: int) -> None:
            s.respond(msg, {0: state})
            s.push(P.RET_GUILD_SKILL_LEVEL,
                   {0: state, 1: skill_type, 2: 0, 3: cur})
        db = self.server.db
        row, g = self._require_guild(s)
        skill_type = self._int(msg.body.get(0))
        cur = db.get_guild_skill(g["id"], skill_type) if g else 0
        if row is None or g is None:
            fail(1)
            return
        me = db.get_guild_member(g["id"], row["id"])
        if me is None or me["job"] == self._G_JOB_CANDIDATE:
            fail(1)
            return
        nxt = GD.guild_skill_by_type_level(skill_type, cur + 1)
        if not nxt:
            fail(2)
            return
        # skill level can never exceed the guild level (client blocks this)
        if g["level"] < cur + 1:
            fail(3)
            return
        if g["level"] < int(nxt.get("LevelLimit") or 0):
            fail(3)
            return
        cost = int(nxt.get("SkillCost") or 0)
        if db.get_currency(row["id"], economy.CURRENCY_CASH) < cost \
                or db.get_currency(row["id"], economy.CURRENCY_CONTRIBUTE) \
                < cost:
            fail(4)
            return
        db.add_currency(row["id"], economy.CURRENCY_CASH, -cost)
        db.add_currency(row["id"], economy.CURRENCY_CONTRIBUTE, -cost)
        db.add_guild_member_contribute(g["id"], row["id"], -cost)
        db.set_guild_skill(g["id"], skill_type, cur + 1)
        db.add_guild_log(g["id"], "%s upgraded guild skill %d to Lv.%d"
                         % (row["name"], skill_type, cur + 1))
        s.respond(msg, {})
        s.push(P.RET_GUILD_SKILL_LEVEL,
               {0: 0, 1: skill_type,
                2: db.get_currency(row["id"], economy.CURRENCY_CONTRIBUTE),
                3: cur + 1})

    async def h_req_guild_star(self, s: Session, msg) -> None:
        """req_guild_star {}: pushes ret_guild_star {0: map<guild_star>} — the
        full star chart with this guild's activation state per star."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        states = db.get_guild_star_states(g["id"])
        blobs = [P.encode_guild_star(r["ID"], states.get(r["ID"], 0))
                 for r in GD.guild_star_rows()]
        s.push(P.RET_GUILD_STAR, {0: sproto.encode_object_array(blobs)})
        s.respond(msg, {})

    async def h_update_guild_star(self, s: Session, msg) -> None:
        """update_guild_star {ID}: activate the star (spend the row's
        CostID1/CostID2 from the member's personal currencies). Stars must be
        activated in chart order (the client's GuildStarRootLogic only offers
        the first inactive star). Push ret_update_guild_star with the new
        chart."""
        db = self.server.db
        row, g = self._require_guild(s)
        star_id = str(msg.body.get(0) or "")

        def fail(state: int) -> None:
            # ret_update_guild_star has NO state field: tag 0 is the whole
            # star map, so a failure push must be empty or the client would
            # read the state int as a map length and desync.
            s.respond(msg, {0: state})
            s.push(P.RET_UPDATE_GUILD_STAR, {})

        if row is None or g is None:
            fail(1)
            return
        info = GD.guild_star_by_id(star_id)
        if not info:
            fail(2)
            return
        states = db.get_guild_star_states(g["id"])
        if states.get(star_id, 0):
            fail(3)
            return
        # the client only offers the FIRST inactive star (chart order), so a
        # star whose predecessor is still locked is invalid here
        first_open = next((r["ID"] for r in GD.guild_star_rows()
                           if not states.get(r["ID"], 0)), None)
        if first_open is None or str(first_open) != star_id:
            fail(4)
            return
        if g["level"] < int(info.get("UnlockLevel") or 0):
            fail(5)
            return
        costs = []
        for col, currency in ((("CostID1", "Cost1"), economy.CURRENCY_CONTRIBUTE),
                              (("CostID2", "Cost2"), economy.CURRENCY_CASH)):
            id_col, cost_col = col
            if not info.get(id_col):
                continue
            cost = int(info.get(cost_col) or 0)
            if db.get_currency(row["id"], currency) < cost:
                fail(6)
                return
            costs.append((currency, cost))
        for currency, cost in costs:
            db.add_currency(row["id"], currency, -cost)
        db.set_guild_star_state(g["id"], star_id, 1)
        states[star_id] = 1
        db.add_guild_log(g["id"], "%s unlocked guild star %s"
                         % (row["name"], star_id))
        g2 = db.get_guild(g["id"])
        for m in db.list_guild_members(g["id"]):
            if m["char_id"] == row["id"]:
                continue
            other = self.server.world.get_player_anywhere(m["char_id"])
            if other is not None:
                self._push_guild_info(other.conn, g2, m["job"], m)
        s.respond(msg, {})
        blobs = [P.encode_guild_star(r["ID"], states.get(r["ID"], 0))
                 for r in GD.guild_star_rows()]
        s.push(P.RET_UPDATE_GUILD_STAR,
               {0: sproto.encode_object_array(blobs)})

    async def h_guild_invite(self, s: Session, msg) -> None:
        """guild_invite {id}: any guild member invites an online player to
        join. The server pushes guild_invite_accept(639) {name, guildId,
        guildName} to the target, who accepts by sending guild_join."""
        db = self.server.db
        row, g = self._require_guild(s)
        if row is None or g is None:
            s.respond(msg, {0: 1})
            return
        target_id = self._int(msg.body.get(0))
        target = db.get_character(target_id) if target_id else None
        if target is None:
            s.respond(msg, {0: 2})
            return
        if db.get_guild_by_member(target["id"]) is not None:
            s.respond(msg, {0: 3})
            return
        g_row = db.get_guild(g["id"])
        s.respond(msg, {0: 0})
        other = self.server.world.get_player_anywhere(target["id"])
        if other is not None:
            other.conn.push(P.GUILD_INVITE_ACCEPT, {
                0: row["name"], 1: g_row["id"], 2: g_row["name"]})

    async def h_search_guild(self, s: Session, msg) -> None:
        db = self.server.db
        pattern = msg.body.get(0, "")
        guild_id = self._int(msg.body.get(1))
        if guild_id:
            guilds = [db.get_guild(guild_id)]
        elif pattern:
            guilds = db.search_guilds(pattern)
        else:
            guilds = []
        g = (guilds or [None])[0]
        if g is None:
            # ret_search_guild(586) {guild, rank}
            s.push(P.RET_SEARCH_GUILD, {1: 0})
            return
        rank = 1 + next((i for i, x in enumerate(db.list_guilds())
                         if x["id"] == g["id"]), 0)
        s.push(P.RET_SEARCH_GUILD, {0: self._guild_blob(g), 1: rank})

    # ------------------------------------------------------------------
    # friends
    # ------------------------------------------------------------------
    def _find_character_by_name(self, name: str):
        # simple lookup used by friends/mail; fine at revival scale
        return self.server.db._conn.execute(
            "SELECT * FROM characters WHERE name = ?", (name,)
        ).fetchone()

    def _friend_entry_from_row(self, row: dict, friend_type: int = 0,
                               online: bool = None, friend_score: int = 0,
                               time_info: int = 0) -> bytes:
        """Full friend_info blob (all SprotoType.friend_info fields) for a
        character row, mirroring the chat sender payload."""
        db = self.server.db
        equip = db.list_equipped_quality(row["id"])
        attr_map = db.list_item_attrs(row["id"])
        power, _ = W.compute_power(row["level"], equip,
                                   profession=row["profession"],
                                   attrs=attr_map,
                                   refine=db.get_refine_levels(row["id"]))
        guild = db.get_guild_by_member(row["id"])
        if online is None:
            online = self.server.world.get_player_anywhere(
                row["id"]) is not None
        if friend_type == 6:
            # ENEMY wire shape: the client's AddFriend/FilterEnemy SWAPS
            # friendId<->timeInfo for friendType 6, so timeInfo must carry the
            # enemy's id and friendId the stored time_info (which lands in the
            # entry's timeInfo slot after the swap).
            return P.encode_friend_entry(
                row["id"], row["name"], row["level"], online=online,
                profession=row["profession"], comb_value=power,
                friend_type=6,
                guild_id=guild["id"] if guild else 0,
                guild_name=guild["name"] if guild else "",
                friend_score=friend_score, time_info=row["id"],
                friend_id=time_info)
        return P.encode_friend_entry(
            row["id"], row["name"], row["level"], online=online,
            profession=row["profession"], comb_value=power,
            friend_type=friend_type,
            guild_id=guild["id"] if guild else 0,
            guild_name=guild["name"] if guild else "",
            friend_score=friend_score, time_info=time_info)

    async def h_add_friend(self, s: Session, msg) -> None:
        """add_friend {characterId(0), type(1)} — optimistic friend add.

        The friendship is created immediately and the requester gets a
        confirmed friend entry (friendType 3). The target receives a
        notice_add_friend push marked friendType 2 (APPLIED), which lands in
        the client's apply queue; approving there (approve_resverve_friend)
        keeps the friendship, refusing removes it and pushes be_deleted_friend
        back to the requester.
        """
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        target_id = self._int(msg.body.get(0))
        target = db.get_character(target_id) if target_id else None
        if target is None or target["id"] == row["id"]:
            return
        req_type = self._int(msg.body.get(1), 0)
        if req_type == 1:
            # add ENEMY (popup "Add Enemy" / rebirth "Add Foe")
            when = int(time.time())
            db.add_enemy(row["id"], target["id"],
                         friend_score=0, time_info=when)
            s.push(P.RET_ADD_FRIEND,
                   {0: self._friend_entry_from_row(target, 6,
                                                   time_info=when)})
            return
        db.add_friend(row["id"], target["id"], status=1)   # requester's view: confirmed
        db.add_friend(target["id"], row["id"], status=0)  # target's view: pending
        # The client has no SetResponse for add_friend: the "reply" is a
        # ret_add_friend PUSH (533) to the requester (NetReceiver routes it).
        s.push(P.RET_ADD_FRIEND, {0: self._friend_entry_from_row(target, 3)})
        self._push_to_char(target["id"], P.NOTICE_ADD_FRIEND,
                           {0: self._friend_entry_from_row(row, 2)})

    async def h_del_friend(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        target_id = self._int(msg.body.get(0))
        req_type = self._int(msg.body.get(1), 0)
        if req_type == 1:
            # delete ENEMY (one-way; no notice to the target)
            if db.remove_enemy(row["id"], target_id):
                s.push(P.RET_DEL_FRIEND, {0: target_id})
            return
        target = db.get_character(target_id) if target_id else None
        if target is None:
            return
        db.remove_friend(row["id"], target["id"])
        db.remove_friend(target["id"], row["id"])
        # No SetResponse for del_friend: the confirmation is pushed as
        # ret_del_friend (535) to the requester (carrying the REMOVED friend's
        # id so the client's RemoveFriend drops them from the list) and
        # be_deleted_friend (537) to the target.
        s.push(P.RET_DEL_FRIEND, {0: target["id"]})
        self._push_to_char(target["id"], P.BE_DELETED_FRIEND, {0: row["id"]})

    async def h_approve_resverve_friend(self, s: Session, msg) -> None:
        """approve_resverve_friend {characterId(0), isAgree(1)} — the target
        of a friend request confirms (keeps the optimistic friendship) or
        refuses (removes it). No client response class; the confirmation is
        delivered as syn_friend_info pushes to both sides and the refusal as
        a be_deleted_friend push to the requester."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        requester_id = self._int(msg.body.get(0))
        agree = self._int(msg.body.get(1), 0)
        requester = db.get_character(requester_id) if requester_id else None
        if requester is None or requester["id"] == row["id"]:
            return
        if agree:
            db.add_friend(row["id"], requester["id"], status=1)
            db.add_friend(requester["id"], row["id"], status=1)
            self._push_to_char(row["id"], P.SYN_FRIEND_INFO,
                               {0: self._friend_entry_from_row(requester, 3)})
            self._push_to_char(requester["id"], P.SYN_FRIEND_INFO,
                               {0: self._friend_entry_from_row(row, 3)})
        else:
            db.remove_friend(row["id"], requester["id"])
            db.remove_friend(requester["id"], row["id"])
            self._push_to_char(requester["id"], P.BE_DELETED_FRIEND,
                               {0: row["id"]})

    async def h_request_update_friend_useinfo(self, s: Session, msg) -> None:
        """request_update_friend_useinfo {characterId(0), type(1)} — full
        friend list (type 0) or enemy list (type 1); ret_ carries it as a
        map<long, friend_info> keyed by friendId. A positive characterId
        scopes the reply to that one friend (per-player refresh)."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        req_type = self._int(msg.body.get(1), 0)
        if req_type == 1:
            entries = [self._friend_entry_from_row(
                db.get_character(e["enemy_id"]), 6,
                friend_score=e["friend_score"], time_info=e["time_info"])
                for e in db.list_enemies(row["id"])]
        else:
            # field 0 (characterId) is the requester's OWN id (TeamInvite) or
            # 0 (Social tab) — never a friend filter. Return the full list;
            # pending applies (status 0) are friendType 2 so FilterFriend drops
            # them into the client's ApplyFriendDic instead of the friend list.
            entries = [self._friend_entry_from_row(
                db.get_character(f["friend_id"]), 3 if f["status"] else 2)
                for f in db.list_friends(row["id"])]
            entries = [e for e in entries if e is not None]
        # Pushed (no client SetResponse on 126); ret_request_update_friend_
        # useinfo (534) closes the client's wait box and refreshes the lists.
        s.push(P.RET_REQUEST_UPDATE_FRIEND_USEINFO,
               {0: P._enc.encode_object_array(entries), 1: req_type})

    async def h_req_random_online_character_list(self, s: Session, msg) -> None:
        """req_random_online_character_list — online players to add as
        friends (friendType 0, keyed by characterId). Online strangers are
        preferred; existing friends and the requester are excluded."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        friend_ids = {f["friend_id"] for f in db.list_friends(row["id"])}
        rows = db.list_all_characters()
        online = [c for c in rows if self.server.world.get_player_anywhere(
            c["id"]) is not None]
        online.sort(key=lambda c: c["level"], reverse=True)
        picks = [c for c in online
                 if c["id"] != row["id"] and c["id"] not in friend_ids][:6]
        if len(picks) < 6:
            others = [c for c in rows
                      if c["id"] != row["id"] and c["id"] not in friend_ids
                      and c not in picks][:6 - len(picks)]
            picks += others
        s.push(P.RET_RANDOM_ONLINE_CHARACTER_LIST,
               {0: P._enc.encode_object_array(
                   [self._friend_entry_from_row(c, 0) for c in picks])})

    async def h_search_online_character_by_name(self, s: Session, msg) -> None:
        """search_online_character_by_name {name(0)} — find a character to
        add. One entry (or an empty list, which shows the client's
        'not found' notify)."""
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        name = str(msg.body.get(0, "") or "").strip()
        target = db.get_character_by_name(name) if name else None
        entries = []
        if target is not None and target["id"] != row["id"]:
            entries = [self._friend_entry_from_row(target, 0)]
        s.push(P.RET_SEARCH_ONLINE_CHARACTER_BY_NAME,
               {0: P._enc.encode_object_array(entries)})

    async def h_ask_character_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        # client sends the characterId (SprotoType.ask_character_info)
        target_id = self._int(msg.body.get(0))
        target = self.server.db.get_character(target_id) if target_id else None
        if target is None:
            s.respond(msg, {0: 2})
            return
        db = self.server.db
        equip = db.list_equipped_quality(target["id"])
        attrs = db.list_item_attrs(target["id"])
        power, _ = W.compute_power(target["level"], equip,
                                   profession=target["profession"],
                                   attrs=attrs,
                                   refine=db.get_refine_levels(target["id"]))
        s.respond(msg, {0: W.encode_character_look(
            target["id"], target["name"], int(target["profession"]),
            int(target["level"]), comb_value=power,
            equip=equip, equip_attrs=attrs,
            refine=db.get_refine_levels(target["id"]),
            skills=db.list_skills(target["id"]))})

    async def h_sync_friend_info(self, s: Session, msg) -> None:
        await self._push_friend_info(s)

    async def _push_friend_info(self, s: Session) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            return
        # The client's syn_friend_info handler (UpdateFriendInfo) adds ONE friend per
        # push straight into the friend dic, so ONLY confirmed friends go over
        # 538. Pending applies (status 0) ride notice_add_friend (536) instead,
        # whose handler (AddApplyFriend) drops them into the apply dic.
        for f in db.list_friends(row["id"]):
            fr = db.get_character(f["friend_id"])
            if fr is None:
                continue
            if f["status"]:
                s.push(P.SYN_FRIEND_INFO, {0: self._friend_entry_from_row(fr, 3)})
            else:
                s.push(P.NOTICE_ADD_FRIEND,
                       {0: self._friend_entry_from_row(fr, 2)})

    # ------------------------------------------------------------------
    # mail
    # ------------------------------------------------------------------
    async def h_send_mail(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        # client sends the recipient's characterId (0) and the message (1);
        # a second content field is a server-side extension for tests.
        to_id = self._int(msg.body.get(0))
        body = msg.body.get(1, "") if msg.body.get(2) is None \
            else msg.body.get(2, "")
        title = "" if msg.body.get(2) is None else msg.body.get(1, "")
        target = self.server.db.get_character(to_id) if to_id else None
        if target is None:
            s.respond(msg, {0: 2})
            return
        mail_id = db.send_mail(target["id"], row["name"], title, body)
        s.respond(msg, {0: 0})
        # Deliver to an online recipient with the REAL mail_update.request
        # layout (FriendInfo.UpdateMailData), pushed FLAT (field 0 is mailId,
        # not an object wrapper — a wrapped blob desyncs the client's
        # mail_update.request read_map).
        other = self.server.world.get_player_anywhere(target["id"])
        if other is not None:
            created = db.get_mail(target["id"], mail_id)["created_at"]
            other.conn.push_raw(P.MAIL_UPDATE, P.encode_mail_update(
                mail_id, 5, title, created, target["id"], 0, body,
                0, created))

    async def h_mail_operation(self, s: Session, msg) -> None:
        # MailUIRootLogic op codes: 0 read, 1 delete, 2 collect (get item),
        # 3 collect all, 4 delete all. The client applies the operation to
        # its LOCAL list immediately (fire-and-forget), so the server must
        # persist the same effect for when the box reloads from the offline
        # push. (The `{0:0}` reply is dropped by the v235 client which has
        # no response class for 123, but keeping it avoids a harness hang.)
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        op = msg.body.get(1, 0)
        if op == 2 or op == 3:
            if op == 2:
                mail = db.get_mail(row["id"], msg.body.get(0))
                if mail is None:
                    s.respond(msg, {0: 2})
                    return
                mails = [mail]
            else:
                mails = [m for m in db.list_mails(row["id"])
                         if not m["collected"]]
            for m in mails:
                if m["gold"]:
                    db.add_currency(row["id"], economy.CURRENCY_GOLD,
                                    m["gold"])
                if m["diamond"]:
                    db.add_currency(row["id"], economy.CURRENCY_DIAMOND,
                                    m["diamond"])
                db.set_mail_collected(m["id"])
        elif op == 1:
            db.delete_mail(row["id"], msg.body.get(0))
        elif op == 4:
            db.delete_all_mails(row["id"])
        elif op == 0:
            # Persist the read flag so a relogin's mail_update re-delivery
            # keeps the message marked read (readTime + mailState > 0).
            db.mark_mail_read(row["id"], msg.body.get(0))
        s.respond(msg, {0: 0})

    async def h_send_mail_box(self, s: Session, msg) -> None:
        # send_mail_box(284) is the GM feedback form (ReportRootUILogic:
        # email/subject/context); the client closes the panel and shows a
        # notice immediately after sending (fire-and-forget). Persist the
        # report.
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        db.record_feedback(row["name"], msg.body.get(0, ""),
                           msg.body.get(1, ""), msg.body.get(2, ""))
        # fire-and-forget feedback form: reply through send_mail_box.request
        # (field 0 is a STRING) — the real MailUIRootLogic mailbox never reads
        # this reply, incoming mail rides mail_update(531) pushes instead.
        s.respond(msg, {0: ""})

    # ------------------------------------------------------------------
    # daily missions / sign-in
    # ------------------------------------------------------------------
    async def h_request_daily_mission(self, s: Session, msg) -> None:
        # request_daily_mission(121) is fired in GameManager.SendServerRefreshInfo
        # with an EMPTY body and has NO client response class. MissionManager
        # only learns a daily mission from a send_daily_mission(530) PUSH
        # (AcceptMissionSucess reads request.mission), so echo an ownmission
        # push per daily mission or the panel stays empty. State on the wire
        # follows MISSION_STATE: 1 = ACCEPTED (active), 2 = COMPLETE.
        row = self._require_char(s)
        if row is None:
            return
        self._push_daily_missions(s, row["id"])

    def _daily_mission_key(self, mid: int) -> str:
        """Day-scoped progress keys so missions reset on the daily roll."""
        return "daily_mission_%d_%s" % (mid, economy.day_key())

    def _push_daily_missions(self, s: Session, char_id: int,
                             level: int = None) -> None:
        """Push the character's REAL daily board via send_daily_mission(530).

        The board is band-matched from the real DailyMissionData table
        (economy.daily_mission_ids_for_level) — the client only learns each
        daily from a send_daily_mission push (AcceptMissionSucess reads
        request.mission), so every board row the panel shows must be pushed.
        """
        db = self.server.db
        if level is None:
            crow = db.get_character(char_id)
            level = int(crow["level"]) if crow else 1
        for mid in economy.daily_mission_ids_for_level(level):
            state = int(db.get_progress(char_id,
                                        self._daily_mission_key(mid)) or 0)
            if state >= 3:
                continue              # already claimed today
            prog = int(db.get_progress(
                char_id, self._daily_mission_key(mid) + "_prog"))
            wire_state = 2 if state >= 2 else 1
            s.push(P.SEND_DAILY_MISSION, {
                0: P.encode_ownmission(str(mid), wire_state, 0,
                                       [prog, 0, 0, 0])})

    def _check_daily_mission_map(self, s: Session, char_id: int,
                                 map_id) -> None:
        """Bump daily missions whose MissionData row targets `map_id`.

        The "visit local residents" dailies resolve to kill targets (NPC
        4003 etc.) and advance via _bump_kill_missions; map-targeted rows
        (if any) bump here instead.
        """
        crow = self.server.db.get_character(char_id)
        level = int(crow["level"]) if crow else 1
        for mid in economy.daily_mission_ids_for_level(level):
            mrow = economy.mission_row(mid)
            if mrow is None:
                continue
            if str(mrow.get("TargetMapId") or "") != str(map_id):
                continue
            self._bump_daily_mission(s, char_id, mid)

    def _bump_daily_mission(self, s: Session, char_id: int, mid: int,
                            amount: int = 1) -> None:
        """Advance a daily mission's progress; complete + reward when done.

        The client learns progress from the set_mission_param(524) push
        (MissionManager.SetMissionParam) and completion from
        set_mission_state(523) (missionstate COMPLETE) + the
        grant_daily_mission_reward(612) reward toast.
        """
        db = self.server.db
        state = int(db.get_progress(char_id, self._daily_mission_key(mid)) or 0)
        if state >= 2:
            return
        mdef = economy.mission_def(mid)
        if not mdef:
            return
        key = self._daily_mission_key(mid) + "_prog"
        prog = int(db.get_progress(char_id, key)) + amount
        db.set_progress(char_id, key, prog)
        s.push(P.SET_MISSION_PARAM, {0: str(mid), 1: 1, 2: prog})
        if prog >= int(mdef["count"]):
            self._complete_daily_mission(s, char_id, mid)

    def _complete_daily_mission(self, s: Session, char_id: int,
                                mid: int) -> None:
        """Flip a finished daily mission to MISSION_STATE.COMPLETE (2).

        No reward here: the v235 client auto-claims Class-0 missions on
        COMPLETE (MissionManager.SetMissionState -> complete_mission), so the
        payout happens in h_complete_mission via grant_daily_mission_reward.
        """
        mdef = economy.mission_def(mid)
        if not mdef:
            return
        db = self.server.db
        state = int(db.get_progress(char_id, self._daily_mission_key(mid)) or 0)
        if state >= 2:
            return
        db.set_progress(char_id, self._daily_mission_key(mid), 2)
        s.push(P.SET_MISSION_STATE, {0: str(mid), 1: 2})
        self._push_daily_missions(s, char_id)
        log.info("char %s daily mission %s complete (awaiting claim)",
                 char_id, mid)

    def _claim_daily_mission(self, s: Session, char_id: int,
                             mid: int) -> None:
        """Pay a completed daily mission when the client sends complete_mission.

        The rewards ride grant_daily_mission_reward(612) (MissionPass UI,
        `grant_daily_mission_reward_handler`): field 0 = the normal tier
        (_show_rhdh, AdaptData-resolved for the char's level) and field 1 =
        the premium tier (_show_rhqh) — the panel's two reward tabs, both
        granted. State 3 = claimed for the day.
        """
        db = self.server.db
        key = self._daily_mission_key(mid)
        state = int(db.get_progress(char_id, key) or 0)
        mdef = economy.mission_def(mid)
        if state != 2 or mdef is None:
            s.push(P.RET_COMPLETE_MISSION, {0: str(mid), 1: 3})
            return
        db.set_progress(char_id, key, 3)          # 3 = claimed today
        s.push(P.RET_COMPLETE_MISSION, {0: str(mid), 1: 0})
        crow = db.get_character(char_id)
        level = int(crow["level"]) if crow else 1
        items = economy.daily_reward_items(level, 0)
        items2 = economy.daily_reward_items(level, 1)
        # every payout id must be a REAL ItemData row (the client crashes on
        # an unknown item id when RewardItem.UpdateItem reads it); the SRD
        # rows behind _show_rhdh/_show_rhqh are audited real, but guard the
        # boundary in case the level has no AdaptData row.
        self._grant_reward_items(char_id, items + items2)
        body = {}
        if items:
            body[0] = P.encode_reward_item_list(items)
        if items2:
            body[1] = P.encode_reward_item_list(items2)
        if body:
            s.push(P.GRANT_DAILY_MISSION_REWARD, body)
        self._sync_backpack(s, char_id)
        log.info("char %s claimed daily mission %s (rewards %r/%r)",
                 char_id, mid, items, items2)

    def _day_index(self) -> int:
        return int(time.time()) // 86400

    # -- online missions (scuffle pane, Class-7 kill missions) ---------------
    # The scuffle copy scene 1201 exposes ONE daily "online mission" through
    # its copyscene_info.str (an OnlineMissionData id) + state. The panel
    # (NewActivityInfoRootLogic.UpdateScuffleInfo) Accept/GiveUp/Refresh
    # buttons map to accept_mission{onlineId} / abandon_mission /
    # refresh_online_misison(309). Server-side state:
    #   0 idle (accept button) -> 1 accepted -> 2 complete (reward claimed
    #                             via complete_mission; Class 7 auto-claims).
    # refresh re-rolls the mission (cost = HangupMissionCost GOLD/ingots).

    def _online_mission_key(self, char_id: int, suffix: str = "") -> str:
        return "online_mission_%s%s" % (economy.day_key(), suffix)

    def _online_mission_state(self, s: Session, char_id: int):
        """Roll today's online mission if missing; return its wire state."""
        db = self.server.db
        key = self._online_mission_key(char_id)
        oid = db.get_progress(char_id, key)
        if not oid:
            level = db.get_level(char_id)
            oid = economy.roll_online_mission(level)
            if not oid:
                return None
            db.set_progress(char_id, key, int(oid))
        om = economy.ONLINE_MISSIONS.get(str(oid))
        if om is None:
            return None
        state = int(db.get_progress(char_id, key + "_state") or 0)
        return {"online_id": str(oid), "mission_id": om["mission_id"],
                "star": om["star"], "state": state}

    def _online_mission_reward(self, char_id: int) -> list:
        """Reward list for the active online mission (ShowRewardData)."""
        om = self._online_mission_state(None, char_id)
        if not om:
            return []
        sr = economy._show_reward(
            economy.ONLINE_MISSIONS[om["online_id"]]["show_reward"]) or {}
        items = list(sr.get("items", {}).items())
        return [(i, c) for i, c in items if int(c or 0) > 0]

    async def h_refresh_online_misison(self, s: Session, msg) -> None:
        """refresh_online_misison(309) — re-roll the daily online mission.

        The client fires this after locally checking HangupMissionCost GOLD
        (ingots). There is no response class: the panel refreshes from the
        sync_copyscenes_info push we emit with the new roll.
        """
        row = self._require_char(s)
        if row is None:
            return
        char_id = row["id"]
        db = self.server.db
        if db.get_currency(char_id, economy.CURRENCY_INGOT) < \
                economy.HANGUP_MISSION_COST:
            log.info("char %d online refresh denied (need %d ingots)",
                     char_id, economy.HANGUP_MISSION_COST)
            return
        db.add_currency(char_id, economy.CURRENCY_INGOT,
                        -economy.HANGUP_MISSION_COST)
        # drop today's roll + accepted mission so the next state is idle
        key = self._online_mission_key(char_id)
        old_oid = db.get_progress(char_id, key)
        db.set_progress(char_id, key, 0)
        db.set_progress(char_id, key + "_state", 0)
        if old_oid:
            om = economy.ONLINE_MISSIONS.get(str(old_oid), {})
            if om.get("mission_id") and \
                    db.get_mission(char_id, om["mission_id"]) is not None:
                db.finish_mission(char_id, om["mission_id"])
        self._online_mission_state(s, char_id)     # re-roll deterministically
        await self._push_copyscenes(s, char_id)
        self._sync_backpack(s, char_id)
        log.info("char %d refreshed online mission (ingots -%d)",
                 char_id, economy.HANGUP_MISSION_COST)

    async def _push_copyscenes(self, s: Session, char_id: int) -> None:
        blobs = await self._copyscenes_info_blobs(s, char_id)
        s.push(P.SYNC_COPYSCENES_INFO,
               {0: sproto.encode_object_array(blobs)})

    def _accept_online_mission(self, s: Session, char_id: int,
                               mission_id: int, online_id: str) -> bool:
        """Accept a Class-7 online mission; false when already in progress.

state 0 (idle) and state 2 (completed) both show the Accept button; those
missions are Repeat=1 so re-accepting restarts the same kill count."""
        om = self._online_mission_state(s, char_id)
        if om is None or om["online_id"] != str(online_id) or \
                om["state"] not in (0, 2):
            return False
        if not self.server.db.accept_mission(char_id, mission_id):
            return False
        db = self.server.db
        db.set_progress(char_id, self._online_mission_key(char_id) + "_state",
                        1)
        # v235 AcceptMissionSuccess(request.mission) copies parm into the
        # mission; CompleteMissionSuccess later reads parm[1] back as the
        # OnlineMissionData id for the MissionPass reward popup.
        s.push(P.RET_ACCEPT_MISSION, {
            0: str(mission_id), 1: 0, 2: 0,
            3: P.encode_ownmission(str(mission_id), 1, 0,
                                   [0, int(online_id), 0, 0])})
        self._sync_missions(s, char_id)
        return True

    def _abandon_online_mission(self, s: Session, char_id: int,
                                mission_id: int) -> bool:
        om = self._online_mission_state(s, char_id)
        if om is None or om["mission_id"] != mission_id or om["state"] != 1:
            return False
        self.server.db.finish_mission(char_id, mission_id)
        db = self.server.db
        db.set_progress(char_id, self._online_mission_key(char_id) + "_state",
                        0)
        s.push(P.RET_ABANDON_MISSION, {0: str(mission_id), 1: 0})
        self._sync_missions(s, char_id)
        return True

    def _bump_online_mission(self, s: Session, char_id: int, npc_data_id,
                             map_id) -> None:
        """Advance the accepted online mission when the target NPC dies."""
        om = self._online_mission_state(s, char_id)
        if om is None or om["state"] != 1:
            return
        if economy.online_mission_target(om["online_id"]) != str(npc_data_id):
            return
        mid = om["mission_id"]
        mrow = self.server.db.get_mission(char_id, mid)
        if mrow is None or mrow["state"] == 1:
            # state 1 = already complete (a further kill must not restart);
            # in-progress missions carry state 0.
            return
        target = economy.online_mission_require(om["online_id"])
        prog = min(mrow["progress"] + 1, target)
        self.server.db.set_mission_progress(
            char_id, mid, prog, 1 if prog >= target else 0)
        s.push(P.SET_MISSION_PARAM, {0: str(mid), 1: 1, 2: prog})
        if prog >= target:
            db = self.server.db
            db.set_progress(char_id,
                            self._online_mission_key(char_id) + "_state", 2)
            s.push(P.SET_MISSION_STATE, {0: str(mid), 1: 2})
            log.info("char %d online mission %s complete (kill target %s)",
                     char_id, om["online_id"], npc_data_id)

    def _bump_kill_missions(self, s: Session, char_id: int,
                            npc_data_id, map_id) -> None:
        """Advance any active kill/scuffle mission whose target the player
        just killed. The dev world-entry capture showed exactly this: the
        server pushes set_mission_param(524) with the new kill count and
        set_mission_state(523) at the target, and the client then drives the
        completion RPC (IsMultiMission main missions auto-send complete_mission
        on COMPLETE)."""
        if not npc_data_id:
            return
        npc_data_id = str(npc_data_id)
        # scuffle online missions are advanced by _bump_online_mission; not
        # double-counting them here keeps one kill at one progress tick.
        om = self._online_mission_state(s, char_id)
        om_mid = int(om["mission_id"]) if om else None
        for row in self.server.db.list_missions(char_id):
            if row["state"] != 0:
                continue
            mid = row["mission_id"]
            if mid == om_mid:
                continue
            mrow = economy.mission_row(mid)
            if mrow is None:
                continue
            # the kill must land on this mission's LogicID target monster
            if str(npc_data_id) not in economy.mission_target_npcs(mrow):
                continue
            mdef = economy.mission_def(mid)
            target = int(mdef.get("count") or 1)
            prog = min(row["progress"] + 1, target)
            self.server.db.set_mission_progress(
                char_id, mid, prog, 1 if prog >= target else 0)
            s.push(P.SET_MISSION_PARAM, {0: str(mid), 1: 1, 2: prog})
            if prog >= target:
                s.push(P.SET_MISSION_STATE, {0: str(mid), 1: 2})
                log.info("char %d kill mission %d complete (kill target %s)",
                         char_id, mid, npc_data_id)
        # The real daily board ("Defeat the Enemy" / "Visit local residents"
        # rows) is auto-accepted CLIENT-side from the send_daily_mission push
        # and never lands in the mission table, so advance those here too.
        crow = self.server.db.get_character(char_id)
        level = int(crow["level"]) if crow else 1
        for mid in economy.daily_mission_ids_for_level(level):
            if self.server.db.get_mission(char_id, mid) is not None:
                continue          # tracked as a regular accept — loop above
            mrow = economy.mission_row(mid)
            if mrow is None or str(npc_data_id) not in \
                    economy.mission_target_npcs(mrow):
                continue
            self._bump_daily_mission(s, char_id, mid)

    # -- sign-in state -------------------------------------------------------
    # Both panels were previously wired to `h_info_burst`/fire-and-forget with
    # no follow-up push, so the client's wait box (opened for 255/254) never
    # closed and the panels never refreshed. The wait boxes are only closed by
    # the client's `ret_request_*_info_handler` / `ret_sign_*_handler` (they
    # call WaitResponseUIRootLogic.CloseBox), so the server MUST push those
    # classes on the info request AND after each sign.

    def _sign_week_bucket(self) -> int:
        return self._day_index() // 7

    def _sign_week_state(self, char_id: int, bucket: int = None) -> dict:
        db = self.server.db
        if bucket is None:
            bucket = self._sign_week_bucket()
        days = db.get_progress(char_id, "sign_week_%d" % bucket)
        last = db.get_progress(char_id, "sign_week_%d_last" % bucket)
        can_sign = (last != self._day_index()) and days < 7
        # panel "current day": the claimable day when today is open, else the
        # last day signed (SignWeekRootLogic derives the next day itself).
        hold = min(days + (1 if can_sign else 0), 7)
        return {0: hold, 1: can_sign, 2: days >= 7}

    def _push_sign_week_state(self, s: Session, char_id: int,
                              info: bool = False) -> None:
        s.push(P.RET_REQUEST_SIGN_WEEK_INFO if info else P.RET_SIGN_WEEK,
               self._sign_week_state(char_id))

    def _sign_month_bucket(self) -> int:
        import datetime
        now = datetime.datetime.now()
        return now.year * 100 + now.month

    def _month_days(self) -> int:
        import calendar
        import datetime
        now = datetime.datetime.now()
        return calendar.monthrange(now.year, now.month)[1]

    def _sign_month_state(self, char_id: int, bucket: int = None) -> dict:
        db = self.server.db
        if bucket is None:
            bucket = self._sign_month_bucket()
        days = db.get_progress(char_id, "sign30_%d" % bucket)
        last = db.get_progress(char_id, "sign30_%d_last" % bucket)
        can_sign = (last != self._day_index()) and days < self._month_days()
        hold = min(days + (1 if can_sign else 0), self._month_days())
        return {0: hold, 1: 0, 2: 0, 3: can_sign, 4: False, 5: self._month_days(),
                6: ""}

    def _push_sign_month_state(self, s: Session, char_id: int,
                               info: bool = False) -> None:
        body = self._sign_month_state(char_id)
        tag = P.RET_REQUEST_30_DAY_INFO if info else P.RET_SIGN_30_DAY
        s.push(tag, body)

    async def h_request_sign_week_info(self, s: Session, msg) -> None:
        # Only the ret_request_sign_week_info(641) push answers 253/254; 253
        # has no client response class so echoing a frame on it is dropped.
        row = self._require_char(s)
        if row is None:
            return
        self._push_sign_week_state(s, row["id"], info=True)

    async def h_request_sign_30_day_info(self, s: Session, msg) -> None:
        # Only the ret_request_30_day_info(640) push answers 252/255; 252 has
        # no client response class so echoing a frame on it is dropped.
        row = self._require_char(s)
        if row is None:
            return
        self._push_sign_month_state(s, row["id"], info=True)

    def _grant_sign_rewards(self, char_id: int, rewards: list) -> list:
        """Grant [(item_id, count[, quality])] (currency/exp -> balances,
        others -> backpack) and return the granted item blobs for the 638
        toast (server-side mirror of the panel's CalshowDayList)."""
        db = self.server.db
        blobs = []
        for r in rewards:
            item_id = int(r[0])
            count = int(r[1])
            quality = int(r[2]) if len(r) > 2 else 0
            if item_id == self._EXP_ITEM:
                db.add_exp(char_id, count)
            else:
                currency = GD.currency_item_currency(item_id)
                if currency is not None:
                    db.add_currency(char_id, currency, count)
                else:
                    db.add_item(char_id, item_id, count)
            blobs.append((item_id, count, quality))
        return blobs

    async def h_sign_week(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        bucket = self._sign_week_bucket()
        key = "sign_week_%d" % bucket
        days = db.get_progress(row["id"], key)
        last = db.get_progress(row["id"], key + "_last")
        today = self._day_index()
        if days >= 7:
            s.respond(msg, {0: 2, 1: days})   # week already complete
            self._push_sign_week_state(s, row["id"])
            return
        if last == today:
            s.respond(msg, {0: 1, 1: days})   # already signed today
            self._push_sign_week_state(s, row["id"])
            return
        day = days + 1
        db.set_progress(row["id"], key, day)
        db.set_progress(row["id"], key + "_last", today)
        rewards = self._grant_sign_rewards(
            row["id"], GD.week_sign_rewards(row["profession"], day))
        s.respond(msg, {0: 0, 1: day})
        s.push(P.SHOW_REWARD_ITEMS_TIPS,
               P.encode_reward_tips([(i, c) for i, c, _ in rewards]))
        self._push_sign_week_state(s, row["id"])
        log.info("char %s sign_week day %d rewards %s",
                 row["name"], day, [(i, c) for i, c, _ in rewards])

    async def h_sign_30_day(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        bucket = self._sign_month_bucket()
        key = "sign30_%d" % bucket
        days = db.get_progress(row["id"], key)
        last = db.get_progress(row["id"], key + "_last")
        today = self._day_index()
        total = self._month_days()
        if days >= total:
            s.respond(msg, {0: 2, 1: days})   # month complete
            self._push_sign_month_state(s, row["id"])
            return
        if last == today:
            s.respond(msg, {0: 1, 1: days})   # already signed today
            self._push_sign_month_state(s, row["id"])
            return
        day = days + 1
        db.set_progress(row["id"], key, day)
        db.set_progress(row["id"], key + "_last", today)
        rewards = self._grant_sign_rewards(
            row["id"], GD.month_sign_rewards(day))
        s.respond(msg, {0: 0, 1: day})
        s.push(P.SHOW_REWARD_ITEMS_TIPS,
               P.encode_reward_tips([(i, c) for i, c, _ in rewards]))
        self._push_sign_month_state(s, row["id"])
        log.info("char %s sign_30_day day %d rewards %s",
                 row["name"], day, [(i, c) for i, c, _ in rewards])

    # ------------------------------------------------------------------
    # mounts / cars
    # ------------------------------------------------------------------
    def _owned_car_ids(self, char_id: int) -> list:
        """All owned car ids (garage): the per-mount car_colors map (every
        purchase persists its default color there), plus characters.car_id for
        saves that predate the map."""
        ids = set((self.server.db.get_car_colors(char_id) or {}).keys())
        row = dict(self.server.db.get_character(char_id) or {})
        cid = row.get("car_id")
        if cid is not None:
            ids.add(str(cid))
        return sorted(ids, key=int)

    def _mount_color_state(self, row, car_id=None) -> tuple:
        """({color_id: 0/1}, select) for one owned car's full color list
        (MountData.ColorStr). The default color is always owned."""
        row = dict(row)
        if car_id is None:
            car_id = row.get("car_id")
        if not car_id:
            return {}, ""
        entry = (self.server.db.get_car_colors(row["id"]) or {}).get(
            str(car_id)) or {}
        owned = set(entry.get("owned") or [])
        select = entry.get("select") or ""
        md = economy.mount_data(car_id) or {}
        if not select:
            select = str(md.get("DefaultColorId") or "")
        if select and not owned:
            owned.add(select)
        colors = {cid: (1 if cid in owned else 0)
                  for cid in economy.mount_color_ids(car_id)}
        return colors, select

    def _mount_blobs(self, row) -> list:
        """One encoded SprotoType.mount per OWNED car (state 2 = riding).

        The client car panel (PlayerCarRootLogic.Reset) stores
        ret_mount_info.mount_info as a Dictionary<string, mount> keyed by each
        mount's ID, so every garage car must ride the push, not just the
        currently selected one."""
        row = dict(row)
        ids = self._owned_car_ids(row.get("id"))
        blobs = []
        for cid in ids:
            colors, select = self._mount_color_state(row, int(cid))
            state = 2 if row.get("using_car") == int(cid) else 1
            blobs.append(P.encode_mount(int(cid), state, colors, select))
        return blobs

    async def h_request_mount_info(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            return
        # the snapshot may predate the car; re-read so car_id/using_car are live
        row = self.server.db.get_character(row["id"]) or row
        # the car UI waits on a ret_mount_info(630) PUSH, never a reply
        s.push(P.RET_MOUNT_INFO, {
            0: sproto.encode_object_array(self._mount_blobs(row))})

    async def h_mount_equip(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        mount_id = self._int(msg.body.get(0))
        self.server.db.set_using_car(row["id"], mount_id)
        # repaint the rider's visual for self + every map observer
        self._refresh_attr_push(s, row["id"], broadcast=True)
        # the equip wait box closes on ret_mount_equip(631) PUSH
        fresh = self.server.db.get_character(row["id"]) or row
        s.push(P.RET_MOUNT_EQUIP, {
            0: sproto.encode_object_array(self._mount_blobs(fresh)),
            1: str(mount_id if mount_id is not None else "")})

    async def h_mount_unequip(self, s: Session, msg) -> None:
        row = self._require_char(s)
        if row is None:
            self._ack(s, msg, 1)
            return
        self._ack(s, msg, 0)

    async def h_mount_use_color(self, s: Session, msg) -> None:
        """mount_use_color {mountId, colorId}: buy an unowned color (charged
        ColorData.PriceType/PriceCost) and select it; push ret_mount_use_color."""
        row = self._require_char(s)
        if row is None:
            return
        db = self.server.db
        row = db.get_character(row["id"]) or row   # live car_id/using_car
        mount_id = msg.body.get(0)
        color_id = msg.body.get(1)
        if not mount_id or not color_id or \
                str(mount_id) not in [str(c) for c in self._owned_car_ids(row["id"])]:
            return
        if str(color_id) not in economy.mount_color_ids(mount_id):
            return
        state_map = db.get_car_colors(row["id"])
        entry = state_map.get(str(mount_id)) or {}
        owned = set(entry.get("owned") or [])
        if str(color_id) not in owned:
            cost = economy.color_data(color_id) or {}
            price_type = int(cost.get("PriceType") or 0)
            price = int(cost.get("PriceCost") or 0)
            currency = economy.CURRENCY_BY_PRICE_TYPE.get(
                price_type, economy.CURRENCY_CASH)
            if db.get_currency(row["id"], currency) < price:
                return
            db.add_currency(row["id"], currency, -price)
            owned.add(str(color_id))
            self._refresh_attr_push(s, row["id"], broadcast=True)
        state_map[str(mount_id)] = {"owned": sorted(owned), "select": str(color_id)}
        db.set_car_colors(row["id"], state_map)
        fresh = db.get_character(row["id"]) or row
        s.push(P.RET_MOUNT_USE_COLOR, {
            0: sproto.encode_object_array(self._mount_blobs(fresh)),
            1: str(mount_id), 2: str(color_id)})

    async def h_change_mount_state(self, s: Session, msg) -> None:
        """change_mount_state {ID}: the car UI's state-3 re-equip path is
        fire-and-forget; persist the mount as the current ride."""
        row = self._require_char(s)
        if row is None:
            return
        self.server.db.set_using_car(row["id"], self._int(msg.body.get(0)))
        self._refresh_attr_push(s, row["id"], broadcast=True)

    async def h_use_mount(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        cars = self._owned_car_ids(row["id"])
        if not cars:
            s.respond(msg, {0: 2})   # no car owned
            return
        # the client's use_mount request carries no fields: ride the mount
        # already equipped (using_car), defaulting to the first owned car.
        car_id = self._int(msg.body.get(0))
        if car_id is None:
            car_id = db.get_character(row["id"])["using_car"] or int(cars[0])
        db.set_using_car(row["id"], car_id)
        s.respond(msg, {0: 0})
        self._refresh_attr_push(s, row["id"], broadcast=True)

    async def h_unuse_mount(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        # get off the mount but KEEP ownership (using_car -> 0, car_id intact)
        db.clear_using_car(row["id"])
        s.respond(msg, {0: 0})
        self._refresh_attr_push(s, row["id"], broadcast=True)

    async def h_buy_car_shop(self, s: Session, msg) -> None:
        db = self.server.db
        row = self._require_char(s)
        if row is None:
            s.respond(msg, {0: 1})
            return
        # mountId arrives as a string (SprotoType.buy_car_shop) and is the
        # MOUNT id, not the shop goods id: PlayerCarRootLogic.OnClickBuyBtn
        # sets `request.mountId = mCurMountData.ID` (CarData row id, e.g.
        # "1001"). Resolve by car id first; keep the goods-id match as a
        # fallback so harness tests sending 901..907 still work.
        mount_id = str(msg.body.get(0) or "")
        good = None
        for g in economy.SHOPS.get(9, {"goods": []})["goods"]:
            if str(g["car_id"]) == mount_id or str(g["goods_id"]) == mount_id:
                good = g
        empty = str(good["car_id"]) if good else ""
        if good is None:
            # ret_buy_car_shop(691) {mountId s, state int}
            s.push(P.RET_BUY_CAR_SHOP, {0: "", 1: 0})
            return
        if db.get_currency(row["id"], good["currency"]) < good["price"]:
            s.push(P.RET_BUY_CAR_SHOP, {0: empty, 1: 0})
            return
        db.add_currency(row["id"], good["currency"], -good["price"])
        db.buy_car(row["id"], good["car_id"])
        # a mount's DEFAULT color is always owned (MountData.DefaultColorId);
        # persist it at purchase so the car UI's first color click selects it
        # without being charged (the blob already shows it as owned).
        md = economy.mount_data(good["car_id"]) or {}
        default = str(md.get("DefaultColorId") or "")
        if default:
            state_map = db.get_car_colors(row["id"])
            state_map[str(good["car_id"])] = {
                "owned": [default], "select": default}
            db.set_car_colors(row["id"], state_map)
        s.push(P.RET_BUY_CAR_SHOP, {0: empty, 1: 1})
