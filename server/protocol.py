"""Protocol tag registry + message schema definitions.

Ported from the decompiled `SprotoType.*` classes of Assembly-CSharp.dll.

Every message is a dict {sproto_tag: value}. Composite fields (nested objects
and arrays) are pre-encoded with the helpers in `sproto.py` and passed as
`bytes`.
"""

from . import game_data as GD
from . import sproto as _enc

import logging
import time

log = logging.getLogger(__name__)

# --- protocol tags (from Protocol.*.cs) ------------------------------------
VISITOR = 2
VERFIY = 3
LOGIN = 4
FACEBOOK_LINK = 5
FACEBOOK_UNLINK = 6
UPDATE_GAME_SERVER = 7

MAP_READY = 100
MOVE = 101
SKILL_USE = 102
CHARACTER_LIST = 103
CHARACTER_CREATE = 104
CHARACTER_PICK = 105

CHAT = 120
REQ_OFFLINE_CHAT = 168
RELIFE_PLAYER = 132

UPDATE_CLIENT_STATE = 280
REFRESH_ONLINE_STATE = 281
GAME_CHECK = 308

ENTER_MAP = 503
MAIN_PLAYER_CREATE = 504
START_ENTER_GAME = 654
AOI_ADD = 505
AOI_REMOVE = 506
AOI_UPDATE_MOVE = 507
RET_SKILL_USE = 508
AOI_UPDATE_ATTRIBUTE = 510
AOI_RELIFE_PLAYER = 512
AOI_STOP_MOVE = 513
RET_CHAT = 528
RET_OFFLINE_CHAT = 579

HEART_BEAT = 218
LEAVE_GAME = 234

# --- missions (tags from Protocol registry; schemas provisional)  ----------
ACCEPT_MISSION = 112
COMPLETE_MISSION = 113
ABANDON_MISSION = 114
UPDATE_MISISON_PARM = 178        # dialog/survey step advance (fire-and-forget)
UPDATE_MISISON_COMPLETE = 182    # dialog/story completion (fire-and-forget)
ASK_PICKUP_ITEM = 119            # registered but NEVER sent by the client
USE_ITEM = 115
SELL_ITEM = 129
SYNC_MISSION = 519
RET_ACCEPT_MISSION = 520
RET_COMPLETE_MISSION = 521
RET_ABANDON_MISSION = 522
SET_MISSION_STATE = 523
SET_MISSION_PARAM = 524
UPDATE_ITEM = 525
RET_USE_ITEM = 526
SYNC_BACKPACK_ITEM = 592
SHOW_REWARD_ITEMS_TIPS = 638

# --- shop -----------------------------------------------------------------
ASK_SHOP_LIST = 143
BUY_SHOP_ITEM = 144
RET_ASK_SHOP_LIST = 554
RET_BUY_SHOP_ITEM = 652

# --- inventory / equipment -------------------------------------------------
EQUIP_ITEM = 116
UNEQUIP_ITEM = 117
EQUIP_BADGE = 197
UNEQUIP_BADGE = 198
EQUIP_FASHION_ITEM = 221
UNEQUIP_FASHION_ITEM = 222
OPEN_ITEM_PACKAGE = 224
RET_OPEN_ITEM_PACKAGE = 617
REQUEST_UPDATE_STORAGEPACK = 139
PUT_ITEM_STORAGEPACK = 140
TAKE_ITEM_STORAGEPACK = 141
RET_REQUEST_UPDATE_STORAGEPACK = 550
REQUEST_RANDOM_NAME = 118
CHANGE_ITEM_STATE = 240
EQUIP_APPRAISE = 303  # appraise (identify) an equipment item's random attrs
EQUIP_REFINE = 183    # refine (equip-strengthen) an accessory part
EQUIP_INHERT = 184    # inherit upgrade/refine from one item to another
EQUIP_ENHANCE = 167   # equip upgrade (enhance) using EquipmentUpgradeData
BADGE_MERGE = 199     # merge badge fragments into a badge
ATTRIBUTE_INHERT = 302   # move an armor's random attribute to a bag piece
WEAPON_INHERT = 305      # move a weapon's skill/attribute to a bag weapon
# consign auction house
CONSIGN_SALE_ITEM = 186
CONSIGN_CANCEL_SALE = 187
CONSIGN_ASK_MY_ITEMS = 188
CONSIGN_ASK_ITEMS_INFO = 189
CONSIGN_BUY_ITEM = 190
RET_CONSIGN_SALE_ITEM = 593
RET_CONSIGN_CANCEL_SALE = 594
RET_CONSIGN_ASK_MY_ITEMS = 595
RET_CONSIGN_ASK_ITEMS_INFO = 596
RET_CONSIGN_BUY_ITEM = 597
SYNC_BADGEPACK_ITEM = 604
SYNC_FASHION_BACKPACK_ITEM = 616
SYNC_ITEM_PACK = 611

# ITEM_CONTAINER_TYPE (client enum). Container numbers used by update_item /
# sync_*_item pushes.
CONTAINER_EQUIP_BACKPACK = 0     # equipped-for-sale bag (equipment in bag)
CONTAINER_EQUIPPACK = 1          # worn equipment
CONTAINER_ITEM_BACKPACK = 2      # consumeables/other bag
CONTAINER_BADGE_BACKPACK = 3     # badges in bag
CONTAINER_BADGE_EQUIPPACK = 4    # worn badge
CONTAINER_FASHION_BACKPACK = 5   # fashion in bag
CONTAINER_FASHION_EQUIPPACK = 6  # worn fashion

# --- combat / npcs ---------------------------------------------------------
SKILL_USE = 102
ACCEPT_DAMGE = 111
LOCAL_NPC_DIE = 307
ATTACK_LOCAL_NPC = 317
RELIFE_PLAYER = 132
NPC_CREATE = 509
SHOW_DAMAGE_BOARD = 511
AOI_RELIFE_PLAYER = 512
DROP_ITEM_INFO = 527
NOTICE = 529                    # push: server announcement (notice, repeate)
CAR_COPY_RESULT = 608            # push: car-chase reward page (car_copy_result)
LOGIN_MAX_COUNT = 578            # push: server at login capacity (empty body)
NOTICE_RELIFE_PLAYER = 618
SYNC_SKILL_INFO = 540
SKILL_LEVEL_UP = 130
CHANGE_SKILL_POSITION = 192
CHANGE_SKILL_INDEX = 316
SYNC_COMMON_DATA = 614

# --- guilds ----------------------------------------------------------------
GUILD_CREATE = 146
GUILD_JOIN = 147
GUILD_LEAVE = 148
GUILD_KICK = 149
GUILD_JOB_CHANGE = 150
GUILD_REQ_LIST = 152
GUILD_REQ_INFO = 153
GUILD_APPROVE_RESVERVE = 154
REQ_GUILD_NOTICE = 169
REQ_GUILD_MEMBER_INFO = 170
REQ_OPEN_GUILD_SHOP = 171
REQ_BUY_GUILD_GOODS = 172
REQ_SETING_GUILD_APPRO = 173
GUILD_LOG = 174
GUILD_DONATE = 175
SEARCH_GUILD = 176
GUILD_SKILL_LEVEL = 151
REQ_GUILD_SKILL = 212
GUILD_INVITE = 247
REQ_GUILD_STAR = 293
UPDATE_GUILD_STAR = 294
GUILD_INVITE_ACCEPT = 639
RET_GUILD_CREATE = 567
RET_GUILD_JOIN = 566
RET_GUILD_LEAVE = 565
RET_GUILD_KICK = 590
RET_GUILD_REQ_LIST = 562
RET_GUILD_REQ_INFO = 563
RET_GUILD_APPROVE_RESVERVE = 591
RET_GUILD_JOB_CHANGE = 589
RET_GUILD_MEMBER_INFO = 581
RET_OPEN_GUILD_SHOP = 582
RET_BUY_GUILD_GOODS = 583
RET_GUILD_LOG = 584
RET_GUILD_DONATE = 585
RET_SEARCH_GUILD = 586
RET_REQ_GUILD_SKILL = 609
RET_GUILD_SKILL_LEVEL = 564
RET_GUILD_STAR = 671
RET_UPDATE_GUILD_STAR = 672
SYNC_GUILD_NEW_MEMBER = 580

# --- friends / social ------------------------------------------------------
ADD_FRIEND = 124
DEL_FRIEND = 125
LOCAL_CHARACTER_ATTACK = 128
SELECT_PK_CHARACTER = 135
REQUEST_UPDATE_FRIEND_USEINFO = 126
ASK_CHARACTER_INFO = 142
APPROVE_RESVERVE_FRIEND = 158
REQ_RANDOM_ONLINE_CHARACTER_LIST = 159
SEARCH_ONLINE_CHARACTER_BY_NAME = 160
RET_ADD_FRIEND = 533
RET_REQUEST_UPDATE_FRIEND_USEINFO = 534
RET_DEL_FRIEND = 535
NOTICE_ADD_FRIEND = 536
BE_DELETED_FRIEND = 537
SYN_FRIEND_INFO = 538
RET_RANDOM_ONLINE_CHARACTER_LIST = 570
RET_SEARCH_ONLINE_CHARACTER_BY_NAME = 571

# --- mail ------------------------------------------------------------------
SEND_MAIL = 122
MAIL_OPERATION = 123
SEND_MAIL_BOX = 284
MAIL_UPDATE = 531
MAIL_DELETE = 532

# --- daily / sign-in -------------------------------------------------------
REQUEST_DAILY_MISSION = 121
SEND_DAILY_MISSION = 530
GRANT_DAILY_MISSION_REWARD = 612
REFRESH_ONLINE_MISISON = 309    # re-roll the scuffle online mission (fire&forget)
SIGN_WEEK = 255
RET_SIGN_WEEK = 643
SIGN_30_DAY = 254
RET_SIGN_30_DAY = 642

# --- mounts / cars ---------------------------------------------------------
REQUEST_MOUNT_INFO = 235
MOUNT_EQUIP = 236
MOUNT_UNEQUIP = 237
USE_MOUNT = 238
UNUSE_MOUNT = 239
MOUNT_USE_COLOR = 241       # buy / switch a mount color (PriceType charged)
CHANGE_MOUNT_STATE = 267    # equip a mount from the car UI (fire-and-forget)
RET_MOUNT_INFO = 630
RET_MOUNT_EQUIP = 631
RET_MOUNT_USE_COLOR = 632
BUY_CAR_SHOP = 323
RET_BUY_CAR_SHOP = 691

# --- copy scenes / dungeons (real tag flow from the decompiled client) -----
ENTER_NEW_MAP = 106
ENTER_COPY_SCENE = 107
LEAVE_COPY_SCENE = 108
SINGLE_COPY_SCENE_NPC_DIE = 127
ASK_COPYSCENES_INFO = 145
STOP_LEAVE_COPY = 250
NEXT_WAVE = 515
COPY_SCENE_RESULT = 552
SYNC_COPYSCENES_INFO = 555
UPDATE_COPYSCENE_INFO = 561
NOTICE_COPY_SCENE_INFO = 683
NOTIFY_COPY_START_INFO = 629
COUNT_DOWN = 553
RET_REQUEST_BIG_PACK = 648      # push: welfare big-pack list (special_big_packs)
RET_SPECIAL_BIG_PACK = 656      # push: mystery-shop / big-sale packs
HIT_ACTION = 514
CHANGE_SCENE_LINE = 155
REQUEST_LINE_STATE = 219
UPDATE_LINE_STATE = 568
ENTER_TELEPORT_POINT = 251
GATHER_OTHER_PLAYER = 321
UPDATE_PLAYER_MAP_INFO = 324

# --- client-only / miscellaneous request tags --------------------------------
COPY_SWIPE_OUT = 232        # daily-copy swipe-out (wipe a cleared copy)
USE_SKILL_BUFF = 209        # client reports buffs applied by a skill
CAR_CHASE_RESULT = 193      # car-chase minigame result {state, time, str}
WATCH_VIDEO_INFO = 452      # rewarded-ad viewed; server credits a reward
BUY_BIG_PACK = 272          # BigPackageData/DailyBuyData pack purchase {ID}
REQUEST_BIG_PACK = 260      # ask for the welfare big-pack list (-> 648 push)
REQUEST_SPECIAL_BIG_PACK = 274  # mystery-shop / big-sale packs (-> 656 push)
REQUEST_FIRST_BUY = 259     # first-buy (FirstBuyData) panel state (-> 647 push)
REQUIRE_FIRST_BUY_REWARD = 264  # claim the first-buy reward {ID} (-> 650 push)
CHECK_PURCHASE = 266        # IAP store purchase {productId, token, payload, packageName} (-> 650 push)
RET_REQUEST_FIRST_BUY = 647     # push: {ID(string), state}
RET_COMMERCAIL_REWARD = 650     # push: commercial pack grant {items, type, parm1, parm2, productId, state}
SIGN_BAR_FIGHT = 282        # enroll in the bar-fight time activity (State 1)
ENTER_BAR_FIGHT = 207       # start the bar-scene brawl (State 2)
REQUEST_BAR_FIGHT = 206     # (registered, never sent by the client)
BAR_FIGHT_NOTIFY = 659      # server push: bar fight started (shows a pop tip)

# --- rank pvp (tianTi ladder) ----------------------------------------------
REQUEST_RANDOM_RANK_PVP_OPPONENT = 133
RET_REQUEST_RANDOM_RANK_PVP_OPPONENT = 542
REQUEST_TOP_RANK_PVP_LIST = 134
RET_REQUEST_TOP_RANK_PVP_LIST = 543
CHANGE_POTION = 185
REQUEST_TOP_RANK_LIST = 191
RET_TOP_RANK_LIST = 598
RANK_PVP_PLAYER_ATTACK = 136
RANK_PVP_OTHER_PLAYER_DIE = 137
SYN_RANK_PVP_DATA = 541
RANK_PVP_HISTORY = 546
RANK_PVP_START = 547
RANK_PVP_REWARD = 545
RANK_PVP_CREATE_ZOMBIE_USER = 544
REQUEST_RANK_PVP_DATA = 210
REQUEST_RANK_PVP_HISTORY = 211
TIANTI_REQ_WIN_COUNT_REWARDS = 157
TIANTTI_RESULT = 551
REAL_PVP_REGISTER = 138
REAL_PVP_STATE = 548

# --- registered-but-unused client endpoints (v1.19 never sends them) --------
OPEN_MULTI_TOWER_REWARD = 283  # claim the reward of a multi-tower floor
EQUIP_INLAY = 304              # embed a gem/diamond into equipment
ENTER_SINGLE_EXP_SCENE = 276   # enter the solo EXP copy scene
REQUEST_GUILD_REWARD = 196     # collect a guild welfare reward by id
ENTER_EMPTY_SCENE = 451        # SHOP_GATE activity: enter an interior map

# --- tower (climb floors of npcs) -------------------------------------------
REQUEST_TOWER_COPY_INFO = 202
RET_REQUEST_TOWER_COPY_INFO = 606
ENTER_TOWER_COPY_INFO = 204
CONTINUE_TOWER_COPY = 205
GRANT_TOWER_REWARD = 203
RET_GRANT_TOWER_REWARD = 625
TOWER_RESET = 230
RET_TOWER_RESET = 626
TOWER_WIPE_OUT = 208
RET_TOWER_WIPE_OUT = 607

# --- slot machine (casino mini-game) ----------------------------------------
REQUEST_SLOT_INFO = 242
RET_SLOT_INFO = 633
SPIN_SLOT = 243
RET_SPIN_SLOT = 634
REQUEST_SLOT_SUM_REWARD = 244
RET_SLOT_SUM_REWARD = 635
REQUEST_SLOT_REWARD = 249

# --- wild boss (open-world raid boss) ----------------------------------------
REQUEST_WILD_BOSS_INFO = 200
RET_REQUEST_WILD_BOSS_INFO = 605
ENTER_WILD_BOSS = 201

# --- survive (survival assault mode) -----------------------------------------
REQUEST_SURVIVE_TOP = 245
RET_REQUEST_SURVIVE_TOP = 636
ENTER_SURVIVE_BATTLE = 246
SURVIVE_BATTLE_FINISH = 637
START_BATTLE = 220          # exp/car-chase/boss managers: begin a battle scene
REQUEST_BATTLE_INFO = 231   # poll the active battle's damage board
RET_BATTLE_INFO = 627       # push {battle_info, type}
ENTER_SCUFFLE_BATTLE = 273         # violent-street PVP copy {ID, floor}
ASK_PICKUP_ITEM = 119              # ground-drop pickup {serverId}

# --- title (声望/fame) ------------------------------------------------------
TITLE_REQ_LEVEL_UP = 156            # {none} — promote to the next title
RET_TITLE_REQ_LEVEL_UP = 569        # {title_level(0), title_exp(1)}

# --- guild battle (weekly guild-vs-guild war; GuildBattleData row 1501) ------
REQ_GUILD_BATTLE_INFO = 285
RET_GUILD_BATTLE_INFO = 662
ENTER_GUILD_BATTLE = 286
RET_ENTER_GUILD_BATTLE = 677
REQ_GUILD_BATTLE_RANK = 287
RET_GUILD_BATTLE_RANK = 663
REQ_GUILD_BATTLE_MEMBER = 288
RET_GUILD_BATTLE_MEMBER = 665
SET_GUILD_BATTLE_MEMBER = 289
RET_SET_GUILD_BATTLE_MEMBER = 666
GUILD_BATTLE_GUESS = 290
RET_GUILD_BATTLE_GUESS = 669
REQ_GUILD_BATTLE_GUESS = 292
REQ_GUILD_SCORE_INFO = 291
RET_GUILD_SCORE_INFO = 667
GUILD_BATTLE_FINISH_INFO = 668
GUILD_BATTLE_START = 670
REQ_GUILD_BATTLE_STATE = 295
RET_GUILD_BATTLE_STATE = 673
NOTICE_GUILD_BATTLE_RANK = 676

# --- teams / multi-copy (group members to enter a copy scene together) -------
REQ_INVITE_TEAM = 109           # create team (characterid -1) or invite (id)
RET_INVITE_JOIN_TEAM = 110      # invitee's reply to the server (ok, id)
REQ_JOIN_TEAM = 161             # {teamid, isapply} join/apply
APPLY_JOIN_RESULT = 162         # leader agree/reject an applicant
UPDATE_TEAM_SETTING = 163       # leader toggles isVerfiy
TEAM_KICK = 164                 # leader kicks a member
GET_TEAM_LIST = 165             # search teams by goalId
GATHER_TEAM = 177               # registered but NEVER sent by the client
LEAVE_TEAM = 166                # leave/disband
REQ_CHANGE_TEAM_GOAL = 213      # leader reconfigures goal/limits/verify/recruit
RANDOM_SELECT_TEAM = 214        # start auto-match for a copy goal
ENTER_MULTI_COPY_SCENE_CONFIRM = 215  # leader requests team copy entry
STOP_RANDOM_SELECT_TEAM = 216   # cancel auto-match
RET_ASK_CONFIRM_MULTI_COPY_SCENE = 217  # member confirms copy entry (session, state)
REQ_OTHER_TEAM = 248            # view another player's team
URGE_TEAM_LEADER = 450          # member urges the leader to start
INVITE_JOIN_TEAM = 516          # push: invite a player (teamid, member, goalId)
REQ_INVITE_TEAM_RESULT = 517    # push: inviter learns the invitee's reply (ok, id)
UPDATE_TEAM = 518               # push: full team object refresh
APPLY_JOIN_TEAM = 572           # push: leader receives an application (member)
CANCEL_APPLY_JOIN_TEAM = 573    # push: leader drops an application (id)
RET_GET_TEAM_LIST = 574         # push: team search result (teams map)
UPDATE_TEAM_MEMBER = 575        # push: single member update (teamid, member)
ASK_CONFIRM_MULTI_COPY_SCENE = 602  # push: member asked to confirm copy entry
SYNC_RANDOM_TEAM_STATE = 681    # push: matchmaking state (state, id, type)
NOTICE_URGE_TEAM_LEADER = 682   # push: leader is urged (name, id)

# --- misc client progress -----------------------------------------------------
TUTORIAL_FINISH = 306
UNLOCK_FUNCTION_COMPLETE = 268
START_DOWNLOAD = 269
DOWNLOAD_FINISH = 270
RE_NAME = 301
CHANGE_SHOW_TYPE = 223
IMPACT_NPC = 298
RET_RE_NAME = 680           # ret_re_name (see RESPONSE_SPECS)
RET_WATCH_VIDEO_INFO = 693  # ret_watch_video_info
SYNC_WATCH_VIDEO_INFO = 692 # push: rewarded-ad counters {cur,max,every}

# Team/confirm/copy push tags registered by the client (ServerID/Protocol.cs)
# but not previously named. All are server-initiated pushes.
REAL_PVP_START = 549         # real-time pvp: server starts the 1v1 (empty)
APPLY_JOIN_STATE = 576       # team application verdict: {teamid, isAgree}
UPDATE_QUEUE_RANK = 577      # team auto-match queue position {rank, remain_time}
ASK_CONFIRM = 601            # confirm prompt {type, id, parm1, param2}
NOTIFY_CONFIRM_STATE = 603   # {characterId, state} confirm result
RANDOM_SELECT_OK = 610       # random-select matched {id, type1}
SAMPLE_COPY_RESULT = 613     # sample-copy end {win b, type}
NOTICE_MONEY_COPY_REWARD = 615 # money-copy reward list {items oa}
GRANT_ACTIVITY_REWARD = 620  # escort/robbery result {type,state,win,items,
                             #   battle_info,ID,items2}
SEND_ESCORT_INFO = 621       # escort state {npcid, lineIndex, mapInfoId s}
SEND_DIALOG_NOTIFY = 653     # dialog prompt {type, key s}
SAMPLE_ACTIVITY_RESULT = 685 # sample-activity end {win b, type, id s}
SHOW_PLAYER_DAMAGE_BOARD = 687 # damage board {id, hp}

LOGIN_MAX_COUNT = 578
RETRIEVE_ACCOUNT = 660

# --- login-time info burst (client fires these right after login; each has
# a dedicated ret tag — an unanswered request leaves a UI panel waiting) -----
REQUEST_ACTIVITY_INFO = 225
REQUEST_CHANGE_PK_MODE = 226
RET_REQUEST_ACTIVITY_INFO = 619
REQUEST_DANCE_INFO = 227
RET_REQUEST_DANCE_INFO = 623
PAUSE_PARTICIPATE_DANCE = 228
USE_DANCE = 229
START_PARTICIPATE_DANCE = 624
REQUEST_GUILD_BOSS = 195
RET_REQUEST_GUILD_BOSS = 599
REQUEST_SIGN_30_DAY_INFO = 252
RET_REQUEST_30_DAY_INFO = 640
REQUEST_SIGN_WEEK_INFO = 253
RET_REQUEST_SIGN_WEEK_INFO = 641
REQUEST_INVEST_PACK = 257
RET_REQUEST_INVEST_PACK = 645
BUY_INVEST_PACK = 271          # buy an invest pack with in-game currency
RET_BUY_INVEST_PACK = 655      # updated invest_pack map after buy/claim
REQUIRE_INVEST_REWARD = 263    # claim the daily return of an invest pack
REQUEST_DAILY_BUY = 258
RET_REQUEST_DAILY_BUY = 646
REQUEST_DAILY_ACTIVE = 261
RET_REQUEST_DAILY_ACTIVE = 649
REQUIRE_DAILY_ACTIVE_REWARD = 265   # claim a daily-active score tier
REQUEST_RETRIEVE_INFO = 278
REQUEST_RETRIEVE = 279
RET_REQUEST_RETRIEVE_INFO = 658
REQUEST_LEVEL_PACK = 256
REQUIRE_LEVEL_REWARD = 262
REQ_LEVEL_REWARD = 296
RECEIVE_LEVEL_REWARD = 297
RET_REQUEST_LEVEL_PACK = 644
RET_LEVEL_REWARD = 674
GET_LEVEL_REWARD = 675
REQUIRE_VIP_INFO = 299
REQUIRE_VIP_REWARD = 300
RET_REQUIRE_VIP_INFO = 678
RET_REQUIRE_VIP_REWARD = 679
REQUEST_DOMIN_INFO = 310
RET_DOMIN_INFO = 684
REQUEST_DANCE_STATE_INFO = 313
SYNC_DANCE_STATE_INFO = 686
PLAY_SOCIAL_DANCE = 275        # broadcast: I'm dancing {id, danceId}
AOI_SOCIAL_DANCE = 657         # push: nearby/visible player is dancing
COMB_VALUE_UP_TIP = 651        # push: {current, next} — gear-up combat-value overlay
UPDATE_SEX_MINI_SCORE = 277    # M19 time-activity type 8 score {id, score}
USE_DANCE_SOUND_BOX = 314      # place a dance sound box at a map position
REQUEST_GUILD_MAP_INFO = 319
RET_REQUEST_GUILD_MAP_INFO = 689
REQUEST_GUILD_MAP_DOMINE_TOP = 318
RET_GUILD_MAP_DOMINE_TOP = 688
REQUEST_GUILD_MAP_REWARD = 320
RET_GUILD_MAP_REWARD = 690
ENTER_DOMIN_PK_SCENE = 311
REQUIRE_DOMIN_REWARDS = 312
ENTER_GUILD_BOSS_SCENE = 194
OPEN_GUILD_BOSS = 233
RET_OPEN_GUILD_BOSS = 628
UPDATE_GUILD_DANCE_TIME = 315
ENTER_GUILD_CITY_SCENE = 322

TAG_NAMES = {
    VISITOR: "visitor",
    VERFIY: "verfiy",
    LOGIN: "login",
    FACEBOOK_LINK: "facebook_link",
    FACEBOOK_UNLINK: "facebook_unlink",
    UPDATE_GAME_SERVER: "update_game_server",
    MAP_READY: "map_ready",
    MOVE: "move",
    SKILL_USE: "skill_use",
    CHARACTER_LIST: "character_list",
    CHARACTER_CREATE: "character_create",
    CHARACTER_PICK: "character_pick",
    CHAT: "chat",
    REQ_OFFLINE_CHAT: "req_offline_chat",
    HEART_BEAT: "heart_beat",
    LEAVE_GAME: "leave_game",
    UPDATE_CLIENT_STATE: "update_client_state",
    REFRESH_ONLINE_STATE: "refresh_online_state",
    GAME_CHECK: "game_check",
    ENTER_MAP: "enter_map",
    MAIN_PLAYER_CREATE: "main_player_create",
    START_ENTER_GAME: "start_enter_game",
    AOI_ADD: "aoi_add",
    AOI_REMOVE: "aoi_remove",
    AOI_UPDATE_MOVE: "aoi_update_move",
    AOI_STOP_MOVE: "aoi_stop_move",
    ACCEPT_MISSION: "accept_mission",
    COMPLETE_MISSION: "complete_mission",
    ABANDON_MISSION: "abandon_mission",
    UPDATE_MISISON_PARM: "update_misison_parm",
    UPDATE_MISISON_COMPLETE: "update_misison_complete",
    ASK_PICKUP_ITEM: "ask_pickup_item",
    USE_ITEM: "use_item",
    SELL_ITEM: "sell_item",
    SYNC_MISSION: "sync_mission",
    RET_ACCEPT_MISSION: "ret_accept_mission",
    RET_COMPLETE_MISSION: "ret_complete_mission",
    RET_ABANDON_MISSION: "ret_abandon_mission",
    SET_MISSION_STATE: "set_mission_state",
    SET_MISSION_PARAM: "set_mission_param",
    UPDATE_ITEM: "update_item",
    RET_USE_ITEM: "ret_use_item",
    SYNC_BACKPACK_ITEM: "sync_backpack_item",
    SHOW_REWARD_ITEMS_TIPS: "show_reward_items_tips",
    ASK_SHOP_LIST: "ask_shop_list",
    BUY_SHOP_ITEM: "buy_shop_item",
    RET_ASK_SHOP_LIST: "ret_ask_shop_list",
    RET_BUY_SHOP_ITEM: "ret_buy_shop_item",
    EQUIP_ITEM: "equip_item",
    UNEQUIP_ITEM: "unequip_item",
    EQUIP_BADGE: "equip_badge",
    UNEQUIP_BADGE: "unequip_badge",
    EQUIP_FASHION_ITEM: "equip_fashion_item",
    UNEQUIP_FASHION_ITEM: "unequip_fashion_item",
    EQUIP_APPRAISE: "equip_appraise",
    EQUIP_REFINE: "equip_refine",
    EQUIP_INHERT: "equip_inhert",
    ATTRIBUTE_INHERT: "attribute_inhert",
    WEAPON_INHERT: "weapon_inhert",
    BADGE_MERGE: "badge_merge",
    OPEN_ITEM_PACKAGE: "open_item_package",
    RET_OPEN_ITEM_PACKAGE: "ret_open_item_package",
    REQUEST_UPDATE_STORAGEPACK: "request_update_storagepack",
    PUT_ITEM_STORAGEPACK: "put_item_storagepack",
    TAKE_ITEM_STORAGEPACK: "take_item_storagepack",
    RET_REQUEST_UPDATE_STORAGEPACK: "ret_request_update_storagepack",
    REQUEST_RANDOM_NAME: "request_random_name",
    CHANGE_ITEM_STATE: "change_item_state",
    SYNC_BADGEPACK_ITEM: "sync_badgepack_item",
    SYNC_FASHION_BACKPACK_ITEM: "sync_fashion_backpack_item",
    SYNC_ITEM_PACK: "sync_item_pack",
    SKILL_USE: "skill_use",
    ACCEPT_DAMGE: "accept_damge",
    LOCAL_NPC_DIE: "local_npc_die",
    ATTACK_LOCAL_NPC: "attack_local_npc",
    NPC_CREATE: "npc_create",
    SHOW_DAMAGE_BOARD: "show_damage_board",
    DROP_ITEM_INFO: "drop_item_info",
    NOTICE: "notice",
    CAR_COPY_RESULT: "car_copy_result",
    LOGIN_MAX_COUNT: "login_max_count",
    NOTICE_RELIFE_PLAYER: "notice_relife_player",
    SYNC_SKILL_INFO: "sync_skill_info",
    SKILL_LEVEL_UP: "skill_level_up",
    CHANGE_SKILL_POSITION: "change_skill_position",
    CHANGE_SKILL_INDEX: "change_skill_index",
    SYNC_COMMON_DATA: "sync_common_data",
    GUILD_CREATE: "guild_create",
    GUILD_JOIN: "guild_join",
    GUILD_LEAVE: "guild_leave",
    GUILD_KICK: "guild_kick",
    GUILD_JOB_CHANGE: "guild_job_change",
    GUILD_REQ_LIST: "guild_req_list",
    GUILD_REQ_INFO: "guild_req_info",
    GUILD_APPROVE_RESVERVE: "guild_approve_resverve",
    REQ_GUILD_NOTICE: "req_guild_notice",
    REQ_GUILD_MEMBER_INFO: "req_guild_member_info",
    REQ_OPEN_GUILD_SHOP: "req_open_guild_shop",
    REQ_BUY_GUILD_GOODS: "req_buy_guild_goods",
    REQ_SETING_GUILD_APPRO: "req_seting_guild_appro",
    GUILD_LOG: "guild_log",
    GUILD_DONATE: "guild_donate",
    SEARCH_GUILD: "search_guild",
    GUILD_INVITE: "guild_invite",
    GUILD_INVITE_ACCEPT: "guild_invite_accept",
    CONSIGN_SALE_ITEM: "consign_sale_item",
    CONSIGN_CANCEL_SALE: "consign_cancel_sale",
    CONSIGN_ASK_MY_ITEMS: "consign_ask_my_items",
    CONSIGN_ASK_ITEMS_INFO: "consign_ask_items_info",
    CONSIGN_BUY_ITEM: "consign_buy_item",
    RET_CONSIGN_SALE_ITEM: "ret_consign_sale_item",
    RET_CONSIGN_CANCEL_SALE: "ret_consign_cancel_sale",
    RET_CONSIGN_ASK_MY_ITEMS: "ret_consign_ask_my_items",
    RET_CONSIGN_ASK_ITEMS_INFO: "ret_consign_ask_items_info",
    RET_CONSIGN_BUY_ITEM: "ret_consign_buy_item",
    RET_GUILD_CREATE: "ret_guild_create",
    RET_GUILD_JOIN: "ret_guild_join",
    RET_GUILD_LEAVE: "ret_guild_leave",
    RET_GUILD_KICK: "ret_guild_kick",
    RET_GUILD_REQ_LIST: "ret_guild_req_list",
    RET_GUILD_REQ_INFO: "ret_guild_req_info",
    RET_GUILD_APPROVE_RESVERVE: "ret_guild_approve_resverve",
    RET_GUILD_JOB_CHANGE: "ret_guild_job_change",
    RET_GUILD_MEMBER_INFO: "ret_guild_member_info",
    RET_OPEN_GUILD_SHOP: "ret_open_guild_shop",
    RET_BUY_GUILD_GOODS: "ret_buy_guild_goods",
    RET_GUILD_LOG: "ret_guild_log",
    RET_GUILD_DONATE: "ret_guild_donate",
    RET_SEARCH_GUILD: "ret_search_guild",
    SYNC_GUILD_NEW_MEMBER: "sync_guild_new_member",
    ADD_FRIEND: "add_friend",
    DEL_FRIEND: "del_friend",
    LOCAL_CHARACTER_ATTACK: "local_character_attack",
    SELECT_PK_CHARACTER: "select_pk_character",
    REQUEST_UPDATE_FRIEND_USEINFO: "request_update_friend_useinfo",
    ASK_CHARACTER_INFO: "ask_character_info",
    APPROVE_RESVERVE_FRIEND: "approve_resverve_friend",
    REQ_RANDOM_ONLINE_CHARACTER_LIST: "req_random_online_character_list",
    SEARCH_ONLINE_CHARACTER_BY_NAME: "search_online_character_by_name",
    RET_ADD_FRIEND: "ret_add_friend",
    RET_REQUEST_UPDATE_FRIEND_USEINFO: "ret_request_update_friend_useinfo",
    RET_DEL_FRIEND: "ret_del_friend",
    NOTICE_ADD_FRIEND: "notice_add_friend",
    BE_DELETED_FRIEND: "be_deleted_friend",
    SYN_FRIEND_INFO: "syn_friend_info",
    RET_RANDOM_ONLINE_CHARACTER_LIST: "ret_random_online_character_list",
    RET_SEARCH_ONLINE_CHARACTER_BY_NAME: "ret_search_online_character_by_name",
    SEND_MAIL: "send_mail",
    MAIL_OPERATION: "mail_operation",
    SEND_MAIL_BOX: "send_mail_box",
    MAIL_UPDATE: "mail_update",
    MAIL_DELETE: "mail_delete",
    REQUEST_DAILY_MISSION: "request_daily_mission",
    SEND_DAILY_MISSION: "send_daily_mission",
    GRANT_DAILY_MISSION_REWARD: "grant_daily_mission_reward",
    REFRESH_ONLINE_MISISON: "refresh_online_misison",
    SIGN_WEEK: "sign_week",
    RET_SIGN_WEEK: "ret_sign_week",
    SIGN_30_DAY: "sign_30_day",
    RET_SIGN_30_DAY: "ret_sign_30_day",
    REQUEST_MOUNT_INFO: "request_mount_info",
    MOUNT_EQUIP: "mount_equip",
    MOUNT_UNEQUIP: "mount_unequip",
    USE_MOUNT: "use_mount",
    UNUSE_MOUNT: "unuse_mount",
    MOUNT_USE_COLOR: "mount_use_color",
    CHANGE_MOUNT_STATE: "change_mount_state",
    RET_MOUNT_INFO: "ret_mount_info",
    RET_MOUNT_EQUIP: "ret_mount_equip",
    RET_MOUNT_USE_COLOR: "ret_mount_use_color",
    BUY_CAR_SHOP: "buy_car_shop",
    RET_BUY_CAR_SHOP: "ret_buy_car_shop",
    ENTER_NEW_MAP: "enter_new_map",
    ENTER_COPY_SCENE: "enter_copy_scene",
    LEAVE_COPY_SCENE: "leave_copy_scene",
    SINGLE_COPY_SCENE_NPC_DIE: "single_copy_scene_npc_die",
    ASK_COPYSCENES_INFO: "ask_copyscenes_info",
    STOP_LEAVE_COPY: "stop_leave_copy",
    COPY_SWIPE_OUT: "copy_swipe_out",
    USE_SKILL_BUFF: "use_skill_buff",
    CAR_CHASE_RESULT: "car_chase_result",
    WATCH_VIDEO_INFO: "watch_video_info",
    SYNC_WATCH_VIDEO_INFO: "sync_watch_video_info",
    REAL_PVP_START: "real_pvp_start",
    APPLY_JOIN_STATE: "apply_join_state",
    UPDATE_QUEUE_RANK: "update_queue_rank",
    ASK_CONFIRM: "ask_confirm",
    NOTIFY_CONFIRM_STATE: "notify_confirm_state",
    RANDOM_SELECT_OK: "random_select_ok",
    SAMPLE_COPY_RESULT: "sample_copy_result",
    NOTICE_MONEY_COPY_REWARD: "notice_money_copy_reward",
    GRANT_ACTIVITY_REWARD: "grant_activity_reward",
    SEND_ESCORT_INFO: "send_escort_info",
    SEND_DIALOG_NOTIFY: "send_dialog_notify",
    SAMPLE_ACTIVITY_RESULT: "sample_activity_result",
    SHOW_PLAYER_DAMAGE_BOARD: "show_player_damage_board",
    BUY_BIG_PACK: "buy_big_pack",
    REQUEST_BIG_PACK: "request_big_pack",
    REQUEST_SPECIAL_BIG_PACK: "request_special_big_pack",
    RET_REQUEST_BIG_PACK: "ret_request_big_pack",
    RET_SPECIAL_BIG_PACK: "ret_special_big_pack",
    REQUEST_FIRST_BUY: "request_first_buy",
    REQUIRE_FIRST_BUY_REWARD: "require_first_buy_reward",
    CHECK_PURCHASE: "check_purchase",
    RET_REQUEST_FIRST_BUY: "ret_request_first_buy",
    RET_COMMERCAIL_REWARD: "ret_commercail_reward",
    SIGN_BAR_FIGHT: "sign_bar_fight",
    ENTER_BAR_FIGHT: "enter_bar_fight",
    REQUEST_BAR_FIGHT: "request_bar_fight",
    BAR_FIGHT_NOTIFY: "bar_fight_notify",
    NEXT_WAVE: "next_wave",
    COPY_SCENE_RESULT: "copy_scene_result",
    SYNC_COPYSCENES_INFO: "sync_copyscenes_info",
    REQ_GUILD_BATTLE_INFO: "req_guild_battle_info",
    RET_GUILD_BATTLE_INFO: "ret_guild_battle_info",
    ENTER_GUILD_BATTLE: "enter_guild_battle",
    RET_ENTER_GUILD_BATTLE: "ret_enter_guild_battle",
    REQ_GUILD_BATTLE_RANK: "req_guild_battle_rank",
    RET_GUILD_BATTLE_RANK: "ret_guild_battle_rank",
    REQ_GUILD_BATTLE_MEMBER: "req_guild_battle_member",
    RET_GUILD_BATTLE_MEMBER: "ret_guild_battle_member",
    SET_GUILD_BATTLE_MEMBER: "set_guild_battle_member",
    RET_SET_GUILD_BATTLE_MEMBER: "ret_set_guild_battle_member",
    GUILD_BATTLE_GUESS: "guild_battle_guess",
    RET_GUILD_BATTLE_GUESS: "ret_guild_battle_guess",
    REQ_GUILD_SCORE_INFO: "req_guild_score_info",
    RET_GUILD_SCORE_INFO: "ret_guild_score_info",
    GUILD_BATTLE_START: "guild_battle_start",
    GUILD_BATTLE_FINISH_INFO: "guild_battle_finish_info",
    REQ_GUILD_BATTLE_STATE: "req_guild_battle_state",
    RET_GUILD_BATTLE_STATE: "ret_guild_battle_state",
    NOTICE_GUILD_BATTLE_RANK: "notice_guild_battle_rank",
    REQ_INVITE_TEAM: "req_invite_team",
    RET_INVITE_JOIN_TEAM: "ret_invite_join_team",
    REQ_JOIN_TEAM: "req_join_team",
    APPLY_JOIN_RESULT: "apply_join_result",
    UPDATE_TEAM_SETTING: "update_team_setting",
    TEAM_KICK: "team_kick",
    GET_TEAM_LIST: "get_team_list",
    LEAVE_TEAM: "leave_team",
    REQ_CHANGE_TEAM_GOAL: "req_change_team_goal",
    RANDOM_SELECT_TEAM: "random_select_team",
    ENTER_MULTI_COPY_SCENE_CONFIRM: "enter_multi_copy_scene_confirm",
    STOP_RANDOM_SELECT_TEAM: "stop_random_select_team",
    RET_ASK_CONFIRM_MULTI_COPY_SCENE: "ret_ask_confirm_multi_copy_scene",
    REQ_OTHER_TEAM: "req_other_team",
    URGE_TEAM_LEADER: "urge_team_leader",
    INVITE_JOIN_TEAM: "invite_join_team",
    REQ_INVITE_TEAM_RESULT: "req_invite_team_result",
    UPDATE_TEAM: "update_team",
    APPLY_JOIN_TEAM: "apply_join_team",
    CANCEL_APPLY_JOIN_TEAM: "cancel_apply_join_team",
    RET_GET_TEAM_LIST: "ret_get_team_list",
    UPDATE_TEAM_MEMBER: "update_team_member",
    ASK_CONFIRM_MULTI_COPY_SCENE: "ask_confirm_multi_copy_scene",
    SYNC_RANDOM_TEAM_STATE: "sync_random_team_state",
    NOTICE_URGE_TEAM_LEADER: "notice_urge_team_leader",
    UPDATE_COPYSCENE_INFO: "update_copyscene_info",
    NOTICE_COPY_SCENE_INFO: "notice_copy_scene_info",
    NOTIFY_COPY_START_INFO: "notify_copy_start_info",
    COUNT_DOWN: "count_down",
    HIT_ACTION: "hit_action",
    CHANGE_SCENE_LINE: "change_scene_line",
    REQUEST_LINE_STATE: "request_line_state",
    UPDATE_LINE_STATE: "update_line_state",
    ENTER_TELEPORT_POINT: "enter_teleport_point",
    GATHER_OTHER_PLAYER: "gather_other_player",
    UPDATE_PLAYER_MAP_INFO: "update_player_map_info",
    REQUEST_RANDOM_RANK_PVP_OPPONENT: "request_random_rank_pvp_opponent",
    RET_REQUEST_RANDOM_RANK_PVP_OPPONENT: "ret_request_random_rank_pvp_opponent",
    REQUEST_TOP_RANK_PVP_LIST: "request_top_rank_pvp_list",
    RET_REQUEST_TOP_RANK_PVP_LIST: "ret_request_top_rank_pvp_list",
    CHANGE_POTION: "change_potion",
    REQUEST_TOP_RANK_LIST: "request_top_rank_list",
    RET_TOP_RANK_LIST: "ret_top_rank_list",
    RANK_PVP_PLAYER_ATTACK: "rank_pvp_player_attack",
    RANK_PVP_OTHER_PLAYER_DIE: "rank_pvp_other_player_die",
    SYN_RANK_PVP_DATA: "syn_rank_pvp_data",
    RANK_PVP_HISTORY: "rank_pvp_history",
    RANK_PVP_START: "rank_pvp_start",
    RANK_PVP_REWARD: "rank_pvp_reward",
    RANK_PVP_CREATE_ZOMBIE_USER: "rank_pvp_create_zombie_user",
    REQUEST_RANK_PVP_DATA: "request_rank_pvp_data",
    REQUEST_RANK_PVP_HISTORY: "request_rank_pvp_history",
    TIANTI_REQ_WIN_COUNT_REWARDS: "tianti_req_win_count_rewards",
    TIANTTI_RESULT: "tiantti_result",
    REAL_PVP_REGISTER: "real_pvp_register",
    REAL_PVP_STATE: "real_pvp_state",
    OPEN_MULTI_TOWER_REWARD: "open_multi_tower_reward",
    EQUIP_INLAY: "equip_inlay",
    ENTER_SINGLE_EXP_SCENE: "enter_single_exp_scene",
    REQUEST_GUILD_REWARD: "request_guild_reward",
    ENTER_EMPTY_SCENE: "enter_empty_scene",
    REQUEST_TOWER_COPY_INFO: "request_tower_copy_info",
    RET_REQUEST_TOWER_COPY_INFO: "ret_request_tower_copy_info",
    ENTER_TOWER_COPY_INFO: "enter_tower_copy_info",
    CONTINUE_TOWER_COPY: "continue_tower_copy",
    GRANT_TOWER_REWARD: "grant_tower_reward",
    RET_GRANT_TOWER_REWARD: "ret_grant_tower_reward",
    TOWER_RESET: "tower_reset",
    RET_TOWER_RESET: "ret_tower_reset",
    TOWER_WIPE_OUT: "tower_wipe_out",
    RET_TOWER_WIPE_OUT: "ret_tower_wipe_out",
    REQUEST_SLOT_INFO: "request_slot_info",
    RET_SLOT_INFO: "ret_slot_info",
    SPIN_SLOT: "spin_slot",
    RET_SPIN_SLOT: "ret_spin_slot",
    REQUEST_SLOT_SUM_REWARD: "request_slot_sum_reward",
    RET_SLOT_SUM_REWARD: "ret_slot_sum_reward",
    REQUEST_SLOT_REWARD: "request_slot_reward",
    TUTORIAL_FINISH: "tutorial_finish",
    UNLOCK_FUNCTION_COMPLETE: "unlock_function_complete",
    START_DOWNLOAD: "start_download",
    DOWNLOAD_FINISH: "download_finish",
    RE_NAME: "re_name",
    CHANGE_SHOW_TYPE: "change_show_type",
    IMPACT_NPC: "impact_npc",
    RELIFE_PLAYER: "relife_player",
    LOGIN_MAX_COUNT: "login_max_count",
    RETRIEVE_ACCOUNT: "retrieve_account",
    REQUEST_ACTIVITY_INFO: "request_activity_info",
    REQUEST_CHANGE_PK_MODE: "request_change_pk_mode",
    RET_REQUEST_ACTIVITY_INFO: "ret_request_activity_info",
    REQUEST_DANCE_INFO: "request_dance_info",
    RET_REQUEST_DANCE_INFO: "ret_request_dance_info",
    PAUSE_PARTICIPATE_DANCE: "pause_participate_dance",
    USE_DANCE: "use_dance",
    START_PARTICIPATE_DANCE: "start_participate_dance",
    REQUEST_GUILD_BOSS: "request_guild_boss",
    RET_REQUEST_GUILD_BOSS: "ret_request_guild_boss",
    REQUEST_SIGN_30_DAY_INFO: "request_sign_30_day_info",
    RET_REQUEST_30_DAY_INFO: "ret_request_30_day_info",
    REQUEST_SIGN_WEEK_INFO: "request_sign_week_info",
    RET_REQUEST_SIGN_WEEK_INFO: "ret_request_sign_week_info",
    REQUEST_INVEST_PACK: "request_invest_pack",
    RET_REQUEST_INVEST_PACK: "ret_request_invest_pack",
    BUY_INVEST_PACK: "buy_invest_pack",
    RET_BUY_INVEST_PACK: "ret_buy_invest_pack",
    REQUIRE_INVEST_REWARD: "require_invest_reward",
    REQUEST_DAILY_BUY: "request_daily_buy",
    RET_REQUEST_DAILY_BUY: "ret_request_daily_buy",
    REQUEST_DAILY_ACTIVE: "request_daily_active",
    RET_REQUEST_DAILY_ACTIVE: "ret_request_daily_active",
    REQUIRE_DAILY_ACTIVE_REWARD: "require_daily_active_reward",
    REQUEST_RETRIEVE_INFO: "request_retrieve_info",
    REQUEST_RETRIEVE: "request_retrieve",
    RET_REQUEST_RETRIEVE_INFO: "ret_request_retrieve_info",
    REQUEST_LEVEL_PACK: "request_level_pack",
    REQUIRE_LEVEL_REWARD: "require_level_reward",
    REQ_LEVEL_REWARD: "req_level_reward",
    RECEIVE_LEVEL_REWARD: "receive_level_reward",
    RET_REQUEST_LEVEL_PACK: "ret_request_level_pack",
    RET_LEVEL_REWARD: "ret_level_reward",
    GET_LEVEL_REWARD: "get_level_reward",
    REQUIRE_VIP_INFO: "require_vip_info",
    REQUIRE_VIP_REWARD: "require_vip_reward",
    RET_REQUIRE_VIP_INFO: "ret_require_vip_info",
    RET_REQUIRE_VIP_REWARD: "ret_require_vip_reward",
    REQUEST_DOMIN_INFO: "request_domin_info",
    RET_DOMIN_INFO: "ret_domin_info",
    REQUEST_DANCE_STATE_INFO: "request_dance_state_info",
    SYNC_DANCE_STATE_INFO: "sync_dance_state_info",
    PLAY_SOCIAL_DANCE: "play_social_dance",
    AOI_SOCIAL_DANCE: "aoi_social_dance",
    UPDATE_SEX_MINI_SCORE: "update_sex_mini_score",
    COMB_VALUE_UP_TIP: "comb_value_up_tip",
    USE_DANCE_SOUND_BOX: "use_dance_sound_box",
    REQUEST_GUILD_MAP_INFO: "request_guild_map_info",
    RET_REQUEST_GUILD_MAP_INFO: "ret_request_guild_map_info",
    REQUEST_GUILD_MAP_DOMINE_TOP: "request_guild_map_domine_top",
    RET_GUILD_MAP_DOMINE_TOP: "ret_guild_map_domine_top",
    REQUEST_GUILD_MAP_REWARD: "request_guild_map_reward",
    RET_GUILD_MAP_REWARD: "ret_guild_map_reward",
    ENTER_DOMIN_PK_SCENE: "enter_domin_pk_scene",
    REQUIRE_DOMIN_REWARDS: "require_domin_rewards",
    ENTER_GUILD_BOSS_SCENE: "enter_guild_boss_scene",
    OPEN_GUILD_BOSS: "open_guild_boss",
    RET_OPEN_GUILD_BOSS: "ret_open_guild_boss",
    START_BATTLE: "start_battle",
    REQUEST_BATTLE_INFO: "request_battle_info",
    RET_BATTLE_INFO: "ret_battle_info",
    UPDATE_GUILD_DANCE_TIME: "update_guild_dance_time",
    ENTER_GUILD_CITY_SCENE: "enter_guild_city_scene",
    # names for tags that also carry their own protocol class (kept out of the
    # main block so tag_name() prints the real wire tag in logs)
    ENTER_WILD_BOSS: "enter_wild_boss",
    REQUEST_WILD_BOSS_INFO: "request_wild_boss_info",
    RET_REQUEST_WILD_BOSS_INFO: "ret_request_wild_boss_info",
    ENTER_SURVIVE_BATTLE: "enter_survive_battle",
    REQUEST_SURVIVE_TOP: "request_survive_top",
    RET_REQUEST_SURVIVE_TOP: "ret_request_survive_top",
    SURVIVE_BATTLE_FINISH: "survive_battle_finish",
    ENTER_SCUFFLE_BATTLE: "enter_scuffle_battle",
    RET_SKILL_USE: "ret_skill_use",
    RET_CHAT: "ret_chat",
    RET_OFFLINE_CHAT: "ret_offline_chat",
    AOI_UPDATE_ATTRIBUTE: "aoi_update_attribute",
    AOI_RELIFE_PLAYER: "aoi_relife_player",
    EQUIP_ENHANCE: "equip_enhance",
    TITLE_REQ_LEVEL_UP: "title_req_level_up",
    RET_TITLE_REQ_LEVEL_UP: "ret_title_req_level_up",
    GATHER_TEAM: "gather_team",
    RET_RE_NAME: "ret_re_name",
    REQ_GUILD_BATTLE_GUESS: "req_guild_battle_guess",
    REQ_GUILD_SKILL: "req_guild_skill",
    RET_REQ_GUILD_SKILL: "ret_req_guild_skill",
    GUILD_SKILL_LEVEL: "guild_skill_level",
    RET_GUILD_SKILL_LEVEL: "ret_guild_skill_level",
    REQ_GUILD_STAR: "req_guild_star",
    RET_GUILD_STAR: "ret_guild_star",
    UPDATE_GUILD_STAR: "update_guild_star",
    RET_UPDATE_GUILD_STAR: "ret_update_guild_star",
    RET_WATCH_VIDEO_INFO: "ret_watch_video_info",
}


def tag_name(tag: int) -> str:
    return TAG_NAMES.get(tag, "tag_%d" % tag)


# --- wire frame + package header -------------------------------------------

def encode_frame(tag: int, session: int, body: dict) -> bytes:
    """Build a full wire frame for a server->client message.

    Payload layout (matching the client's ProcessPack reader):
        sproto(Package{...}) || sproto(body)

    The client dispatches on the Package header:
      * HasType   -> server push, routed through NetReceiver by tag
      * HasSession-> RPC response, routed through NetSender by session id
    So responses carry ONLY the session (no type) and pushes carry ONLY
    the type (no session) — sending both makes the real client treat a
    response as a push and drop it, hanging the login flow.
    """
    if session is not None:
        pkg = {1: session}                # RPC response
    else:
        pkg = {0: tag}                    # server push
    payload = _enc.encode_object(pkg) + _enc.encode_object(body or {})
    return _enc.frame_encode(payload)


def encode_frame_raw(tag: int, body_bytes: bytes) -> bytes:
    """Wire frame for a push whose body is already sproto-encoded.

    Used to replay the captured working-server world-entry data pushes
    verbatim (server/data/dev_worldentry.json).
    """
    payload = _enc.encode_object({0: tag}) + body_bytes
    return _enc.frame_encode(payload)


class IncomingMessage:
    """Parsed client->server frame: Package header + request body."""

    __slots__ = ("type", "session", "body")

    def __init__(self, type_tag, session, body: dict) -> None:
        self.type = type_tag
        self.session = session
        self.body = body or {}

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return "IncomingMessage(type=%s(%r) session=%r body=%r)" % (
            tag_name(self.type) if self.type is not None else "?",
            self.type,
            self.session,
            self.body,
        )


def parse_frame(payload: bytes, response: bool = False,
                assume_type: int = None) -> "IncomingMessage":
    """Split an unpacked frame payload into the Package header and body.

    `response=True` decodes the body with server->client field types
    (used when parsing frames received *from* the server, e.g. in tests).
    Response frames carry no type in the Package header, so callers that
    know which request a session belongs to pass `assume_type`.
    """
    dec = _enc.Decoder(payload)
    ptype = None
    session = None
    while (tag := dec.next_tag()) is not None:
        if tag == 0:
            ptype = dec.read_integer()
        elif tag == 1:
            session = dec.read_integer()
        else:
            dec.skip_field()
    consumed = dec.pos
    body = {}
    if consumed < len(payload):
        msg_type = ptype if ptype is not None else assume_type
        if response:
            if ptype is not None:
                body = decode_push(ptype, payload[consumed:])
            else:
                body = decode_response(msg_type, payload[consumed:])
        else:
            body = decode_request(msg_type, payload[consumed:])
    return IncomingMessage(ptype, session, body)


# --- typed schema snippets --------------------------------------------------
# Per-message field type specs for decoding client requests.
# kinds: i=int, b=bool, s=string, o=nested object, ia=int array,
#        sa=string array, oa=object array
REQUEST_SPECS = {
    VISITOR: {},
    VERFIY: {0: "s", 1: "s", 2: "s"},
    SET_GUILD_BATTLE_MEMBER: {0: "ia"},   # list of member characterIds
    TITLE_REQ_LEVEL_UP: {},          # promote button: empty body
    # guild city map / domine / map-reward requests (all fire-and-forget;
    # the UI wait box closes on the ret_* push).
    REQUEST_GUILD_MAP_INFO: {},
    REQUEST_GUILD_MAP_REWARD: {0: "s"},        # GuildCaptureData id
    REQUEST_GUILD_MAP_DOMINE_TOP: {0: "s"},    # GuildCaptureData id
    OPEN_GUILD_BOSS: {0: "s"},                 # guild_boss id
    ENTER_GUILD_BOSS_SCENE: {0: "s"},          # guild_boss id
    ENTER_DOMIN_PK_SCENE: {0: "s"},            # domin building id
    ENTER_GUILD_CITY_SCENE: {0: "s"},          # GuildCaptureData id
    REQUIRE_DOMIN_REWARDS: {0: "s", 1: "i",    # domin id, resource 0/1, buyout
                            2: "b"},
    UPDATE_GUILD_DANCE_TIME: {0: "i"},
    REQUEST_GUILD_BOSS: {},
    REQUEST_DOMIN_INFO: {},
    REQUEST_DANCE_STATE_INFO: {0: "i"},  # {detail} (MissionTeamTipLogic sends it empty)
    PLAY_SOCIAL_DANCE: {0: "i", 1: "s"},       # {ServerId, danceId}
    UPDATE_SEX_MINI_SCORE: {0: "s", 1: "i"},   # {activityId, score}
    # --- registered-but-unused in the v235 client (spec kept for wire sanity):
    # use_dance_sound_box {index, x, z} — see line 934
    REAL_PVP_REGISTER: {0: "i"},             # {state}: toggle live-pvp list
    OPEN_MULTI_TOWER_REWARD: {0: "i", 1: "i"},  # {index, floor}
    EQUIP_INLAY: {0: "i", 1: "i", 2: "i", 3: "i"},  # {index1,index2,d1,d2}
    ENTER_SINGLE_EXP_SCENE: {0: "s"},        # {id}: solo EXP copy scene
    REQUEST_GUILD_REWARD: {0: "s"},          # {id}: guild welfare reward
    # enter_empty_scene {mapInfoId}: SHOP_GATE activity interior map switch
    # (ActivityPoint.cs); handled server-side like enter_new_map
    ENTER_EMPTY_SCENE: {0: "s"},
    USE_DANCE_SOUND_BOX: {0: "i", 1: "i", 2: "i"},  # {index, x, z}
    ENTER_SCUFFLE_BATTLE: {0: "s", 1: "i"},    # {scuffle ID, floor}
    ENTER_SURVIVE_BATTLE: {0: "s", 1: "i", 2: "i"},  # {id, floor, type}
    # wild boss / survive / activity / vip / account requests —
    # field shapes read from the decompiled SprotoType.request classes
    # (server previously decoded these heuristically with an empty spec)
    ENTER_WILD_BOSS: {0: "s"},                 # boss copy id (string)
    REQUEST_WILD_BOSS_INFO: {},
    REQUEST_SURVIVE_TOP: {},
    REQUEST_ACTIVITY_INFO: {0: "i"},
    REQUEST_DANCE_INFO: {0: "i"},
    REQUEST_DAILY_ACTIVE: {},
    REQUEST_DAILY_BUY: {},
    REQUEST_INVEST_PACK: {},
    REQUEST_RETRIEVE_INFO: {},
    REQUEST_SIGN_30_DAY_INFO: {},
    REQUEST_SIGN_WEEK_INFO: {},
    REQUEST_UPDATE_STORAGEPACK: {},
    REQ_OPEN_GUILD_SHOP: {},
    REQ_BUY_GUILD_GOODS: {0: "s", 1: "i"},     # {goods id, count}
    REQ_GUILD_BATTLE_INFO: {},
    REQ_GUILD_BATTLE_RANK: {},
    REQ_GUILD_BATTLE_MEMBER: {},
    REQ_GUILD_SCORE_INFO: {},
    REQ_GUILD_BATTLE_GUESS: {},
    REQ_GUILD_BATTLE_STATE: {},
    GUILD_BATTLE_GUESS: {0: "i"},
    ENTER_GUILD_BATTLE: {},
    GUILD_LOG: {},
    REQ_INVITE_TEAM_RESULT: {0: "i", 1: "i"},  # {result, memberId}
    REQUIRE_VIP_INFO: {},
    REQUIRE_VIP_REWARD: {},
    GAME_CHECK: {0: "i"},
    UPDATE_CLIENT_STATE: {0: "i", 1: "i"},
    REFRESH_ONLINE_STATE: {0: "i", 1: "i", 2: "s"},
    RETRIEVE_ACCOUNT: {0: "i"},
    LEAVE_GAME: {},
    PAUSE_PARTICIPATE_DANCE: {},
    SKILL_LEVEL_UP: {0: "s", 1: "i", 2: "i"},  # {skillId string, type, isGold}
    # violent-street PVP drop pickup: {serverId(0)} (registered client
    # request; no decompiled call site in this build)
    ASK_PICKUP_ITEM: {0: "i"},
    # server-initiated push: a visible player started dancing
    AOI_SOCIAL_DANCE: {0: "i", 1: "s"},
    # facebook_link: {facebook_id(0) s, facebook_token(1) s, id(2) s account,
    #                 key(3) s, confirm(4) i, bindType(5) i}
    FACEBOOK_LINK: {0: "s", 1: "s", 2: "s", 3: "s", 4: "i", 5: "i"},
    # facebook_unlink: {id(0) s, key(1) s, facebook_id(2) s,
    #                   facebook_token(3) s, bindType(4) i}
    FACEBOOK_UNLINK: {0: "s", 1: "s", 2: "s", 3: "s", 4: "i"},
    LOGIN: {0: "i", 1: "s", 2: "i", 3: "s", 4: "s", 5: "i", 6: "i"},
    CHARACTER_CREATE: {0: "o"},
    CHARACTER_PICK: {0: "i"},
    ENTER_MAP: {0: "s", 1: "i", 2: "i"},
    MOVE: {0: "o", 1: "b", 2: "i", 3: "i"},
    CHAT: {0: "i", 1: "s", 2: "s", 3: "i", 4: "i", 5: "ia", 6: "sa"},
    REQ_OFFLINE_CHAT: {},
    HEART_BEAT: {0: "i", 1: "i"},
    # Field types verified against the decompiled SprotoType classes in
    # analysis/SprotoType/<name>.cs (mission/goods/skill ids are STRINGS on
    # the wire; friend/mail/guild targets are character ids, not names).
    ACCEPT_MISSION: {0: "s", 1: "s"},      # missionId(string), onlineId(string)
    COMPLETE_MISSION: {0: "s", 1: "i"},    # missionId(string), parm
    ABANDON_MISSION: {0: "s", 1: "i"},     # missionId(string), parm
    UPDATE_MISISON_PARM: {0: "s", 1: "i", 2: "i"},   # dialog/survey step advance
    UPDATE_MISISON_COMPLETE: {0: "s"},              # dialog/story completion
    ASK_PICKUP_ITEM: {0: "i"},             # serverId; client never sends it
    USE_ITEM: {0: "i", 1: "i", 2: "i"},
    SELL_ITEM: {0: "i", 1: "i", 2: "i"},
    ASK_SHOP_LIST: {0: "i", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i"},
    BUY_SHOP_ITEM: {0: "s", 1: "i", 2: "i"},   # ID(string goods id), count, type
    # inventory / equipment (provisional)
    EQUIP_ITEM: {0: "i", 1: "b"},          # bag item indexId, inherit(bool)
    UNEQUIP_ITEM: {0: "i"},        # worn item indexId (10000+slot)
    EQUIP_BADGE: {0: "i", 1: "i"},   # bag badge indexId, pos
    UNEQUIP_BADGE: {0: "i"},       # worn badge indexId
    EQUIP_FASHION_ITEM: {0: "i"},  # bag fashion indexId
    UNEQUIP_FASHION_ITEM: {0: "i"},
    REQUEST_CHANGE_PK_MODE: {0: "i"},   # pk mode (0 peace, 1 all, 2 guild, 3 team)
    CHANGE_POTION: {0: "i"},   # indexId of the newly selected potion
    REQUEST_TOP_RANK_LIST: {0: "i"},   # sortType (1 fight, 2 level, 6 guild)
    REQUEST_TOP_RANK_PVP_LIST: {0: "i"},
    EQUIP_APPRAISE: {0: "i"},      # bag item indexId to appraise
    # refine: {Id(0) s, preId(1) s, curId(2) s, partId(3) i, level(4) i,
    #          safe(5) b} — see RefineUIRootLogic.OnClickRefineUpgradeBtn
    EQUIP_REFINE: {0: "s", 1: "s", 2: "s", 3: "i", 4: "i", 5: "b"},
    # equip_enhance: {indexId(0) bag item, level(1) optional target level —
    #                  EnhanceUIRootLogic.OnClickUpLevelBtn sends just the
    #                  item, OnClickAllLevelBtn sends the computed max level}
    EQUIP_ENHANCE: {0: "i", 1: "i"},
    # inherit: {indexId1(0), containerType1(1), indexId2(2), containerType2(3)}
    EQUIP_INHERT: {0: "i", 1: "i", 2: "i", 3: "i"},
    # attribute/weapon inherit:
    # {index1(0), index2(1), attribute_index1(2), attribute_index2(3)} —
    # EquipInhertRootLogic.OnClickInhertBtn sends source IndexId, target
    # IndexId and the 1-based random-attr slots (GetindexAtt index) on each.
    ATTRIBUTE_INHERT: {0: "i", 1: "i", 2: "i", 3: "i"},
    WEAPON_INHERT: {0: "i", 1: "i", 2: "i", 3: "i"},
    # badge_merge: {indexId(0) bag fragment index, nextItemId(1) target badge
    #               id STRING, count(2)} — BadgeMergeRootLogic
    BADGE_MERGE: {0: "i", 1: "s", 2: "i"},
    OPEN_ITEM_PACKAGE: {0: "i", 1: "i", 2: "i"},   # indexId, indexId2, count
    PUT_ITEM_STORAGEPACK: {0: "i"},   # backpack row indexId (client class has
                                      # ONLY this field — no count)
    TAKE_ITEM_STORAGEPACK: {0: "i"},  # storage row indexId (= item_id) echoed
                                      # back from the 550 push
    REQUEST_RANDOM_NAME: {0: "i"},  # sex
    CHANGE_ITEM_STATE: {0: "i", 1: "i"},
    # consign auction house
    CONSIGN_SALE_ITEM: {0: "i", 1: "i", 2: "i", 3: "i", 4: "i"},
    #   {indexId(0), itemCount(1), price(2), timeType(3), itemType(4)}
    CONSIGN_CANCEL_SALE: {0: "i"},
    CONSIGN_ASK_MY_ITEMS: {},
    CONSIGN_ASK_ITEMS_INFO: {0: "i", 1: "i", 2: "i", 3: "i", 4: "b",
                             5: "i", 6: "i"},
    #   {type(0), subType(1), quality(2), levelRange(3), use(4),
    #    curPage(5), profession(6)}
    CONSIGN_BUY_ITEM: {0: "i", 1: "s"},        # listing id, itemId(string)
    SKILL_USE: {0: "i", 1: "s", 2: "b", 3: "oa", 4: "i"},
    LOCAL_CHARACTER_ATTACK: {0: "i", 1: "i", 2: "s"},
    #   {characterId(0), damage(1), effinfoId(2)} after a player hit
    SELECT_PK_CHARACTER: {0: "i"},   # rank PvP challenge target (select_pk)
    ACCEPT_DAMGE: {0: "oa"},   # damges: object array of acceptdamge
    LOCAL_NPC_DIE: {0: "s", 1: "i", 2: "i", 3: "i"},  # npcid, x, z, type
    ATTACK_LOCAL_NPC: {0: "i", 1: "s"},   # npc id, skillId(string)
    RELIFE_PLAYER: {0: "b"},              # isInplace(bool)
    # client acks the skill_info push with sync_skill_info.response {isLevelUp}
    SYNC_SKILL_INFO: {0: "b"},
    # change_skill_position.request {skillId(0) string, indexPos(1) int} —
    # sent when the player drags a skill onto/off the bar
    CHANGE_SKILL_POSITION: {0: "s", 1: "i"},
    # change_skill_index.request {index(0) int} — plan 1 vs plan 2
    CHANGE_SKILL_INDEX: {0: "i"},
    # guilds (provisional)
    GUILD_CREATE: {0: "s", 1: "i", 2: "s", 3: "i"},  # name, icon, notice, cost
    GUILD_JOIN: {0: "i"},                          # guild id
    GUILD_LEAVE: {0: "i", 1: "i"},                 # characterId, isCancel
    GUILD_KICK: {0: "i"},                          # member characterId
    GUILD_JOB_CHANGE: {0: "i", 1: "i"},           # member id, job
    GUILD_APPROVE_RESVERVE: {0: "i", 1: "i"},     # char id, approve(1)/deny(0)
    GUILD_REQ_LIST: {0: "i", 1: "i"},             # characterId, curPage
    GUILD_REQ_INFO: {0: "i"},                     # characterId
    REQ_GUILD_NOTICE: {0: "s"},                    # notice text (setter)
    REQ_GUILD_MEMBER_INFO: {0: "i"},              # guildId
    REQ_SETING_GUILD_APPRO: {0: "i", 1: "b"},     # guildId, isNeedAppro
    GUILD_DONATE: {0: "s"},                        # GuildDonateData.ID (string)
    GUILD_SKILL_LEVEL: {0: "i"},                   # guildSkillType
    REQ_GUILD_SKILL: {},
    GUILD_INVITE: {0: "i"},                        # target characterId
    REQ_GUILD_STAR: {},
    UPDATE_GUILD_STAR: {0: "s"},                   # GuildStarData.ID (string)
    SEARCH_GUILD: {0: "s", 1: "i", 2: "i"},        # name, guildId, rank
    # teams / multi-copy (field layouts from SprotoType/*.cs)
    REQ_INVITE_TEAM: {0: "i", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i"},
    RET_INVITE_JOIN_TEAM: {0: "i", 1: "i"},       # invitee's reply {ok, id}
    REQ_JOIN_TEAM: {0: "i", 1: "b"},              # teamid, isapply
    APPLY_JOIN_RESULT: {0: "i", 1: "i"},          # characterId, isAgree
    UPDATE_TEAM_SETTING: {0: "i"},                # isVerfiy
    TEAM_KICK: {0: "i"},                          # member characterId
    GET_TEAM_LIST: {0: "s"},                      # goalId
    GATHER_TEAM: {},                             # empty request; client never sends it
    LEAVE_TEAM: {0: "i", 1: "i"},                 # teamid, characterId
    REQ_CHANGE_TEAM_GOAL: {0: "s", 1: "i", 2: "i", 3: "i", 4: "i"},
    RANDOM_SELECT_TEAM: {0: "s", 1: "i"},         # goal id, goal type
    ENTER_MULTI_COPY_SCENE_CONFIRM: {0: "s", 1: "i", 2: "b"},
    STOP_RANDOM_SELECT_TEAM: {0: "s", 1: "i"},
    RET_ASK_CONFIRM_MULTI_COPY_SCENE: {0: "i", 1: "i"},  # session, state
    REQ_OTHER_TEAM: {0: "i"},                     # target characterId
    URGE_TEAM_LEADER: {},
    # friends (provisional)
    ADD_FRIEND: {0: "i", 1: "i"},          # characterId, type
    DEL_FRIEND: {0: "i", 1: "i"},          # characterId, type
    REQUEST_UPDATE_FRIEND_USEINFO: {0: "i", 1: "i"},  # characterId, type (0 friend, 1 enemy)
    ASK_CHARACTER_INFO: {0: "i"},          # characterId
    APPROVE_RESVERVE_FRIEND: {0: "i", 1: "i"},  # requester characterId, isAgree (0 refuse, 1 agree)
    REQ_RANDOM_ONLINE_CHARACTER_LIST: {0: "i"},   # characterId (unused by the client)
    SEARCH_ONLINE_CHARACTER_BY_NAME: {0: "s"},    # name
    # mail (provisional)
    SEND_MAIL: {0: "i", 1: "s", 2: "s"},   # receiveId(int), title, body
    MAIL_OPERATION: {0: "i", 1: "i"},       # mail id, op (0 read, 1 collect, 2 delete)
    # daily / sign-in
    REQUEST_DAILY_MISSION: {},
    REFRESH_ONLINE_MISISON: {},   # fire-and-forget; no client response class
    SIGN_WEEK: {0: "i"},
    SIGN_30_DAY: {0: "i"},
    # mounts
    REQUEST_MOUNT_INFO: {},
    MOUNT_EQUIP: {0: "s"},         # mount ID (string)
    MOUNT_UNEQUIP: {0: "s"},       # mount ID (string)
    USE_MOUNT: {},                 # no fields: ride the equipped mount
    MOUNT_USE_COLOR: {0: "s", 1: "s"},   # mount ID, color ID (strings)
    CHANGE_MOUNT_STATE: {0: "s"},        # mount ID (string)
    UNUSE_MOUNT: {},
    BUY_CAR_SHOP: {0: "s"},        # mountId (string)
    # copy scenes / dungeons (provisional)
    ENTER_COPY_SCENE: {0: "s", 1: "b"},        # mapInfoId(string), reaminItem
    LEAVE_COPY_SCENE: {},
    SINGLE_COPY_SCENE_NPC_DIE: {0: "i", 1: "s", 2: "i", 3: "i", 4: "i"},
    ASK_COPYSCENES_INFO: {},
    COPY_SWIPE_OUT: {0: "s", 1: "b"},          # copyInfoId(string), reaminItem
    # server-initiated single-copy refresh; the client decodes the push with
    # this request class (field 0 = copyscene_info object, no response tag)
    UPDATE_COPYSCENE_INFO: {0: "o"},
    USE_SKILL_BUFF: {0: "oa"},                 # List<buff> {id, effinfoId}
    CAR_CHASE_RESULT: {0: "b", 1: "i", 2: "s"},  # state, param1(time), param2(text)
    WATCH_VIDEO_INFO: {0: "i"},                # state (0 = ad finished)
    BUY_BIG_PACK: {0: "s"},                    # pack ID (BigPackageData/DailyBuyData)
    REQUEST_BIG_PACK: {},                    # no fields; server pushes the pack list
    REQUEST_SPECIAL_BIG_PACK: {},            # no fields; server pushes the pack list
    REQUEST_FIRST_BUY: {},                   # no fields; server pushes 647
    REQUIRE_FIRST_BUY_REWARD: {0: "s"},      # first-buy reward pack ID
    CHECK_PURCHASE: {0: "s", 1: "s", 2: "s", 3: "s"},
    # server-initiated pushes (decoded client-side with these request classes)
    RET_REQUEST_BIG_PACK: {0: "s", 1: "i", 2: "i", 3: "oa"},   # ID,state,end_time,map<string,special_big_pack>
    RET_SPECIAL_BIG_PACK: {0: "oa"},         # map<string, special_big_pack>
    RET_REQUEST_FIRST_BUY: {0: "s", 1: "i"}, # {ID, state}
    RET_COMMERCAIL_REWARD: {0: "oa", 1: "i", 2: "i", 3: "s",
                            4: "s", 5: "s", 6: "s", 7: "i"},
    SIGN_BAR_FIGHT: {0: "s"},              # activity ID
    ENTER_BAR_FIGHT: {0: "s"},             # activity ID
    REQUEST_BAR_FIGHT: {},
    START_BATTLE: {},                      # empty request (scene managers)
    REQUEST_BATTLE_INFO: {},               # empty request (2s poll)
    ENTER_NEW_MAP: {0: "s"},                    # map id
    CHANGE_SCENE_LINE: {0: "i"},
    REQUEST_LINE_STATE: {},             # empty: MapUIRootLogic sends no body
    ENTER_TELEPORT_POINT: {0: "i", 1: "i", 2: "i", 3: "i"},  # x, y, z, index
    GATHER_OTHER_PLAYER: {0: "i"},              # characterId (fire-and-forget)
    UPDATE_PLAYER_MAP_INFO: {0: "i"},           # characterId
    # rank pvp (provisional)
    REQUEST_RANDOM_RANK_PVP_OPPONENT: {},
    RANK_PVP_PLAYER_ATTACK: {0: "i", 1: "i"},   # characterId, damage
    RANK_PVP_OTHER_PLAYER_DIE: {},
    REQUEST_RANK_PVP_DATA: {},
    REQUEST_RANK_PVP_HISTORY: {},
    TIANTI_REQ_WIN_COUNT_REWARDS: {0: "i"},   # index
    # tower (provisional)
    REQUEST_TOWER_COPY_INFO: {},
    ENTER_TOWER_COPY_INFO: {0: "i"},
    CONTINUE_TOWER_COPY: {},
    STOP_LEAVE_COPY: {},                  # empty C2S (tower retry / next floor)
    GRANT_TOWER_REWARD: {0: "i", 1: "i"},
    TOWER_RESET: {},
    TOWER_WIPE_OUT: {0: "i"},
    # slot machine
    REQUEST_SLOT_INFO: {},
    SPIN_SLOT: {0: "s"},           # slot ID (string)
    REQUEST_SLOT_SUM_REWARD: {},
    REQUEST_SLOT_REWARD: {0: "s"},   # slot win uuid (string)
    # misc
    TUTORIAL_FINISH: {0: "i"},
    UNLOCK_FUNCTION_COMPLETE: {0: "s", 1: "i"},  # function id string + flag
    RE_NAME: {0: "s"},
    CHANGE_SHOW_TYPE: {0: "i"},
    IMPACT_NPC: {0: "i"},
    START_DOWNLOAD: {},
    DOWNLOAD_FINISH: {},
    # welfare / level rewards
    REQUEST_RETRIEVE: {0: "s", 1: "i"},   # retrieve activity ID + PriceType
    REQUEST_LEVEL_PACK: {},
    REQUIRE_LEVEL_REWARD: {0: "s"},   # level-pack reward ID
    REQ_LEVEL_REWARD: {},
    RECEIVE_LEVEL_REWARD: {0: "s", 1: "i"},  # reward ID + index 0..3
    # welfare: invest / daily active (ID strings; fire-and-forget pushes)
    BUY_INVEST_PACK: {0: "s"},
    REQUIRE_INVEST_REWARD: {0: "s"},
    REQUIRE_DAILY_ACTIVE_REWARD: {0: "s"},
}

# Server->client response field specs (used by tests / client-side parsing).
RESPONSE_SPECS = {
    VISITOR: {0: "s", 1: "s", 2: "i"},
    VERFIY: {0: "i", 1: "i", 2: "oa", 3: "s", 4: "i", 5: "s", 6: "s", 7: "i"},
    # facebook_link/unlink responses: {state(0), id/bindType(1)}
    FACEBOOK_LINK: {0: "i", 1: "s"},
    FACEBOOK_UNLINK: {0: "i", 1: "i"},
    LOGIN: {0: "i", 1: "s", 2: "s", 3: "i"},
    UPDATE_GAME_SERVER: {2: "oa"},
    CHARACTER_LIST: {0: "oa"},
    CHARACTER_CREATE: {0: "o", 1: "i"},
    CHARACTER_PICK: {0: "i"},
    MAP_READY: {},
    # enter_map response (legacy request path): {character(0)}; the PUSH
    # variant (no session) is {mapInfoId(0), line_index(1), line_count(2)}
    # and is decoded via PUSH_SPECS (the client's enter_map.request class).
    ENTER_MAP: {0: "o"},
    HEART_BEAT: {0: "i", 1: "i"},
    # provisional (see server/economy.py for the field layout notes)
    ACCEPT_MISSION: {0: "i"},
    COMPLETE_MISSION: {0: "i"},
    ABANDON_MISSION: {0: "i"},
    RET_ACCEPT_MISSION: {0: "s", 1: "i", 2: "i",
                         3: "o"},  # + ownmission (v235 Handler needs field3)
    RET_COMPLETE_MISSION: {0: "s", 1: "i"},        # missionId s, ret
    RET_ABANDON_MISSION: {0: "s", 1: "i"},         # missionId s, ret
    SYNC_MISSION: {0: "oa"},
    RET_USE_ITEM: {0: "i", 1: "i"},
    # update_item push body: {containertype(0) i, indexId(1) i, gameitem(2) o}
    UPDATE_ITEM: {0: "i", 1: "i", 2: "o"},
    SYNC_BACKPACK_ITEM: {0: "oa"},
    RET_ASK_SHOP_LIST: {0: "i", 1: "i", 2: "i", 3: "oa", 4: "i"},
    RET_BUY_SHOP_ITEM: {0: "i", 1: "o", 2: "i", 3: "i"},
    # consign auction house (all four are server pushes; the request session
    # gets a bare {0:state} ack).  ret_consign_ask_my_items / _items_info
    # field 0 is a map<listingId, consign_item> (consecutive obj array keyed
    # by each consign_item.id), decoded as "oa".
    RET_CONSIGN_SALE_ITEM: {0: "i", 1: "i", 2: "o", 3: "i"},
    RET_CONSIGN_CANCEL_SALE: {0: "i", 1: "i"},
    RET_CONSIGN_ASK_MY_ITEMS: {0: "oa", 1: "i", 2: "i"},
    RET_CONSIGN_ASK_ITEMS_INFO: {0: "oa", 1: "i", 2: "i", 3: "i", 4: "i"},
    RET_CONSIGN_BUY_ITEM: {0: "i", 1: "i", 2: "s"},
    EQUIP_ITEM: {0: "i"},
    UNEQUIP_ITEM: {0: "i"},
    EQUIP_BADGE: {0: "i"},
    UNEQUIP_BADGE: {0: "i"},
    EQUIP_FASHION_ITEM: {0: "i"},
    UNEQUIP_FASHION_ITEM: {0: "i"},
    EQUIP_APPRAISE: {0: "i"},
    # equip_refine.response: {state(0) i, partId(1) i, level(2) i,
    #                         allstar(3) i optional}
    EQUIP_REFINE: {0: "i", 1: "i", 2: "i", 3: "i"},
    EQUIP_INHERT: {0: "i", 1: "i", 2: "i", 3: "o", 4: "o"},  # state, c1, c2, item1, item2
    ATTRIBUTE_INHERT: {0: "i"},  # {state} (0 success / 2 invalid / 3 no gold)
    WEAPON_INHERT: {0: "i"},
    BADGE_MERGE: {0: "i"},
    RET_OPEN_ITEM_PACKAGE: {0: "oa"},   # items(0): List<item>
    RET_REQUEST_UPDATE_STORAGEPACK: {0: "oa"},
    REQUEST_RANDOM_NAME: {0: "s"},
    SYNC_BADGEPACK_ITEM: {0: "oa"},
    SYNC_FASHION_BACKPACK_ITEM: {0: "oa"},
    SYNC_ITEM_PACK: {0: "oa"},
    RET_SKILL_USE: {0: "i", 1: "i", 2: "s"},  # sendderId, targetId, skillId(str)
    # sync_skill_info: the client reads tag 0 as map<string, skill_info> —
    # an OBJECT ARRAY of skill_info blobs (key taken from v.skillId)
    SYNC_SKILL_INFO: {0: "oa"},
    # request-only tags: the client decodes every frame with the REQUEST
    # class (NetReceiver SetRequest), so the reply shapes mirror REQUEST_SPECS.
    CHANGE_SKILL_POSITION: {0: "s", 1: "i"},
    CHANGE_SKILL_INDEX: {0: "i"},
    SHOW_DAMAGE_BOARD: {0: "oa"},  # damges: object array of acceptdamge
    DROP_ITEM_INFO: {0: "i", 1: "i", 2: "i", 3: "i", 4: "o", 7: "i"},
    # notice (529) push: the client's notice_handler adds a scrolling
    # announcement (NoticeLogic.AddNotifyData(notice, repeate))
    NOTICE: {0: "s", 1: "b"},
    # car_copy_result (608): server opens the CarRewardPageRootLogic
    # (SprotoType.car_copy_result.request): win(b), items([item]), rankPos1,
    # rankPos2, parm (= run time), new_record, id (= copy id string)
    CAR_COPY_RESULT: {0: "b", 1: "oa", 2: "i", 3: "i", 4: "i", 5: "i",
                      6: "s"},
    # login_max_count (578): EMPTY push (client's request has no fields); the
    # notice_handler shows the "#{200063}" too-many-players string
    LOGIN_MAX_COUNT: {},
    AOI_UPDATE_ATTRIBUTE: {0: "o"},  # character_aoi_attribute blob
    # world-room / AOI pushes (the client decodes each push with the *request*
    # class of the same name; the wire kinds below come from the decompiled
    # SprotoType classes).
    AOI_UPDATE_MOVE: {0: "o"},                 # movement blob
    AOI_STOP_MOVE: {0: "o"},                   # movement blob
    AOI_REMOVE: {0: "i"},                      # characterId
    AOI_RELIFE_PLAYER: {0: "o"},               # character_aoi blob
    HIT_ACTION: {0: "i", 1: "i", 2: "s"},      # characterId, hurtId, hit anim
    NOTICE_RELIFE_PLAYER: {0: "i", 1: "i", 2: "s", 3: "i", 4: "s"},
    # team pushes
    APPLY_JOIN_TEAM: {0: "o"},                 # teammember blob
    ASK_CONFIRM_MULTI_COPY_SCENE: {0: "s", 1: "i", 2: "i"},
    CANCEL_APPLY_JOIN_TEAM: {0: "i"},
    INVITE_JOIN_TEAM: {0: "i", 1: "o", 2: "s"},
    RET_GET_TEAM_LIST: {0: "oa"},              # team object array
    SYNC_RANDOM_TEAM_STATE: {0: "i", 1: "s", 2: "i"},
    UPDATE_TEAM: {0: "o"},                     # team blob
    UPDATE_TEAM_MEMBER: {0: "i", 1: "o"},
    NOTICE_URGE_TEAM_LEADER: {0: "s", 1: "i"},
    NOTICE_COPY_SCENE_INFO: {0: "s", 1: "i", 2: "i", 3: "i", 4: "i", 5: "i"},
    MAIN_PLAYER_CREATE: {0: "o", 1: "o"},      # character blob + movement blob
    # real-time pvp / rank-pvp pushes
    REAL_PVP_STATE: {},
    RANK_PVP_CREATE_ZOMBIE_USER: {0: "o"},
    RANK_PVP_HISTORY: {0: "sa"},
    NOTICE_GUILD_BATTLE_RANK: {0: "i"},
    GUILD_BATTLE_FINISH_INFO: {0: "o"},   # guild_battle_score_info blob
    RET_CHAT: {0: "oa"},            # List<chat_item>
    RET_OFFLINE_CHAT: {0: "oa"},    # List<chat_item>
    # WIRE tags (client sync_common_data.request decode; tag 1 is deprecated):
    #   serverTime(0) time_offset(2) daily_mission_refresh_time(3) pvp_scale(4)
    #   func_info(9, map) push(10) guildId(11) seed(12) server_level(13)
    #   start_time(14)
    SYNC_COMMON_DATA: {0: "i", 2: "i", 3: "i", 4: "i", 9: "om", 10: "i",
                       11: "i", 12: "i", 13: "i", 14: "i"},
    RET_GUILD_CREATE: {0: "o", 1: "i"},        # guild_info obj, state
    RET_GUILD_JOIN: {0: "i"},                  # guildId
    RET_GUILD_LEAVE: {0: "i", 1: "i"},         # guildId, dismissTime
    RET_GUILD_KICK: {0: "i", 1: "b"},          # characterId, state bool
    RET_GUILD_REQ_LIST: {0: "oa", 1: "ia", 2: "i", 3: "i", 4: "i"},
    RET_GUILD_REQ_INFO: {0: "o", 1: "oa", 2: "i", 3: "b", 4: "i"},
    RET_GUILD_APPROVE_RESVERVE: {0: "i", 1: "i", 2: "b"},
    RET_GUILD_JOB_CHANGE: {0: "i", 1: "i", 2: "b"},  # characterId, job, state
    RET_GUILD_MEMBER_INFO: {0: "oa"},
    RET_OPEN_GUILD_SHOP: {0: "i", 1: "oa"},
    RET_BUY_GUILD_GOODS: {0: "s", 1: "i", 2: "i", 3: "i"},
    RET_GUILD_LOG: {0: "sa"},
    RET_GUILD_DONATE: {0: "i", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i"},
    RET_SEARCH_GUILD: {0: "o", 1: "i"},
    GUILD_INVITE_ACCEPT: {0: "s", 1: "i", 2: "s"},  # inviter name, guildId, guildName
    RET_REQ_GUILD_SKILL: {0: "oa"},
    RET_GUILD_SKILL_LEVEL: {0: "i", 1: "i", 2: "i", 3: "i"},
    RET_GUILD_STAR: {0: "oa"},
    RET_UPDATE_GUILD_STAR: {0: "oa"},
    SYNC_GUILD_NEW_MEMBER: {0: "o"},     # guild_member_info blob
    # ret_add_friend / notice_add_friend: ONE friend_info object at tag 0
    RET_ADD_FRIEND: {0: "o"},
    NOTICE_ADD_FRIEND: {0: "o"},
    # be_deleted_friend / ret_del_friend: characterId integer at tag 0
    RET_DEL_FRIEND: {0: "i"},
    BE_DELETED_FRIEND: {0: "i"},
    # syn_friend_info: ONE friend_info object at tag 0, not an array
    SYN_FRIEND_INFO: {0: "o"},
    # ret_request_update_friend_useinfo: friend_list is a map<long, friend_info>
    # keyed by friendId (client read_map), decoded as an object array; type(1)
    # echoes the request's type (0=friend list, 1=enemy list)
    RET_REQUEST_UPDATE_FRIEND_USEINFO: {0: "oa", 1: "i"},
    RET_RANDOM_ONLINE_CHARACTER_LIST: {0: "oa"},
    RET_SEARCH_ONLINE_CHARACTER_BY_NAME: {0: "oa"},
    # mail_update wire tags per the client's encode/decode: title(3),
    # senderTime(4), receiveId(5), readTime(6), context(7), mailState(8),
    # sortTime(9), items(10 map), expireday(11). Tag 2 is unused on the wire.
    MAIL_UPDATE: {0: "i", 1: "i", 3: "s", 4: "i", 5: "i", 6: "i",
                   7: "s", 8: "i", 9: "i", 11: "i"},
    # send_mail_box has ONLY a request class (field 0 string); the client
    # decodes every 284 frame with it, so the reply must be string-shaped.
    SEND_MAIL_BOX: {0: "s"},
    MAIL_DELETE: {0: "i"},
    SEND_DAILY_MISSION: {0: "o"},
    # daily-mission progress pushes ride the client's REQUEST classes
    # (NetReceiver: SetRequest at 523/524, MissionManager.SetMissionParam is
    # 1-based -> stored index-1).
    SET_MISSION_STATE: {0: "s", 1: "i"},
    SET_MISSION_PARAM: {0: "s", 1: "i", 2: "i"},
    GRANT_DAILY_MISSION_REWARD: {0: "oa"},
    SHOW_REWARD_ITEMS_TIPS: {0: "oa"},
    # sign-in pushes are decoded by the client's REQUEST classes:
    # ret_sign_week/ret_sign_30_day/ret_request_*_info (guid 1 = sign state
    # today is a BOOLEAN, and the 30-day body carries replenish/sys fields).
    RET_SIGN_WEEK: {0: "i", 1: "b"},
    RET_SIGN_30_DAY: {0: "i", 1: "i", 2: "i", 3: "b", 4: "b", 5: "i", 6: "s"},
    RET_MOUNT_INFO: {0: "oa"},        # mount_info: map<string, mount>
    RET_MOUNT_EQUIP: {0: "oa", 1: "s"},   # mount_info, ID
    RET_MOUNT_USE_COLOR: {0: "oa", 1: "s", 2: "s"},  # mount_info, mountId, colorId
    RET_BUY_CAR_SHOP: {0: "s", 1: "i"},   # mountId s, state
    # enter_copy_scene has NO response class on the client: the one-way
    # request is answered with a session-less push burst (npc_create via 509,
    # count_down 553, notice_money_copy_reward 615), never a tag-107 frame.
    ENTER_COPY_SCENE: None,
    REQUEST_RANK_PVP_HISTORY: None,     # one-way: reply is the 546 push
    # copy_scene_result is a server PUSH decoded by the client's REQUEST class
    # {subType(0), id(1 STRING), win(2 bool), gradeFlag(3), grade(4),
    # items(5 List<item>), swipe(6), parm(7), type(8)}.
    COPY_SCENE_RESULT: {0: "i", 1: "s", 2: "b", 3: "i", 4: "i", 5: "oa",
                        6: "i", 7: "i", 8: "i"},
    NEXT_WAVE: {0: "i"},
    COUNT_DOWN: {0: "i"},
    # ret_request_random_rank_pvp_opponent (542): {opponentNum(0),
    # characters(1)=List<character_look>, rankPos(2)=List<int>}
    RET_REQUEST_RANDOM_RANK_PVP_OPPONENT: {0: "i", 1: "oa", 2: "ia"},
    RET_REQUEST_TOP_RANK_PVP_LIST: {0: "i", 1: "i", 2: "oa"},  # curPage, maxPage, sort_items
    RET_TOP_RANK_LIST: {0: "oa", 1: "i"},   # sort_items, sortType
    # syn_rank_pvp_data (541): {combValue,times,rankPos,bestRankPos,rewards,
    # preRankPos,winCount,winRewards} — push decoded via that request class
    SYN_RANK_PVP_DATA: {0: "i", 1: "i", 2: "i", 3: "i", 4: "i",
                        5: "i", 6: "i", 7: "i"},
    RANK_PVP_START: {},                     # empty request (scene trigger)
    RANK_PVP_REWARD: {0: "i", 1: "i"},
    # tiantti_result (551): {win(0) b, items(1) oa, rankPos1(2), rankPos2(3),
    # bestRankPos(4)} — the client shows the win/fail UI from these
    TIANTTI_RESULT: {0: "b", 1: "oa", 2: "i", 3: "i", 4: "i"},
    # tianti_req_win_count_rewards (157) ack: {state(0), gold(1)}
    TIANTI_REQ_WIN_COUNT_REWARDS: {0: "i", 1: "i"},
    RET_REQUEST_TOWER_COPY_INFO: {0: "o", 2: "oa"},   # tower_info, special rewards
    RET_GRANT_TOWER_REWARD: {0: "i", 1: "i", 2: "oa", 3: "o", 4: "oa"},
    RET_TOWER_RESET: {0: "b"},         # state bool
    RET_TOWER_WIPE_OUT: {0: "o"},      # tower_info
    RET_SLOT_INFO: {0: "o", 1: "oa", 2: "oa"},   # slot_info, slot_datas, slot_items
    RET_SPIN_SLOT: {0: "o", 1: "oa"},  # slot_info, slot_items
    RET_SLOT_SUM_REWARD: {0: "oa", 1: "i"},  # items, sumNum
    UPDATE_LINE_STATE: {0: "s", 1: "i", 2: "ia"},  # mapInfoId, line_count, line_states
    SYNC_COPYSCENES_INFO: {0: "oa"},
    # world / npc push shapes (nested objects ride the request classes)
    AOI_ADD: {0: "o"},              # character_aoi
    NPC_CREATE: {0: "o"},           # npc_attribute
    START_ENTER_GAME: {0: "i"},     # state
    UPDATE_COPYSCENE_INFO: {0: "o"},  # copyscene_info
    NOTIFY_COPY_START_INFO: {0: "i", 1: "i", 2: "i", 3: "i"},  # end_time,type,wave_time,curWave
    COMB_VALUE_UP_TIP: {0: "i", 1: "i"},   # gear-up overlay {current, next}
    COPY_SWIPE_OUT: {0: "s", 1: "b"},
    USE_SKILL_BUFF: {},          # request-only: an int ack on List<buff> desyncs
    CAR_CHASE_RESULT: {0: "b", 1: "i", 2: "s"},
    WATCH_VIDEO_INFO: {0: "i"},
    SYNC_WATCH_VIDEO_INFO: {0: "i", 1: "i", 2: "i"},  # cur, max, every (world-entry ad counter sync)
    REAL_PVP_START: {},
    APPLY_JOIN_STATE: {0: "i", 1: "i"},       # teamid, isAgree
    UPDATE_QUEUE_RANK: {0: "i", 1: "i"},      # rank, remain_time
    ASK_CONFIRM: {0: "i", 1: "s", 2: "i", 3: "i"},  # type, id, parm1, param2
    NOTIFY_CONFIRM_STATE: {0: "i", 1: "i"},   # characterId, state
    RANDOM_SELECT_OK: {0: "s", 1: "i"},       # id, type1
    SAMPLE_COPY_RESULT: {0: "b", 1: "i"},     # win, type
    NOTICE_MONEY_COPY_REWARD: {0: "oa"},      # items
    GRANT_ACTIVITY_REWARD: {0: "i", 1: "i", 2: "b", 3: "oa", 4: "o",
                            5: "s", 6: "oa"}, # type,state,win,items,battle_info,ID,items2
    SEND_ESCORT_INFO: {0: "i", 1: "i", 2: "s"},  # npcid, lineIndex, mapInfoId
    SEND_DIALOG_NOTIFY: {0: "i", 1: "s"},     # type, key
    SAMPLE_ACTIVITY_RESULT: {0: "b", 1: "i", 2: "s"},  # win, type, id
    SHOW_PLAYER_DAMAGE_BOARD: {0: "i", 1: "i"},  # id, hp
    RET_RE_NAME: {0: "s", 1: "i"},       # newName s, state
    RET_WATCH_VIDEO_INFO: {0: "i", 1: "i", 2: "i", 3: "i"},  # cur, max, every, state
    BUY_BIG_PACK: {0: "s"},
    RET_REQUEST_BIG_PACK: {0: "s", 1: "i", 2: "i", 3: "oa"},
    RET_SPECIAL_BIG_PACK: {0: "oa"},
    RET_REQUEST_FIRST_BUY: {0: "s", 1: "i"},
    RET_COMMERCAIL_REWARD: {0: "oa", 1: "i", 2: "i", 3: "s",
                            4: "s", 5: "s", 6: "s", 7: "i"},
    SIGN_BAR_FIGHT: {0: "s"},
    ENTER_BAR_FIGHT: {0: "s"},
    REQUEST_BAR_FIGHT: {0: "i"},
    BAR_FIGHT_NOTIFY: {0: "s"},          # server push: {id}
    ENTER_NEW_MAP: {0: "i"},
    CHANGE_SCENE_LINE: {0: "i"},
    ENTER_TELEPORT_POINT: {0: "i"},
    UPDATE_PLAYER_MAP_INFO: {0: "i", 1: "s", 2: "o"},  # state, mapid, pos
    RET_REQUEST_WILD_BOSS_INFO: {0: "oa"},       # activity_info map keyed by ID
    RET_REQUEST_SURVIVE_TOP: {0: "oa", 1: "i", 2: "i", 3: "i"},  # score_infos, my_rank, my_score, end_time
    SURVIVE_BATTLE_FINISH: {0: "s"},   # push: {info} rendered via GetServerDictionaryString
    RET_BATTLE_INFO: {0: "o", 1: "i"},       # {battle_info, type(4=bar fight)}
    # title promote reply: {title_level(0), title_exp(1)} — decoded by the
    # client's SprotoType.ret_title_req_level_up.request class
    RET_TITLE_REQ_LEVEL_UP: {0: "i", 1: "i"},
    RET_GUILD_BATTLE_INFO: {0: "o"},   # guild_battle_info object
    RET_ENTER_GUILD_BATTLE: {0: "i"},
    RET_GUILD_BATTLE_RANK: {0: "oa"},  # guild_info list
    RET_GUILD_BATTLE_MEMBER: {0: "oa"},  # guild_member_info list
    RET_SET_GUILD_BATTLE_MEMBER: {0: "i"},
    RET_GUILD_BATTLE_GUESS: {0: "i"},      # guildId
    RET_GUILD_SCORE_INFO: {0: "o"},     # guild_battle_score_info object
    GUILD_BATTLE_START: {},
    RET_GUILD_BATTLE_STATE: {0: "o"},   # guild_battle_info object
    # login-time info burst — list/object payloads matching the client's
    # SprotoType decode switch order (see handlers.h_info_burst)
    RET_REQUEST_ACTIVITY_INFO: {0: "oa"},
    RET_REQUEST_DANCE_INFO: {0: "s", 1: "oa", 2: "i"},
    RET_REQUEST_GUILD_BOSS: {0: "oa", 2: "i", 3: "o", 4: "oa"},
    # field 3 = dance_state_info: the guild's selected dance slot (parm) and
    # window state, fed to GuildActivityRootLogic's guild-dance line.
    RET_REQUEST_30_DAY_INFO: {0: "i", 1: "i", 2: "i", 3: "b", 4: "b", 5: "i",
                              6: "s"},
    RET_REQUEST_SIGN_WEEK_INFO: {0: "i", 1: "b", 2: "b"},
    RET_REQUEST_INVEST_PACK: {0: "oa"},
    RET_BUY_INVEST_PACK: {0: "oa"},
    RET_REQUEST_DAILY_BUY: {0: "oa"},
    RET_REQUEST_DAILY_ACTIVE: {0: "oa", 1: "oa", 2: "i"},
    RET_REQUEST_RETRIEVE_INFO: {0: "oa"},
    RET_REQUEST_LEVEL_PACK: {0: "oa"},
    RET_LEVEL_REWARD: {0: "oa"},
    GET_LEVEL_REWARD: {0: "oa", 1: "oa"},
    RET_REQUIRE_VIP_INFO: {0: "o"},
    RET_REQUIRE_VIP_REWARD: {0: "o"},
    RET_DOMIN_INFO: {0: "oa", 1: "oa"},
    SYNC_DANCE_STATE_INFO: {0: "i", 1: "i", 2: "oa"},
    START_PARTICIPATE_DANCE: {0: "s", 1: "oa"},
    USE_DANCE: {0: "s"},
    RET_REQUEST_GUILD_MAP_INFO: {0: "oa"},
    RET_GUILD_MAP_DOMINE_TOP: {0: "oa", 1: "oa", 2: "i", 3: "i", 4: "i",
                              5: "i"},
    RET_GUILD_MAP_REWARD: {0: "s", 1: "i"},
    RET_OPEN_GUILD_BOSS: {0: "b", 1: "o"},
}


# Requests whose typed response body is registered under the ret_* tag.
RESPONSE_ALIASES = {
    UPDATE_GAME_SERVER: UPDATE_GAME_SERVER,
    ACCEPT_MISSION: RET_ACCEPT_MISSION,
    COMPLETE_MISSION: RET_COMPLETE_MISSION,
    ABANDON_MISSION: RET_ABANDON_MISSION,
    USE_ITEM: RET_USE_ITEM,
    ASK_SHOP_LIST: RET_ASK_SHOP_LIST,
    BUY_SHOP_ITEM: RET_BUY_SHOP_ITEM,
    OPEN_ITEM_PACKAGE: RET_OPEN_ITEM_PACKAGE,
    REQUEST_UPDATE_STORAGEPACK: RET_REQUEST_UPDATE_STORAGEPACK,
    GUILD_CREATE: RET_GUILD_CREATE,
    GUILD_JOIN: RET_GUILD_JOIN,
    GUILD_LEAVE: RET_GUILD_LEAVE,
    GUILD_KICK: RET_GUILD_KICK,
    GUILD_JOB_CHANGE: RET_GUILD_JOB_CHANGE,
    GUILD_DONATE: RET_GUILD_DONATE,
    GUILD_SKILL_LEVEL: RET_GUILD_SKILL_LEVEL,
    REQ_GUILD_SKILL: RET_REQ_GUILD_SKILL,
    REQ_OPEN_GUILD_SHOP: RET_OPEN_GUILD_SHOP,
    REQ_BUY_GUILD_GOODS: RET_BUY_GUILD_GOODS,
    REQ_GUILD_STAR: RET_GUILD_STAR,
    UPDATE_GUILD_STAR: RET_UPDATE_GUILD_STAR,
    SEARCH_GUILD: RET_SEARCH_GUILD,
    GUILD_REQ_INFO: RET_GUILD_REQ_INFO,
    ADD_FRIEND: RET_ADD_FRIEND,
    DEL_FRIEND: RET_DEL_FRIEND,
    REQUEST_UPDATE_FRIEND_USEINFO: RET_REQUEST_UPDATE_FRIEND_USEINFO,
    REQ_RANDOM_ONLINE_CHARACTER_LIST: RET_RANDOM_ONLINE_CHARACTER_LIST,
    SEARCH_ONLINE_CHARACTER_BY_NAME: RET_SEARCH_ONLINE_CHARACTER_BY_NAME,
    # APPROVE_RESVERVE_FRIEND has no client response class (fire-and-forget);
    # the server acks and pushes syn_friend_info / be_deleted_friend.
    # SIGN_WEEK / SIGN_30_DAY are fire-and-forget (no client response class);
    # the server ack (0/day) is decoded untyped, never via the ret_sign_*
    # push class (whose field 1 is a boolean sign-state, not the day int).
    REQUEST_MOUNT_INFO: RET_MOUNT_INFO,
    BUY_CAR_SHOP: RET_BUY_CAR_SHOP,
    REQUEST_RANK_PVP_DATA: SYN_RANK_PVP_DATA,
    REQUEST_RANK_PVP_HISTORY: RANK_PVP_HISTORY,
    REQUEST_RANDOM_RANK_PVP_OPPONENT: RET_REQUEST_RANDOM_RANK_PVP_OPPONENT,
    REQUEST_TOP_RANK_PVP_LIST: RET_REQUEST_TOP_RANK_PVP_LIST,
    REQUEST_TOP_RANK_LIST: RET_TOP_RANK_LIST,
    # tianti_req_win_count_rewards has NO response class in the v235 client
    # (SetRequest only); its ack decodes via its own spec below, not the
    # tiantti_result battle-result shape.
    REQUEST_TOWER_COPY_INFO: RET_REQUEST_TOWER_COPY_INFO,
    ENTER_TOWER_COPY_INFO: RET_REQUEST_TOWER_COPY_INFO,
    GRANT_TOWER_REWARD: RET_GRANT_TOWER_REWARD,
    TOWER_RESET: RET_TOWER_RESET,
    TOWER_WIPE_OUT: RET_TOWER_WIPE_OUT,
    REQUEST_SLOT_INFO: RET_SLOT_INFO,
    SPIN_SLOT: RET_SPIN_SLOT,
    REQUEST_SLOT_SUM_REWARD: RET_SLOT_SUM_REWARD,
    RE_NAME: RET_RE_NAME,
    WATCH_VIDEO_INFO: RET_WATCH_VIDEO_INFO,
    REQUEST_LINE_STATE: UPDATE_LINE_STATE,
    ASK_COPYSCENES_INFO: SYNC_COPYSCENES_INFO,
    REQUEST_WILD_BOSS_INFO: RET_REQUEST_WILD_BOSS_INFO,
    REQUEST_SURVIVE_TOP: RET_REQUEST_SURVIVE_TOP,
    REQUEST_BATTLE_INFO: RET_BATTLE_INFO,
    TITLE_REQ_LEVEL_UP: RET_TITLE_REQ_LEVEL_UP,
    ENTER_NEW_MAP: ENTER_NEW_MAP,
    LEAVE_COPY_SCENE: LEAVE_COPY_SCENE,
    CHANGE_SCENE_LINE: CHANGE_SCENE_LINE,
    ENTER_TELEPORT_POINT: ENTER_TELEPORT_POINT,
    REQ_GUILD_BATTLE_INFO: RET_GUILD_BATTLE_INFO,
    REQ_GUILD_BATTLE_MEMBER: RET_GUILD_BATTLE_MEMBER,
    SET_GUILD_BATTLE_MEMBER: RET_SET_GUILD_BATTLE_MEMBER,
    GUILD_BATTLE_GUESS: RET_GUILD_BATTLE_GUESS,
    REQ_GUILD_BATTLE_RANK: RET_GUILD_BATTLE_RANK,
    REQ_GUILD_SCORE_INFO: RET_GUILD_SCORE_INFO,
    REQ_GUILD_BATTLE_STATE: RET_GUILD_BATTLE_STATE,
    ENTER_GUILD_BATTLE: RET_ENTER_GUILD_BATTLE,
    REQUEST_ACTIVITY_INFO: RET_REQUEST_ACTIVITY_INFO,
    REQUEST_DANCE_INFO: RET_REQUEST_DANCE_INFO,
    REQUEST_GUILD_BOSS: RET_REQUEST_GUILD_BOSS,
    REQUEST_SIGN_30_DAY_INFO: RET_REQUEST_30_DAY_INFO,
    REQUEST_SIGN_WEEK_INFO: RET_REQUEST_SIGN_WEEK_INFO,
    REQUEST_INVEST_PACK: RET_REQUEST_INVEST_PACK,
    REQUEST_DAILY_BUY: RET_REQUEST_DAILY_BUY,
    REQUEST_DAILY_ACTIVE: RET_REQUEST_DAILY_ACTIVE,
    REQUEST_RETRIEVE_INFO: RET_REQUEST_RETRIEVE_INFO,
    REQ_LEVEL_REWARD: RET_LEVEL_REWARD,
    REQUIRE_VIP_INFO: RET_REQUIRE_VIP_INFO,
    REQUIRE_VIP_REWARD: RET_REQUIRE_VIP_REWARD,
    REQUEST_DOMIN_INFO: RET_DOMIN_INFO,
    REQUEST_DANCE_STATE_INFO: SYNC_DANCE_STATE_INFO,
    REQUEST_GUILD_MAP_INFO: RET_REQUEST_GUILD_MAP_INFO,
    REQUEST_GUILD_MAP_DOMINE_TOP: RET_GUILD_MAP_DOMINE_TOP,
    REQUEST_GUILD_MAP_REWARD: RET_GUILD_MAP_REWARD,
}


def decode_request(msg_type: int, data: bytes) -> dict:
    spec = REQUEST_SPECS.get(msg_type, {})
    return _enc.decode_typed(data, spec)


def decode_response(msg_type: int, data: bytes) -> dict:
    spec = (RESPONSE_SPECS.get(RESPONSE_ALIASES.get(msg_type, msg_type))
            or {})
    return _enc.decode_typed(data, spec)


# Push bodies the client decodes with its *request* class, which can differ
# from the request->response RESPONSE_SPECS for tags that have both roles.
# (enter_map: the legacy request replies {character(0)}; the PUSH the server
# emits after character_pick is {mapInfoId(0), line_index(1),
# line_count(2)}.)
PUSH_SPECS = {
    ENTER_MAP: {0: "s", 1: "i", 2: "i"},
}


def decode_push(msg_type: int, data: bytes) -> dict:
    spec = PUSH_SPECS.get(msg_type)
    if spec is None:
        return decode_response(msg_type, data)
    return _enc.decode_typed(data, spec)


# position {x,y,z,o} — all integers
def encode_position(x: int, y: int, z: int, o: int) -> bytes:
    return _enc.encode_object({0: x, 1: y, 2: z, 3: o})


def decode_position(data: bytes) -> dict:
    d = _enc.decode_typed(data, {0: "i", 1: "i", 2: "i", 3: "i"})
    return {
        "x": d.get(0, 0),
        "y": d.get(1, 0),
        "z": d.get(2, 0),
        "o": d.get(3, 0),
    }


# movement {pos, pos2} — position objects
def encode_movement(pos: dict, pos2: dict = None) -> bytes:
    fields = {0: encode_position(**pos)}
    if pos2:
        fields[1] = encode_position(**pos2)
    return _enc.encode_object(fields)


# character_overview: {id(0), name(1), level(2), sex(3), online(4), ...}
def encode_character_overview(char_id: int, name: str, level: int = 1,
                              sex: int = 0) -> bytes:
    return _enc.encode_object({
        0: char_id,
        1: name,
        2: level,
        3: sex,
    })


# game_server object (tags per SprotoType.game_server)
def encode_game_server(server_id, name, ip, port, state=0,
                       player_state=0, area=0, rank=1, tz=8,
                       weight=0, new_server=0) -> bytes:
    return _enc.encode_object({
        0: server_id,
        1: name,
        2: ip,
        3: port,
        4: state,
        5: player_state,
        6: area,
        7: rank,
        8: tz,
        9: weight,
        10: new_server,
    })


# --- mission / shop / item wire objects (provisional schemas) --------------

def encode_mission_state(mission_id: int, progress: int, state: int,
                         server_time: int = 0, quality: int = 0) -> bytes:
    """sync_mission element: SprotoType.ownmission {missionId(0 STRING),
    missionstate(1), missionquality(2), parm(3 int-list)}.

    `state` is the CLIENT's MISSION_STATE (1=ACCEPTED, 2=COMPLETE). The
    client's SyncMissionList reads parm[7] (last-change serverTime)
    UNCONDITIONALLY before any HasParm check, so parm must carry 8 entries;
    the progress count lives at parm[0] because set_mission_param_handler
    stores `paramindex - 1` (wire index 1 -> local param[0]).
    """
    return _enc.encode_object({
        0: str(mission_id), 1: int(state), 2: int(quality),
        3: _enc.encode_integer_array([int(progress), 0, 0, 0, 0, 0, 0,
                                      int(server_time)]),
    })


def encode_random_attri(index: int, att_id: int, value: int,
                        quality: int = 0, skill_id: str = "",
                        quality_id: str = "") -> bytes:
    """SprotoType.random_attri: {index(0), id(1), value(2), quality(3),
    skillId(4 STRING), qualityId(5 STRING)} — one revealed random attribute
    of an appraised equipment item.

    `skillId` non-empty marks a WEAPON skill: the item-info popup
    (ItemInfoSubRootLogicNew.ShowOtherEquipInfo) only shows skills whose
    random_attri.skillId is non-empty, so a weapon without one reads as
    "weapon isn't holding a skill"."""
    return _enc.encode_object({
        0: int(index), 1: int(att_id), 2: int(value), 3: int(quality),
        4: str(skill_id) if skill_id else "", 5: str(quality_id) if quality_id else "",
    })


def encode_item_stack(item_id: int, count: int, index_id: int = 0,
                      quality: int = 0, level: int = 0,
                      appraise: int = 0, random_attri=None,
                      parm=None) -> bytes:
    """Backpack map element: SprotoType.gameitem {indexId(0) int,
    itemId(1) STRING, level(3) int, stack(5) int, quality(6) int,
    appraise(8) int, random_attri(9) map}.

    The client's sync_backpack_item handler reads `gameitems` as a
    map<indexId, gameitem> and keys it by gameitem.indexId, so indexId must be
    the stable per-row items.id. itemId is a STRING (GetItemByIndexId/itemId).
    `parm` (field 7) controls the New badge; defaults to viewed.
    """
    if parm is None:
        parm = [0, 0, 0, 0, 0, 1, 0, 0]
    obj = {
        0: int(index_id),
        1: str(item_id),
        5: int(count),
        6: int(quality),
        7: _enc.encode_integer_array([int(x) for x in parm]),
    }
    if level:
        obj[3] = int(level)
    if appraise:
        obj[8] = int(appraise)
    if random_attri:
        obj[9] = encode_random_attri_map(random_attri)
    return _enc.encode_object(obj)


def encode_random_attri_map(random_attri) -> bytes:
    """Dictionary<long, random_attri> map blob for gameitem.random_attri.

    The client's read_map derives the key from each value's index field
    (`(random_attri v) => v.index`) and stores only the value objects, so
    the wire is the consecutive (u32 len + object) element stream; the
    enclosing encode_object adds the outer length. Empty input -> b"" (a
    zero-length stream decodes to an empty map, NOT an empty sproto object).
    """
    return _enc.encode_object_array(
        encode_random_attri(e["index"], e["id"], e["value"],
                            e.get("quality", 0),
                            e.get("skill_id", ""), e.get("quality_id", ""))
        for e in random_attri)


def encode_update_item(container: int, index_id: int, gameitem=None) -> dict:
    """SprotoType.update_item.request field dict {containertype(0) int,
    indexId(1) int, gameitem(2) encoded object} for a 525 push.

    With no gameitem the client Resets (removes) the entry with that exact
    indexId in the container; with a gameitem it inserts/updates (the handler
    calls GetItemByIndexId, which lands a fresh slot when no match exists)."""
    body = {0: int(container), 1: int(index_id)}
    if gameitem is not None:
        body[2] = gameitem
    return body


def encode_reward_item(item_id, count: int, quality: int = 0):
    """show_reward_items_tips item: SprotoType.item =
    {itemId(0) STRING, itemCount(1) int, quality(2) int}.

    NB itemId is a *string* here (DataManager.GetItemDataByID takes a string);
    sending it as an int makes the client's reward popup fail to parse.

    Returns None (never a blob) for ids missing from the real ItemData table:
    `RewardItem.UpdateItem` -> `new GameItem(id, ...)` -> GetItemDataByID
    NullReference crashes the client on a close of the reward popup. Callers
    must filter None out of their object arrays.
    """
    from . import economy  # deferred: economy imports game_data
    if int(item_id) not in economy.VALID_ITEM_IDS:
        log.warning("reward item dropped: id %s has no ItemData row", item_id)
        return None
    return _enc.encode_object({0: str(item_id), 1: int(count), 2: int(quality)})


def encode_consign_item(listing: dict) -> bytes:
    """consign_item object: {id(0) i, characterId(1) i, itemId(2) STRING,
    quality(3) i, stack(4) i, price(5) i, time(6) i, startTime(7) i}.

    The client key map<long,consign_item> by listing.id decoded from the
    returned stream, so each element must carry id (tag 0). `time` is the
    listing duration exponent (timeType) and startTime the unix timestamp —
    ConsignItemLogic computes the remaining seconds as
    (1 << time) * 12h - (now - startTime).
    """
    return _enc.encode_object({
        0: int(listing["id"]),
        1: int(listing["char_id"]),
        2: str(listing["item_id"]),
        3: int(listing["quality"] or 0),
        4: int(listing["item_count"]),
        5: int(listing["price"]),
        6: int(listing["time_type"]),
        7: int(listing["start_time"]),
    })


def encode_teammember(member: dict, visual: bytes = b"") -> bytes:
    """teammember object (SprotoType.teammember): {id(0) i, teamid(1) i,
    name(2) s, level(3) i, profession(4) i, combValue(5) i, mapInfoId(6) i,
    lineIndex(7) i, memberType(8) i, hp(9) i, max_hp(10) i, vip(11) i,
    time(12) i, apply_time(13) i, visual(14) obj characterVisual,
    curNum(15) i, guildId(16) i, guildName(17) s}.
    """
    fields = {
        0: int(member.get("id", 0)),
        1: int(member.get("teamid", 0)),
        2: str(member.get("name", "")),
        3: int(member.get("level", 1)),
        4: int(member.get("profession", 0)),
        5: int(member.get("comb_value", 0)),
        6: int(member.get("map_info_id", 0)),
        7: int(member.get("line_index", 0)),
        8: int(member.get("member_type", 1)),
        9: int(member.get("hp", 0)),
        10: int(member.get("max_hp", 0)),
        11: int(member.get("vip", 0)),
        12: int(member.get("time", 0)),
        13: int(member.get("apply_time", 0)),
        15: int(member.get("cur_num", 0)),
        16: int(member.get("guild_id", 0)),
        17: str(member.get("guild_name", "")),
    }
    if visual:
        fields[14] = visual
    return _enc.encode_object(fields)


def encode_team(members: list, team_id: int, goal_id: str, min_level: int,
                max_level: int, is_verify: int, recruit: int) -> bytes:
    """team object (SprotoType.team): {id(0) i, teamleader(1) teammember,
    count(2) i, isVerfiy(3) i, teammembers(4) map<id,teammember>,
    goalId(5) s, minLevel(6) i, maxLevel(7) i, recruit(8) i}.

    The client key map<long,teammember> by each member's id, so the leader
    must also appear in the map (the map is what the UI lists).
    """
    ordered = sorted(members, key=lambda m: (m["member_type"], m["id"]))
    leader = next((m for m in ordered if m["member_type"] == 0), ordered[0])
    body = {0: int(team_id), 1: encode_teammember(leader), 2: len(ordered),
            3: int(is_verify),
            4: _enc.encode_object_array([encode_teammember(m)
                                         for m in ordered]),
            5: str(goal_id), 6: int(min_level), 7: int(max_level),
            8: int(recruit)}
    return _enc.encode_object(body)


def encode_reward_tips(items) -> dict:
    """show_reward_items_tips(638) push body: [(item_id, count), ...].

    The client schema has ONE field (0 = List<item>) — the reward classes of
    item/gameitem/drop. Currency amounts MUST be expressed as item rows
    (1001 cash / 1003 diamond); pushing a bare int at field 0/1 makes the
    original client read it as an array head and throw 'invalid array value'
    (verified against the real Assembly-CSharp.dll under Mono).
    """
    return {0: encode_reward_item_list(items)}


def encode_reward_item_list(items) -> bytes:
    """The item object-array body for grant_daily_mission_reward's items/
    items2 fields (the same SprotoType.item class as reward tips)."""
    return _enc.encode_object_array(
        [blob for blob in (encode_reward_item(i, c) for i, c in items)
         if blob is not None])


def encode_acceptdamge(obj_id: int, damage: int, skill_id: str = "1",
                       cri: bool = False) -> bytes:
    """SprotoType.acceptdamge element (show_damage_board / accept_damge):
    {id(0) int, damage(1) int, skillId(2) STRING, effinfoId(3) STRING,
    cri(4) bool, parm..(5-8)}. The client's handlers read request.damges as
    an OBJECT ARRAY at tag 0 — sending bare ints there decodes them as
    garbage objects and crashes the damage-board loop.
    """
    return _enc.encode_object({
        0: obj_id, 1: damage, 2: str(skill_id), 4: 1 if cri else 0,
    })


def encode_damage_board(entries: list) -> bytes:
    """Object-array element blob for show_damage_board / accept_damge.
    The push body is SprotoType.show_damage_board.request whose tag 0
    (damges) is an OBJECT ARRAY of acceptdamge elements — i.e. the body
    dict must be {0: <array blob>} and the array blob is just the
    concatenated (u32 len + object stream) elements, exactly like
    sproto.encode_object_array. The client's show_damage_board_handler
    reads request.damges (tag 0) and iterates the acceptdamge objects.
    """
    return _enc.encode_object_array(entries)


def encode_sort_item(id_: int, score: int, name: str, profession: int,
                     sort_type: str = "") -> bytes:
    """SprotoType.sort_item element (rank boards, ret_top_rank_list 598):
    {id(0) int, score(1) int, name(2) STRING, profession(3) int,
    sortType(4) STRING, parm1(5) int, parm2(6) STRING-map, parm3(7) int,
    parm4(8) int}. The client's ModelRankRootLogic reads id/score/name/
    profession and stops there; name/sortType travel as strings.
    """
    return _enc.encode_object({
        0: id_, 1: score, 2: str(name), 3: profession, 4: str(sort_type),
        5: 0, 7: 0, 8: 0,
    })


def encode_sort_item_list(entries) -> bytes:
    """Object-array blob for ret_top_rank_list.sort_items (tag 0)."""
    return _enc.encode_object_array([encode_sort_item(*e) for e in entries])


def encode_tower_info(floor: int, cur_floor: int, times: int = 0,
                      sum_time: int = 0, wipe_out_state: int = 0,
                      wipe_time: int = 0, max_floor: int = 0) -> bytes:
    """SprotoType.tower_info {floor(0), cur_floor(1), times(2), sum_time(3),
    wipe_out_state(4), wipe_time(5), max_floor(6)}."""
    return _enc.encode_object({0: floor, 1: cur_floor, 2: times,
                               3: sum_time, 4: wipe_out_state, 5: wipe_time,
                               6: max_floor})


def encode_slot_info(cur_num: int, sum_num: int) -> bytes:
    """SprotoType.slot_info {curNum(1), sumNum(2)}."""
    return _enc.encode_object({1: cur_num, 2: sum_num})


def encode_slot_data(row: dict) -> bytes:
    """SprotoType.slot_data {ID(0) s, RewardMap(1) s, RewardEffect(2) s,
    Desc(3) s, Rank(4) i, ShowRewardID(5) s, PriceType(6) i, PriceCost(7) i}."""
    return _enc.encode_object({
        0: str(row.get("ID", "")),
        1: str(row.get("RewardMap", "")),
        2: str(row.get("RewardEffect", "")),
        3: str(row.get("Desc", "")),
        4: int(row.get("Rank") or 0),
        5: str(row.get("ShowRewardID", "")),
        6: int(row.get("PriceType") or 0),
        7: int(row.get("PriceCost") or 0),
    })


def encode_win_item(item_id, count: int, quality: int = 0) -> bytes:
    """SprotoType.item element (ret_open_item_package / slot rewards):
    {itemId(0) STRING, itemCount(1), quality(3)}."""
    return _enc.encode_object({0: str(item_id), 1: count, 3: quality})


def encode_score_info(id_, name, value: int) -> bytes:
    """SprotoType.score_info {id(0), name(1) STRING, value(2)}."""
    return _enc.encode_object({0: int(id_), 1: str(name), 2: int(value)})


def encode_damage_list(name, damage: int, id_) -> bytes:
    """SprotoType.damage_list {name(0) STRING, damage(1), id(2)}."""
    return _enc.encode_object({0: str(name), 1: int(damage), 2: int(id_)})


def encode_battle_info(damage_rows, my_rank: int, my_damage: int,
                       all_damage: int, last_kill: str,
                       end_time: int) -> bytes:
    """SprotoType.battle_info {damage_list(0) List<damage_list>, my_rank(1),
    my_damage(2), all_damage(3), lastKill(4) STRING, end_time(5)}."""
    return _enc.encode_object({
        0: _enc.encode_object_array([encode_damage_list(n, d, i)
                                     for n, d, i in damage_rows]),
        1: int(my_rank), 2: int(my_damage), 3: int(all_damage),
        4: str(last_kill), 5: int(end_time)})


def encode_activity_info(ID, cur_num: int, typ: int, state: int,
                         parm: int = 0, parmstr: str = "", sign: int = 0,
                         time: int = 0, nxt: int = 0) -> bytes:
    """SprotoType.activity_info {ID(0) STRING, CurNum(1), Type(2), State(3),
    Parm(4), Parmstr(5) STRING, sign(6), time(7), next(8)}."""
    return _enc.encode_object({0: str(ID), 1: int(cur_num), 2: int(typ),
                               3: int(state), 4: int(parm),
                               5: str(parmstr), 6: int(sign), 7: int(time),
                               8: int(nxt)})


def encode_guild_battle_team(guild_id, guild_name, index, state=0) -> bytes:
    """SprotoType.guild_battle_team {guildId(0), guildName(1) s, index(2),
    state(3)}."""
    return _enc.encode_object({0: int(guild_id), 1: str(guild_name),
                               2: int(index), 3: int(state)})


def encode_guild_battle_round(teams, state: int = 0) -> bytes:
    """SprotoType.guild_battle_round {battle_team(0) map keyed by each
    team's index, state(1)}. The map body is the consecutive (u32 len +
    object) element stream used by read_map (key derived from the value)."""
    return _enc.encode_object({
        0: _enc.encode_object_array(encode_guild_battle_team(*t)
                                      for t in teams),
        1: int(state)})


def encode_guild_battle_info(state: int, time: int, battle_id: str = "",
                             guild_id: int = 0, champion: str = "",
                             rounds=()) -> bytes:
    """SprotoType.guild_battle_info {state(0), battle_round_1..3(1..3),
    time(4), ID(5) s, guildId(6), championName(7) s}."""
    fields = {0: int(state), 4: int(time), 5: str(battle_id),
              6: int(guild_id), 7: str(champion)}
    for i, r in enumerate(rounds):
        if r is not None:
            fields[1 + i] = r
    return _enc.encode_object(fields)


def encode_guild_battle_item_info(id_, name, guild_id, guild_name,
                                  kill_num: int = 0, continue_kill: int = 0,
                                  score: int = 0) -> bytes:
    """SprotoType.guild_battle_item_info {id(0), name(1) s, guildId(2),
    guildName(3) s, killNum(4), continueKill(5), score(6)}."""
    return _enc.encode_object({0: int(id_), 1: str(name),
                               2: int(guild_id), 3: str(guild_name),
                               4: int(kill_num), 5: int(continue_kill),
                               6: int(score)})


def encode_guild_battle_score_info(items, score1: int = 0, score2: int = 0,
                                   self_kill: int = 0, self_score: int = 0,
                                   guild_name1: str = "", guild_name2: str = "",
                                   win: int = 0, icon1: int = 0,
                                   icon2: int = 0) -> bytes:
    """SprotoType.guild_battle_score_info {item_info(0) obj_list, score1(1),
    score2(2), selfKillNum(3), selfScore(4), guildName1(5) s,
    guildName2(6) s, win(7), guildIcon1(8), guildIcon2(9)}."""
    return _enc.encode_object({
        0: _enc.encode_object_array(items),
        1: int(score1), 2: int(score2), 3: int(self_kill),
        4: int(self_score), 5: str(guild_name1), 6: str(guild_name2),
        7: int(win), 8: int(icon1), 9: int(icon2)})


def encode_drop_item_info(server_id: int, item_id: int, count: int,
                          pos_x: int, pos_z: int) -> dict:
    """SprotoType.drop_item_info push BODY (flat, not wrapped in {0: blob}):
    {serverId(0) int, pos_x(1) int, pos_z(2) int, type(3) int,
    item(4): SprotoType.item object, ownServerId(7) int}. The client's
    drop_item_info.request class decodes these tags directly off the push
    body — wrapping the object at tag 0 makes the client read a
    length-prefixed field as serverId ("read invalid integer size"), which
    kills the packet pump. SprotoType.item: {itemId(0) STRING,
    itemCount(1), quality(3), id(4) STRING, count2(5)} — itemId must be the
    REAL ItemData row id as a string, or GetItemDataByID returns null and
    the client crashes (drop_item_info_handler dereferences
    itemDataByID.Type).
    """
    item = _enc.encode_object({
        0: str(item_id), 1: count,
    })
    return {
        0: server_id,
        1: int(pos_x * 100),
        2: int(pos_z * 100),
        3: 0,                 # type
        4: item,
        7: server_id,         # ownServerId
    }


def encode_shop_item(goods_id, item_id, price_type: int, price: int,
                     count: int = 1, limit: int = 0, cur_num: int = 0,
                     discount: int = 0, quality: int = 0,
                     class0: int = 0) -> bytes:
    """REAL SprotoType.shop_item layout (ShopTabRootLogic rounds from
    shop_item.ID / ItemID): ID(0 STRING) ItemID(1 STRING) Quality(2)
    PriceType(3) Price(4) Limit(5) curNum(7) Discount(8) Class(9) — wire
    tag 6 is unused, so curNum..Class use 7..9, not declaration order.
    `price_type` is the client's MONEY_TYPE id (0 cash, 1 gold, 2 diamond,
    3 guild contribute)."""
    return _enc.encode_object({
        0: str(goods_id), 1: str(item_id), 2: quality, 3: price_type,
        4: price, 5: limit, 7: cur_num, 8: discount, 9: class0,
    })


# character_aoi_move {id(0), movement(1), walk(2)}
def encode_character_aoi_move(char_id: int, movement: bytes,
                              walk: bool = True) -> bytes:
    return _enc.encode_object({0: char_id, 1: movement, 2: walk})


# --- npc / combat wire objects ----------------------------------------------

def encode_npc(npc_id: int, kind: int, level: int, hp: int, max_hp: int,
               pos: dict) -> bytes:
    """SprotoType.npc_attribute — the REAL client schema (decode() switch).

    npc_create_handler -> ObjInitNpcData.InitData(npc_attribute):
        id(0) int          -> mServerID
        npcdataid(1) STRING-> DataManager.GetNpcDataByID(...) — MUST be a
                             real NpcData row id from the APK's Data.bundle
                             (e.g. "21131" RepairMan Lv.1), otherwise the
                             lookup returns null and the client crashes,
                             freezing the loading window at 90%.
        hp(2) max_hp(3) atk(4) def(5) hit(6) eva(7) cri(8) exd(9) exr(10)
        res(11) crd(12) crr(13) defa(14) — plain integers
        x(15) z(16) o(17)  — position as SEPARATE integers (x*100, z*100,
                             o*100 in client units), NOT a nested object.
        level(18) anti_stun(19) anti_knock_down(20) player_name(21 STRING)
        guildId(22) teamid(23) dgea(24) resa(25) hita(26) cria(27)

    NOTE: the client does NOT send a max_hp in npc_attribute — it takes
    MaxHP from the NpcData row; we still send it at tag 3 (max_hp) since
    InitData reads npc_attribute.max_hp directly.
    """
    from . import economy
    kind_def = economy.NPC_KINDS.get(kind, {})
    npcdataid = kind_def.get("npcdataid", "21131")
    atk = kind_def.get("atk", 20)
    return _enc.encode_object({
        0: npc_id,
        1: npcdataid,          # STRING — read_string on the client
        2: hp,
        3: max_hp,
        4: atk,
        5: kind_def.get("def", 100),
        6: 10,                 # hit
        7: 5,                  # eva
        8: 0,                  # cri
        9: 0, 10: 0,           # exd / exr
        11: 0, 12: 0, 13: 0,   # res / crd / crr
        14: 0,                 # defa
        15: int(pos.get("x", 0) * 100),
        16: int(pos.get("z", 0) * 100),
        17: int(pos.get("o", 0) * 100),
        18: level,
        19: 0, 20: 0,          # anti_stun / anti_knock_down
        21: kind_def.get("name", "NPC"),  # player_name STRING
    })


def encode_aoi_update_attribute(char_id: int, hp: int, exp: int,
                                level: int, max_hp: int, gold: int = 0,
                                diamond: int = 0, comb_value: int = 0,
                                weapon_item_id: str = None,
                                visual_parts: dict = None,
                                ingot: int = 0,
                                pk_mode: int = 0,
                                title_level: int = 0,
                                title_exp: int = 0,
                                dance_state: int = 0,
                                dance_id: str = "",
                                mount_id: str = "",
                                mount_color: str = "") -> bytes:
    """SprotoType.aoi_update_attribute.request {character(0)} where character
    is a character_aoi_attribute blob: id(0) attribute_other(1) attribute(2)
    attribute_all(3) visual(4) property(5). aoi_update_attribute_handler on
    the client applies MaxHP/HP/level/exp (UpdateExp) and money for the main
    player — this is the real post-kill attribute sync (NOT sync_common_data,
    whose tag 0 is serverTime on the client!).

    `comb_value` (3 on attribute_other), `pk_mode` (16 on attribute_other),
    `weapon_item_id` (14 on visual) and `visual_parts` ({tag: model name} for
    HeadId=2/BodyId=3/LegId=4/WeaponId=5)
    let equipping/upgrading push the new combat value and swap the in-world
    armor/weapon mesh to the equipped pieces' EquipData.ModelId.
    """
    attribute = _enc.encode_object({
        0: max_hp,            # max_hp
        1: exp,               # exp
        2: 20,                # atk
        3: 100,               # def
    })
    attr_other = _enc.encode_object({
        0: hp, 1: exp, 2: level, 3: int(comb_value), 16: int(pk_mode),
        4: int(title_level), 5: int(title_exp),
        17: int(dance_state), 18: dance_id or "",
    })
    character = {
        0: char_id,
        1: attr_other,
        2: attribute,
        # property money1=CASH(1001) money2=GOLD(1002) money3=DIAMOND(1003)
        5: _enc.encode_object({13: gold, 14: ingot, 15: diamond}),
    }
    if visual_parts or weapon_item_id or mount_id:
        # visual: name(0) ModeId(1) HeadId(2) BodyId(3) LegId(4)
        # WeaponId(5) showType(10) MountId(12) mount_state(13)
        # mount_color(14) WeaponItemId(15)
        vis = {0: "", 1: ""}
        if visual_parts:
            vis.update(visual_parts)
        else:
            vis[5] = str(weapon_item_id)
        vis[10] = 0
        if weapon_item_id:
            vis[15] = str(weapon_item_id)
        if mount_id:
            vis[12] = str(mount_id)
            vis[13] = 1
            vis[14] = str(mount_color or "")
        character[4] = _enc.encode_object(vis)
    return _enc.encode_object({0: _enc.encode_object(character)})


def encode_npc_create(npc) -> bytes:
    """npc_create push body: {npc(0)}."""
    return _enc.encode_object({0: npc})


def encode_skill_info(skill_id: int, level: int, index_pos: int = None,
                      index_pos2: int = None, disable: bool = None) -> bytes:
    """sync_skill_info / character.skills element (SprotoType.skill_info).

    Fields: 0 skillId (STRING — an int breaks read_string and dies with
    "Exception: invalid pos"), 1 skillLevel, 2 indexPos, 3 unlockLevel,
    4 indexPos2, 5 disable. indexPos/indexPos2 place the skill in the bar
    (ObjMainPlayer.UpdateSkillIdList): 3 = dodge (bar slot 0), 4-6 = attack
    slots, 7-9 = the alternate/weapon set. Defaults follow the v235 dev
    template via GD.build_skill_positions.
    """
    if index_pos is None or index_pos2 is None:
        pos, pos2 = GD.build_skill_positions([int(skill_id)]).get(int(skill_id), (0, 0))
        index_pos = pos if index_pos is None else index_pos
        index_pos2 = pos2 if index_pos2 is None else index_pos2
    obj = {0: str(skill_id), 1: int(level),
           2: int(index_pos), 4: int(index_pos2)}
    if disable:
        obj[5] = bool(disable)
    return _enc.encode_object(obj)


def encode_gameitem(index_id: int, item_id: int, quality: int = 0,
                    level: int = 0, appraise: int = 0,
                    random_attri=None, stack: int = 1,
                    bindflag: int = 1, parm=None) -> bytes:
    """character.equip / badge_equip / fashion_equip / update_item.gameitem
    element (SprotoType.gameitem).

    The client decodes these with read_map keyed by indexId, so each element
    needs a unique indexId and itemId as a STRING. For the worn EQUIPPACK
    index_id is 10000 + slot (0 weapon .. 5 necklace; 2 badge, 3 fashion);
    for the bag containers index_id is the storage row id.

    `parm` (field 7, List<long>) drives the client's "New" badge: the backpack
    shows New when parm[5] == 0 (ItemUILogic.NewflagSprite). Defaults to
    viewed so unequipped / re-fetched items do NOT get flagged new."""
    if parm is None:
        parm = [0, 0, 0, 0, 0, 1, 0, 0]
    obj = {
        0: int(index_id),
        1: str(item_id),
        2: int(bindflag),
        3: int(level),
        4: 0,                   # flags
        5: int(stack),
        6: int(quality),
        7: _enc.encode_integer_array([int(x) for x in parm]),
    }
    if appraise:
        obj[8] = int(appraise)
    if random_attri:
        obj[9] = encode_random_attri_map(random_attri)
    return _enc.encode_object(obj)


def encode_chat_item(sender_id: int, sender_name: str, chat_info: str,
                     chattype: int, profession: int = 0, level: int = 1,
                     comb_value: int = 0, tell_id: int = 0,
                     tell_name: str = "", linktype: int = -1,
                     intdata=None, stringdata=None,
                     guild_id: int = 0, guild_name: str = "",
                     chat_info2: str = "") -> bytes:
    """SprotoType.chat_item (ret_chat/ret_offline_chat element).

    Fields (see analysis/SprotoType/chat_item.cs + ret_chat_handler.cs):
    0 senderId, 1 senderName, 2 tellId, 3 tellName, 4 chatInfo, 5 chattype,
    6 linktype, 7 intdata (List<long>), 8 stringdata (List<string>),
    9 senderProfession, 10 level, 11 combValue, 12 guildId, 13 guildName,
    14 chatInfo2. PlayerChatHistory.OnReceiveChatMessage reads all of these
    (guildId/guildName come together)."""
    obj = {
        0: int(sender_id),
        1: sender_name or "",
        4: chat_info or "",
        5: int(chattype),
    }
    if tell_id:
        obj[2] = int(tell_id)
    if tell_name:
        obj[3] = tell_name
    if linktype is not None and int(linktype) != -1:
        obj[6] = int(linktype)
    if intdata:
        obj[7] = [int(x) for x in intdata]
    if stringdata:
        obj[8] = [str(x) for x in stringdata]
    if profession:
        obj[9] = int(profession)
    if level:
        obj[10] = int(level)
    if comb_value:
        obj[11] = int(comb_value)
    if guild_id:
        obj[12] = int(guild_id)
        obj[13] = guild_name or ""
    if chat_info2 and chat_info2 != chat_info:
        obj[14] = chat_info2
    return _enc.encode_object(obj)


def encode_friend_entry(char_id: int, name: str, level: int = 1,
                        online: bool = False, profession: int = 0,
                        comb_value: int = 0, friend_type: int = 0,
                        guild_id: int = 0, guild_name: str = "",
                        friend_score: int = 0, time_info: int = 0,
                        friend_id: int = None) -> bytes:
    """friend_info object (SprotoType.friend_info).

    Fields: characterId(0), friendId(1), name(2), level(3), profession(4),
    combValue(5), state(6), timeInfo(7), friendType(8), guildId(9),
    guildName(10), friendScore(11). The client's friend handlers
    (syn_friend_info / ret_add_friend / notice_add_friend) add ONE friend_info
    per push — send a single object, never an array.

    FriendType semantics (FriendInfo.FriendType): 0 NORMAL, 1 APPLY (the
    requester's pending marker, dropped by FilterFriend), 2 APPLIED (lands in
    the target's ApplyFriendDic), 3 ACCEPT (confirmed friend), 6 ENEMY.
    Both characterId(0) and friendId(1) carry the OTHER player's character id
    by default (the client keys its friend dictionaries by friendId and the
    search/random result lists by characterId).

    ENEMY entries (friend_type 6) are read back through the client's
    friendId/timeInfo SWAP in FriendInfo.AddFriend/FilterEnemy:
    `friendId_new = timeInfo_wire; timeInfo_new = friendId_wire`, so the wire
    must carry timeInfo = the OTHER player's id and friendId = the stored
    time_info (that value ends up in the entry's timeInfo slot after swap).
    """
    if friend_id is None:
        friend_id = char_id
    return _enc.encode_object({
        0: char_id, 1: friend_id, 2: name, 3: level, 4: profession,
        5: comb_value, 6: 1 if online else 0, 7: time_info,
        8: friend_type, 9: guild_id, 10: guild_name, 11: friend_score,
    })


def encode_mail(mail_id: int, sender: str, title: str, body: str,
                gold: int = 0, diamond: int = 0, collected: int = 0) -> bytes:
    """mail element: {mail_id(0), sender(1), title(2), body(3), gold(4),
    diamond(5), collected(6)}."""
    return _enc.encode_object({
        0: mail_id, 1: sender, 2: title, 3: body,
        4: gold, 5: diamond, 6: collected,
    })


def encode_mail_update(mail_id: int, sender_type: int, title: str,
                       sender_time: int, receive_id: int, read_time: int,
                       context: str, mail_state: int, sort_time: int,
                       gold: int = 0, diamond: int = 0,
                       expireday: int = 0) -> bytes:
    """Real SprotoType.mail_update.request layout (FriendInfo.UpdateMailData):
    mailId(0) sendertype(1) title(3) senderTime(4) receiveId(5) readTime(6)
    context(7) mailState(8) sortTime(9) items(10 map) expireday(11).

    The client's wire tags (its encode/decode methods agree) skip tag 2; the
    property *indices* in the decompiled class are field indices, NOT wire
    tags. Tag 10 is a map<string,item> — must be omitted (or an empty
    stream), never an integer, or the receiver's read_map desyncs.
    """
    body = {
        0: mail_id, 1: sender_type, 3: title, 4: sender_time,
        5: receive_id, 6: read_time, 7: context, 8: mail_state,
        9: sort_time,
    }
    if expireday:
        body[11] = expireday
    return _enc.encode_object(body)


def encode_ownmission(mission_id: str, state: int = 0, quality: int = 0,
                      parm: list = None) -> bytes:
    """SprotoType.ownmission: {missionId(0 STRING), missionstate(1),
    missionquality(2), parm(3 int-list)} — the element of a
    send_daily_mission(530) push (MissionManager.AcceptMissionSucess).
    `parm` carries the mission's 4 progress slots; a present list keeps the
    client from indexing an empty one."""
    return _enc.encode_object({
        0: mission_id, 1: int(state), 2: int(quality),
        3: _enc.encode_integer_array([int(x) for x in (parm or [])]),
    })


def encode_guild_info(guild_id: int, name: str, chief_name: str,
                      chief_id: int = 0, exp: int = 0, skill_point: int = 0,
                      level: int = 1, member_num: int = 1, combo: int = 0,
                      apply_num: int = 0, apply_max: int = 0,
                      max_player: int = 0, notice: str = "",
                      is_need_appro: bool = True, state: int = 0,
                      job: int = 2, vice_num: int = 0, elder_num: int = 0,
                      icon: int = 0) -> bytes:
    """REAL SprotoType.guild_info layout (Guild.cs Init + ret handlers):
    guildId(0) guildName(1) guildChiefName(2) guildChiefId(3) guildExp(4)
    guildSkillPoint(5) guildLevel(6) guildMemberNum(7) guildCombo(8)
    guildApplyNum(9) guildApplyMaxNum(10) guildMaxPlayer(11) notice(12)
    isNeedAppro(13) createTime(14) guildBoss(16) guildBattle(17) viceNum(18)
    elderNum(19) playerJob(20) icon(21) disactiveState(22). Wire tag 15 is
    unused on the wire (an old field was removed): the client's decode
    switch jumps 14 -> 16, so fields from guildBoss on use 16..22, NOT
    declaration order 15..21."""
    return _enc.encode_object({
        0: guild_id, 1: name, 2: chief_name, 3: chief_id,
        4: exp, 5: skill_point, 6: level, 7: member_num, 8: combo,
        9: apply_num, 10: apply_max, 11: max_player, 12: notice,
        13: is_need_appro, 14: int(time.time()),
        16: False, 17: False,
        18: vice_num, 19: elder_num, 20: job, 21: icon, 22: state,
    })


def encode_guild_member_info(guild_id: int, character_id: int, name: str,
                             vip: int = 0, profession: int = 0,
                             level: int = 1, contribute: int = 0,
                             last_logout: int = 0, state: int = 0,
                             job: int = 2, comb_value: int = 0,
                             all_contribute: int = 0, battle: int = 0) -> bytes:
    """REAL SprotoType.guild_member_info layout (map keyed by characterId):
    guildId(0) characterId(1) name(2) vip(3) profession(4) level(5)
    contribute(6) lastLogout(7) state(8) job(9) combValue(10)
    all_contribute(11) battle(12)."""
    return _enc.encode_object({
        0: guild_id, 1: character_id, 2: name, 3: vip, 4: profession,
        5: level, 6: contribute, 7: last_logout, 8: state, 9: job,
        10: comb_value, 11: all_contribute, 12: battle,
    })


def encode_guild_skill(skill_type: int, level: int) -> bytes:
    """REAL GuildSkillRootLogic data shape: SprotoType.guild_skill
    {skillType(0 int), level(1 int)}."""
    return _enc.encode_object({0: skill_type, 1: level})


def encode_guild_star(star_id: str, state: int) -> bytes:
    """REAL GuildStarRootLogic data shape: SprotoType.guild_star
    {ID(0 string), state(1 int)}."""
    return _enc.encode_object({0: star_id, 1: state})


def encode_donate_record(donate_id: str, left: int) -> bytes:
    """REAL donate_record: {id(0) string, DonateCount(1) — remaining daily
    donations for the option}."""
    return _enc.encode_object({0: donate_id, 1: left})


def encode_color(color_id, state: int) -> bytes:
    """color object: {ID(0) string, state(1) int} — owned colors state=1."""
    return _enc.encode_object({0: str(color_id), 1: int(state)})


def encode_mount(car_id, state: int, colors: dict, select: str) -> bytes:
    """mount object (SprotoType.mount): {ID(0) s, state(1) i,
    colors(2) map<string,color>, select(3) s}.

    The colors map is encoded as a total-prefixed object array — the client's
    read_map reads array_size then elements keyed by each color.ID.
    state: 0 unowned, 1 owned, 2 currently equipped/riding.
    """
    color_blobs = _enc.encode_object_array(
        [encode_color(cid, st) for cid, st in colors.items()])
    return _enc.encode_object({
        0: str(car_id), 1: int(state),
        2: color_blobs, 3: str(select or ""),
    })
