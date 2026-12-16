"""Regression tests for the real client world-entry flow.

The actual v1.19 client never sends an enter_map request: after character_pick
the SERVER pushes enter_map(503) AND main_player_create(504) back-to-back.
enter_map makes the client stop processing frames and load the map scene;
the buffered main_player_create is processed when SceneController.Awake
re-enables the packet pump, which spawns the main player and sets
GameManager.IsSceneReady = true. Only then does LoadingUIRoot let the
loading bar pass 90% (it is hard-capped at 0.9 while !IsSceneReady), fire
OnLoadingOver and send map_ready(100). The server answers map_ready with
the aoi/npc bursts.

A server that waits for map_ready before pushing main_player_create
deadlocks: the client will not send map_ready until its main player
exists, so the loading window sits at exactly 90% with only the BGM
playing. The wire-blob field-tag assertions below caught the earlier
loading-hang bug (character.movement encoded at tag 5 instead of 7).
"""

import asyncio
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import config
from server import protocol as P
from server import sproto
from server.world import WorldPlayer, encode_character_blob, \
    encode_character_aoi_blob, encode_character_overview, \
    encode_main_player_create, encode_aoi_update_move

from tests.test_e2e import _connect, server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                         login_and_pick)

GENERAL_SPEC = {0: "s", 1: "i", 2: "i", 3: "s", 4: "i"}
CHARACTER_SPEC = {0: "i", 1: "o", 2: "o", 5: "o", 6: "o", 7: "o",
                  13: "o"}
CHARACTER_AOI_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 5: "o", 6: "o"}
ATTRIBUTE_OTHER_SPEC = {0: "i", 1: "i", 2: "i", 15: "i", 16: "i",
                        17: "i"}
PROPERTY_SPEC = {13: "i", 14: "i"}
VISUAL_SPEC = {0: "s", 1: "s", 2: "s", 3: "s", 4: "s", 5: "s", 10: "i"}
RUNTIME_SPEC = {6: "o", 7: "o"}
OVERVIEW_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 4: "i", 5: "i"}
MOVEMENT_SPEC = {0: "o", 1: "o"}
POSITION_SPEC = {0: "i", 1: "i", 2: "i", 3: "i"}


async def _login_and_create(game_port, name, profession=0, account=None):
    """visitor -> verfiy -> login -> character_create -> character_pick.

    `account=(id, key)` logs in via `verfiy` directly (a second device);
    visitor returns the stable account, so distinct players need their own.

    Returns (client, char_id). Does NOT send the legacy enter_map request —
    the real client never does.
    """
    c = await _connect(game_port)
    if account is None:
        resp = await c.rpc(P.VISITOR, {})
        account_id = sproto.as_str(resp.body[0])
        key = sproto.as_str(resp.body[1])
    else:
        account_id, key = str(account[0]), account[1]
    resp = await c.rpc(P.VERFIY, {0: account_id, 1: key, 2: "14119"})
    session_id = resp.body[1]
    await c.rpc(P.LOGIN, {0: session_id, 1: account_id, 2: 0,
                          3: "1.012.017", 4: "Unity4.7", 5: 1, 6: 12345})
    general = sproto.encode_object({0: name, 2: profession})
    resp = await c.rpc(P.CHARACTER_CREATE, {0: general})
    # character_create.response {character(0): character_overview, errno(1)}
    overview = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                   OVERVIEW_SPEC)
    char_id = overview[0]
    await c.rpc(P.CHARACTER_PICK, {0: char_id})
    return c, char_id


def test_character_blob_movement_at_wire_tag_7():
    """SprotoType.character: movement is wire tag 7, tag 5 is property.

    Encoding movement at tag 5 makes the client parse it as `property`,
    leaving character.movement null — the main player never spawns and the
    loading screen hangs forever.
    """
    pos = P.encode_position(11, 0, 22, 90)
    movement = P.encode_movement({"x": 11, "y": 0, "z": 22, "o": 90})
    blob = encode_character_blob(42, "TagSeven", 3, movement,
                                 profession=1)

    d = sproto.decode_typed(blob, CHARACTER_SPEC)
    assert d[0] == 42
    general = sproto.decode_typed(sproto.as_bytes(d[1]), GENERAL_SPEC)
    assert general == {0: "TagSeven", 1: 1, 2: 0, 3: "11", 4: 0}
    # attribute_other / property / visual / runtime must be present too —
    # the client hard-dereferences all of them in ObjInitPlayerData.
    attr = sproto.decode_typed(sproto.as_bytes(d[2]), ATTRIBUTE_OTHER_SPEC)
    assert attr[2] == 3                      # level
    prop = sproto.decode_typed(sproto.as_bytes(d[5]), PROPERTY_SPEC)
    assert 13 in prop and 14 in prop         # money1 / money2
    vis = sproto.decode_typed(sproto.as_bytes(d[6]), VISUAL_SPEC)
    assert vis[1] == "104"                   # QJ_A CharacterModelData row
    assert vis[0] == "TagSeven"
    # movement must NOT be at tags 3/5/6 — only 7
    move = sproto.decode_typed(sproto.as_bytes(d[7]), MOVEMENT_SPEC)
    assert sproto.decode_typed(sproto.as_bytes(move[0]), POSITION_SPEC) == \
        {0: 11, 1: 0, 2: 22, 3: 90}
    rt = sproto.decode_typed(sproto.as_bytes(d[13]), RUNTIME_SPEC)
    assert 6 in rt and 7 in rt               # attribute / attribute_all
    assert pos in blob  # sanity: position bytes present


def test_visual_uses_real_profession_models():
    """visual.ModeId must use the REAL per-profession model rows.

    A previous "fix" remapped Batfighter visuals to QJ_A believing the APK
    lacked XD_A bundles — but the APK ships the full set (Bundle/Animation/
    baiRen_XD.bundle exists and character select animates the Batfighter),
    and the remap broke the Batfighter's idle animation. The wire blobs must
    carry the real CharacterModelData row for each profession.
    """
    movement = P.encode_movement({"x": 1, "y": 0, "z": 2, "o": 0})
    expected = {0: "100", 1: "104", 2: "105"}   # XD_A / QJ_A / NQS_A
    for profession, mode_id in expected.items():
        blob = encode_character_blob(9, "Model", 1, movement,
                                     profession=profession)
        d = sproto.decode_typed(blob, CHARACTER_SPEC)
        vis = sproto.decode_typed(sproto.as_bytes(d[6]), VISUAL_SPEC)
        assert vis[1] == mode_id
        # aoi blobs and overviews use the same model
        aoi = encode_character_aoi_blob(9, "Model", 1, movement,
                                        profession=profession)
        d2 = sproto.decode_typed(aoi, CHARACTER_AOI_SPEC)
        vis2 = sproto.decode_typed(sproto.as_bytes(d2[1]), VISUAL_SPEC)
        assert vis2[1] == mode_id
        ov = encode_character_overview(
            {"id": 9, "name": "Model", "level": 1, "sex": 0,
             "profession": profession, "created_at": 0})
        d3 = sproto.decode_typed(ov, OVERVIEW_SPEC)
        vis3 = sproto.decode_typed(sproto.as_bytes(d3[3]), VISUAL_SPEC)
        assert vis3[1] == mode_id


CHARACTER_FULL_SPEC = {0: "i", 1: "o", 2: "o", 5: "o", 6: "o", 7: "o",
                       9: "o", 13: "o"}
GAMEITEM_SPEC = {0: "i", 1: "s", 2: "i", 3: "i", 5: "i", 6: "i", 8: "i",
                 9: "oa"}   # random_attri: object-array chunk stream
AOI_SPEC = {0: "i", 1: "o", 2: "o", 3: "o", 4: "o", 5: "o"}
VISUAL_PART_SPEC = {0: "s", 1: "s", 2: "s", 3: "s", 4: "s", 5: "s", 10: "i",
                    15: "s"}   # client characterVisual: 15 = WeaponItemId


def test_main_player_equip_map_holds_only_worn_items():
    """character.equip (main_player_create field 9) must contain ONE gameitem
    per worn slot with indexId = 10000 + slot (the id the client echoes back
    on unequip), the real itemId, quality at tag 6 (not tag 2/bindflag),
    appraise=1, and the item's random attributes.

    Regression: the old patch left phantom template elements in empty slots
    and wrote quality into tag 2 (bindflag), so unequip hit the wrong item,
    the bag/world model showed stale gear, and the client-computed power
    mismatched the server.
    """
    wp = WorldPlayer(None, 9001, "GearTest", level=1, profession=0)
    # slots 0,1,3,5 worn; 2 and 4 empty
    equip = [(0, 20001, 3), (1, 20002, 2), (3, 20004, 4), (5, 20006, 1)]
    attrs = {iid: {"quality": q, "level": 2, "appraise": 1,
                   "random_attri": [{"index": 0, "id": 1001, "value": 15,
                                     "quality": 0}]}
             for _, iid, q in equip}
    def _split_elems(blob):
        out, pos = [], 0
        while pos + 4 <= len(blob):
            n = int.from_bytes(blob[pos:pos + 4], "little")
            pos += 4
            out.append(blob[pos:pos + n])
            pos += n
        return out

    blob = encode_main_player_create(wp, equip=equip, equip_attrs=attrs)
    body = sproto.decode_typed(blob, {0: "o", 1: "o"})
    char = sproto.decode_typed(sproto.as_bytes(body[0]), CHARACTER_FULL_SPEC)
    elems = _split_elems(sproto.as_bytes(char[9]))
    by_slot = {slot: (str(iid), q) for slot, iid, q in equip}
    assert len(elems) == len(equip), \
        "equip map must have one element per worn slot (no phantom entries)"
    seen_slots = set()
    for elem in elems:
        d = sproto.decode_typed(sproto.as_bytes(elem), GAMEITEM_SPEC)
        slot = d[0] - 10000
        assert slot in by_slot and slot not in seen_slots
        seen_slots.add(slot)
        assert d[1] == by_slot[slot][0]
        assert d[6] == by_slot[slot][1]     # quality on tag 6
        assert d[8] == 1                     # appraised -> take-off, not appraise
        assert d.get(9), "random_attri must be carried so client power matches"
    assert seen_slots == set(by_slot)


def test_main_player_visual_shows_equipped_models():
    """characterVisual (main_player_create field 6) Head/Body/Leg/Weapon ids
    must come from the equipped pieces' EquipData.ModelId, so the in-world
    character wears the gear instead of the bare base model."""
    wp = WorldPlayer(None, 9002, "VisualTest", level=1, profession=0)
    equip = [(0, 10001, 3), (1, 10002, 2), (2, 10003, 4), (3, 10004, 1)]
    blob = encode_main_player_create(wp, equip=equip, equip_attrs={})
    body = sproto.decode_typed(blob, {0: "o", 1: "o"})
    char = sproto.decode_typed(sproto.as_bytes(body[0]), CHARACTER_FULL_SPEC)
    vis = sproto.decode_typed(sproto.as_bytes(char[6]), VISUAL_SPEC)
    assert vis[1] == "100"                    # ModeId (XD_A) unchanged
    assert vis[2] == "XD_A_T"                 # HeadId = equipped helmet model
    assert vis[3] == "XD_A_S"                 # BodyId = equipped chest model
    assert vis[4] == "XD_A_X"                 # LegId  = equipped legs model
    assert vis[5] == "XD_A_WQ"                # WeaponId = equipped weapon model

    # a higher-tier chest must actually change the body part (not stay base)
    equip2 = [(0, 10001, 3), (1, 10002, 2), (2, 10603, 4), (3, 10004, 1)]
    blob2 = encode_main_player_create(wp, equip=equip2, equip_attrs={})
    char2 = sproto.decode_typed(
        sproto.decode_typed(blob2, {0: "o", 1: "o"})[0], CHARACTER_FULL_SPEC)
    vis2 = sproto.decode_typed(sproto.as_bytes(char2[6]), VISUAL_SPEC)
    assert vis2[3] == "XD_G_S"                # tier-7 chest changes the body


def test_character_overview_visual_reflects_worn_gear():
    """The pick screen builds the 3D model from character_overview.visual
    (FakeObjLogic.InitFakeObject), so the overview must carry the worn
    head/body/leg/weapon ModelId rows — not the bare base parts. Decodes with
    the client's characterVisual DECODE switch (14 = mount_color, 15 =
    WeaponItemId — the property set_field indices disagree)."""
    row = {"id": 42, "name": "Outfit", "level": 80, "profession": 1,
           "created_at": 1234}
    equip = [(0, 20001, 3), (1, 20002, 2), (2, 20003, 4), (3, 20004, 1)]
    blob = encode_character_overview(row, power=900, equip=equip)
    ov = sproto.decode_typed(sproto.as_bytes(blob),
                             {0: "i", 1: "o", 2: "o", 3: "o", 4: "i"})
    vis = sproto.decode_typed(sproto.as_bytes(ov[3]),
                              {2: "s", 3: "s", 4: "s", 5: "s", 15: "s"})
    # Boxer base is QJ_A; worn gear overrides each mesh by slot.
    assert vis[2] == "QJ_A_T"     # head (slot 1)
    assert vis[3] == "QJ_A_S"     # body (slot 2)
    assert vis[4] == "QJ_A_X"     # leg  (slot 3)
    assert vis[5] == "QJ_A_WQ"    # weapon (slot 0) model name
    assert vis[15] == "QJ_A_WQ"   # WeaponItemId at DECODE tag 15 (not 14)
    # without equip the base parts remain
    blob = encode_character_overview(row, power=900)
    ov = sproto.decode_typed(sproto.as_bytes(blob),
                             {0: "i", 1: "o", 2: "o", 3: "o", 4: "i"})
    vis = sproto.decode_typed(sproto.as_bytes(ov[3]),
                              {0: "s", 1: "s", 2: "s", 3: "s", 4: "s",
                               5: "s", 15: "s"})
    assert vis[1] == "104" and vis[2] == "QJ_A_T" and vis[4] == "QJ_A_X"
    assert vis[5] == "QJ_A_WQ" and vis[15] == "QJ_A_WQ"


def test_aoi_update_attribute_forwards_equipped_visual():
    """aoi_update_attribute carries the equipped part models so equipping in
    the world swaps the mesh (and keeps WeaponItemId for the Equip panel)."""
    parts = {2: "XD_A_T", 3: "XD_G_S", 4: "XD_A_X", 5: "XD_A_WQ"}
    blob = P.encode_aoi_update_attribute(
        7, 100, 0, 1, 100, gold=5, weapon_item_id="10001", visual_parts=parts)
    char = sproto.decode_typed(
        sproto.decode_typed(sproto.as_bytes(blob), {0: "o"})[0], AOI_SPEC)
    vis = sproto.decode_typed(sproto.as_bytes(char[4]), VISUAL_PART_SPEC)
    assert vis[2] == "XD_A_T"
    assert vis[3] == "XD_G_S"
    assert vis[5] == "XD_A_WQ"
    assert vis[15] == "10001"           # WeaponItemId tag 15, not 14
    assert 14 not in vis                # 14 is mount_color (must stay clear)
    prop = sproto.decode_typed(sproto.as_bytes(char[5]), PROPERTY_SPEC)
    assert prop[13] == 5


def _split_object_stream(blob: bytes) -> list:
    """Client-style element split: consecutive (u32 len + object) chunks."""
    out, off = [], 0
    while off + 4 <= len(blob):
        n = int.from_bytes(blob[off:off + 4], "little")
        off += 4
        out.append(blob[off:off + n])
        off += n
    return out


RANDOM_ATTRI_SPEC = {0: "i", 1: "i", 2: "i", 3: "i", 4: "s", 5: "s"}


def test_aoi_update_attribute_push_body_matches_client():
    """aoi_update_attribute must be pushed with the request body VERBATIM
    (push_raw): field 0 is ONE character_aoi_attribute object. Wrapping the
    encoder output in another field 0 makes the client read the nested
    {0:...} length as character_aoi_attribute.id and abort the frame with
    'read invalid integer size (N)' — which was freezing the loading screen
    right after main_player_create. Also pins combValue on tag 3."""
    frame = P.encode_frame_raw(
        P.AOI_UPDATE_ATTRIBUTE,
        P.encode_aoi_update_attribute(7, 100, 0, 1, 100, comb_value=555))
    payload = sproto.FrameDecoder().feed(frame)[0]
    msg = P.parse_frame(payload)
    assert msg.type == P.AOI_UPDATE_ATTRIBUTE
    char = sproto.decode_typed(sproto.as_bytes(msg.body[0]), AOI_SPEC)
    assert char[0] == 7                     # integer id, not a blob length
    ao = sproto.decode_typed(sproto.as_bytes(char[1]),
                             {0: "i", 1: "i", 2: "i", 3: "i"})
    assert ao[2] == 1                       # level
    assert ao[3] == 555                     # combValue on tag 3 (not 16)


def test_random_attri_map_decodes_as_client_map():
    """gameitem.random_attri must be the CONSECUTIVE (u32 len + object)
    element stream the client's read_map consumes (key = value.index), and
    an empty set must encode as a ZERO-length stream — the old code encoded
    {tag: bytes} object tags and, for empty, an empty sproto object, both of
    which made GameItem.decode throw ('error array object' / 'error array
    size') and drop the whole main_player_create bump."""
    ra = [{"index": 0, "id": 1001, "value": 15, "quality": 0},
          {"index": 1, "id": 1002, "value": 20, "quality": 1}]
    blob = P.encode_random_attri_map(ra)
    elems = _split_object_stream(blob)
    assert len(elems) == 2
    d0 = sproto.decode_typed(elems[0], RANDOM_ATTRI_SPEC)
    assert d0[0] == 0 and d0[1] == 1001 and d0[2] == 15 and d0[3] == 0
    d1 = sproto.decode_typed(elems[1], RANDOM_ATTRI_SPEC)
    assert d1[0] == 1 and d1[1] == 1002 and d1[3] == 1
    assert P.encode_random_attri_map([]) == b""


@pytest.mark.asyncio
async def test_login_info_burst_is_answered(server):
    """The client fires request_activity_info(225) + friends right after
    login; every one must get its dedicated ret_* response (possibly empty).

    Previously the server dropped them ("unhandled protocol tag"), leaving
    those UI panels waiting on a response forever.
    """
    srv, gate_port, game_port = server
    # a real client fires this burst after character_pick (in-world), so the
    # handlers have a character to answer for
    c, _char_id = await login_and_pick(game_port, "Burst")

    burst = {
        225: 619,   # request_activity_info -> ret_request_activity_info
        227: 623,   # dance
        195: 599,   # guild boss
        252: 640,   # sign 30-day info
        253: 641,   # sign week info
        257: 645,   # invest pack
        258: 646,   # daily buy
        261: 649,   # daily active
        278: 658,   # retrieve info
        296: 674,   # level reward
        299: 678,   # vip info
        310: 684,   # domin info
        313: 686,   # dance state info -> sync_dance_state_info
        319: 689,   # guild map info
    }
    for req_tag, ret_tag in burst.items():
        resp = await c.rpc(req_tag, {})
        assert resp is not None, f"tag {req_tag} must be answered"
        # one-way requests are answered by a session-less push on ret_tag
        assert resp.type == ret_tag
        assert P.RESPONSE_ALIASES.get(req_tag) == ret_tag
    await c.close()


def test_character_aoi_blob_uses_aoi_tags():
    """aoi_add carries character_aoi (movement=5, visual=1), NOT character."""
    movement = P.encode_movement({"x": 1, "y": 0, "z": 2, "o": 0})
    blob = encode_character_aoi_blob(7, "AoiGuy", 2, movement,
                                     profession=2)
    d = sproto.decode_typed(blob, CHARACTER_AOI_SPEC)
    assert d[0] == 7
    vis = sproto.decode_typed(sproto.as_bytes(d[1]), VISUAL_SPEC)
    assert vis[1] == "105"                   # NQS_A model
    general = sproto.decode_typed(sproto.as_bytes(d[2]), GENERAL_SPEC)
    assert general[1] == 2                   # profession
    move = sproto.decode_typed(sproto.as_bytes(d[5]), MOVEMENT_SPEC)
    assert 0 in move
    rt = sproto.decode_typed(sproto.as_bytes(d[6]), RUNTIME_SPEC)
    assert 7 in rt                           # attribute_all (mov speed)


def test_character_overview_blob():
    """character_list / character_create carry character_overview objects
    whose general/attribute_other/visual/createtime are all dereferenced."""
    row = {"id": 5, "name": "Over", "level": 4, "sex": 0,
           "profession": 1, "created_at": 1700000000}
    blob = encode_character_overview(row)
    d = sproto.decode_typed(blob, OVERVIEW_SPEC)
    assert d[0] == 5
    general = sproto.decode_typed(sproto.as_bytes(d[1]), GENERAL_SPEC)
    assert general[1] == 1                   # profession
    attr = sproto.decode_typed(sproto.as_bytes(d[2]), {0: "i", 1: "i"})
    assert attr[0] == 4                      # attribute_overview.level
    vis = sproto.decode_typed(sproto.as_bytes(d[3]), VISUAL_SPEC)
    assert vis[1] == "104"
    assert d[4] == 1700000000                # createtime


@pytest.mark.asyncio
async def test_real_client_world_entry_flow(server):
    """pick -> (push) enter_map + main_player_create -> map_ready -> (push) aoi/npc.

    Regression: main_player_create MUST arrive WITHOUT the client sending
    map_ready first. The real client sends map_ready only after its main
    player spawned (IsSceneReady), so waiting for map_ready first freezes
    the loading window at 90% forever.
    """
    srv, gate_port, game_port = server
    c, char_id = await _login_and_create(game_port, "FlowRider")

    # 1) the server must PUSH enter_map {mapInfoId(0), line_index(1),
    # line_count(2)} — parsed by the test client with the push spec
    enter = await c.next_push(P.ENTER_MAP)
    assert enter is not None, "server must push enter_map after pick"
    assert sproto.as_str(enter.body[0]) == "11"

    # 2) main_player_create must follow immediately — the client buffers it
    # during the scene load and spawns the player from it. It must NOT be
    # gated on map_ready (that ordering deadlocks the real client at 90%).
    mpc = await c.next_push(P.MAIN_PLAYER_CREATE)
    assert mpc is not None, \
        "main_player_create must arrive before map_ready is sent"
    # the push body IS main_player_create.request:
    #   field 0 = character blob, field 1 = movement blob
    char = sproto.decode_typed(sproto.as_bytes(mpc.body[0]), CHARACTER_SPEC)
    assert char[0] == char_id
    move = sproto.decode_typed(sproto.as_bytes(char[7]), MOVEMENT_SPEC)
    assert move is not None and 0 in move
    pos = sproto.decode_typed(sproto.as_bytes(move[0]), POSITION_SPEC)
    assert set(pos.keys()) == {0, 1, 2, 3}
    # everything ObjInitPlayerData hard-dereferences must be present
    assert 2 in char and 5 in char and 6 in char and 13 in char

    # the standalone movement field (tag 1) is a valid movement blob too
    move2 = sproto.decode_typed(sproto.as_bytes(mpc.body[1]), MOVEMENT_SPEC)
    assert 0 in move2

    # 3) the client (now past the loading window) answers map_ready and the
    # server delivers the world contents: aoi/npc bursts, and no duplicate
    # main_player_create (the client ignores a second one anyway).
    await c.send_request(P.MAP_READY, {})
    # the world entry must also seed the rewarded-ad counters (the client's
    # video button is dead while VideoTimes == VideoMaxTimes and blank
    # without the per-ad diamond)
    ad = await c.next_push(P.SYNC_WATCH_VIDEO_INFO, timeout=3.0)
    assert ad is not None, "map_ready must push sync_watch_video_info"
    assert ad.body[1] > ad.body[0], \
        "max_times must exceed used times so the video button enables"
    assert ad.body[2] > 0, "every_time (diamond per ad) must be set"
    npc = await c.next_push(P.NPC_CREATE, timeout=3.0)
    assert npc is not None, "map npcs must be pushed after map_ready"
    assert sproto.decode_typed(sproto.as_bytes(npc.body[0]),
                               {1: "s"})[1], "npc blob must carry npcdataid"
    dup = await c.next_push(P.MAIN_PLAYER_CREATE, timeout=0.5)
    assert dup is None, "main_player_create must not be re-sent after map_ready"

    await c.close()


@pytest.mark.asyncio
async def test_map_ready_without_pick_is_ignored(server):
    srv, gate_port, game_port = server
    c = await _connect(game_port)
    await c.rpc(P.VISITOR, {})
    # map_ready with no pending world entry must not crash or join a map
    await c.send_request(P.MAP_READY, {})
    await asyncio.sleep(0.1)
    assert srv.world.maps == {}
    await c.close()


@pytest.mark.asyncio
async def test_gate_handoff_closes_connection_when_world_not_entered(server):
    """v235 gate -> game handoff (boot-stuck guard).

    With GATE_HANDOFF_CLOSE armed, the picked gate connection is closed ~1.5 s
    after pick when the client never proves it is in-world (the real client
    reloads the scene on a fresh connection and map_readys there; the server
    re-kicks world entry in h_map_ready).
    """
    srv, gate_port, game_port = server
    old = config.GATE_HANDOFF_CLOSE
    config.GATE_HANDOFF_CLOSE = True
    try:
        import time
        c, _ = await _login_and_create(game_port, "HandoffA")
        await c.next_push(P.ENTER_MAP)
        # never send map_ready -> the gate must be closed by the server.
        # drain the world-entry burst, then expect EOF (the 1.5 s close).
        eof = False
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                data = await asyncio.wait_for(
                    c.reader.read(4096), deadline - time.monotonic())
            except asyncio.TimeoutError:
                break
            if not data:
                eof = True
                break
        assert eof, "gate connection must be closed for the handoff"
    finally:
        config.GATE_HANDOFF_CLOSE = old
    await c.close()


@pytest.mark.asyncio
async def test_gate_handoff_keeps_world_entered_connection(server):
    """A connection that enters the world survives the handoff window."""
    srv, gate_port, game_port = server
    old = config.GATE_HANDOFF_CLOSE
    config.GATE_HANDOFF_CLOSE = True
    try:
        c, _ = await _login_and_create(game_port, "HandoffB")
        await c.next_push(P.ENTER_MAP)
        await c.next_push(P.MAIN_PLAYER_CREATE)
        await c.send_request(P.MAP_READY, {})   # enter the world on this conn
        await asyncio.sleep(2.0)                 # past the 1.5 s handoff window
        resp = await c.rpc(P.REFRESH_ONLINE_STATE, {})
        assert resp is not None, "in-world connection must stay alive"
    finally:
        config.GATE_HANDOFF_CLOSE = old
    await c.close()


@pytest.mark.asyncio
async def test_aoi_add_uses_character_aoi_blob(server):
    """aoi_add bodies carry SprotoType.character_aoi at tag 0 DIRECTLY.

    The client's aoi_add.request decodes field 0 with
    `read_obj<character_aoi>` — the push body IS `{0: character_aoi}`, so the
    value of field 0 on the wire is the character_aoi object itself. The old
    server wrapped the encoder's full body again (`{0: encode_aoi_add(wp)}`);
    that made field 0 a NESTED envelope whose tag-0 value is a blob, and the
    client prematurely ended the character_aoi decode trying to read that
    blob's length as `id` ("read invalid integer size") — so no observer ever
    saw another player spawn. (The previous test decrypted the very double
    wrap instead of the client layout, passing for the wrong reason.)
    """
    srv, gate_port, game_port = server
    a, _ = await _login_and_create(game_port, "AoiA")
    b, b_id = await _login_and_create(game_port, "AoiB",
                                      account=fresh_account(srv))

    for c in (a, b):
        await c.next_push(P.ENTER_MAP)
        await c.send_request(P.MAP_READY, {})
        await c.next_push(P.MAIN_PLAYER_CREATE)

    # AoiA must receive AoiB through aoi_add with movement at tag 5
    aoi = await a.next_push(P.AOI_ADD, timeout=3.0)
    assert aoi is not None, "aoi_add for the second player"
    # field 0 decodes as character_aoi WITHOUT any extra unwrap step
    char = sproto.decode_typed(sproto.as_bytes(aoi.body[0]),
                               CHARACTER_AOI_SPEC)
    assert char[0] == b_id
    # character_aoi: movement=5, visual=1, general=2, attribute_other=3
    assert 7 not in char, "aoi_add must use character_aoi, not character"
    assert 5 in char and 1 in char and 2 in char

    await a.close()
    await b.close()


# character_aoi_move (aoi_update_move/aoi_stop_move field 0):
#   {0: id int, 1: movement obj, 2: walk bool}
AOI_MOVE_SPEC = {0: "i", 1: "o", 2: "b"}


class _FakeWorldPlayer:
    def __init__(self, moving=True):
        self.char_id = 7
        self.walk = moving

    def movement_blob(self):
        return P.encode_movement(
            {"x": 100, "y": 5, "z": 200, "o": 90})


def test_aoi_remove_field0_is_bare_integer():
    """World.leave's aoi_remove push carries {characterId(0)} as a plain INT.

    The client reads field 0 with read_integer and Removes the object by id;
    encoding `{0: <object>}` instead made the client read the 2-byte object
    length as characterId and delete the wrong object.
    """
    frame = P.encode_frame(P.AOI_REMOVE, None, {0: 9001})
    payload = sproto.FrameDecoder().feed(frame)[0]
    msg = P.parse_frame(payload, response=True)
    # wire is a single field-0 integer (tag0 varint + value), not an object:
    assert msg.body[0] == 9001
    assert sproto.encode_object(msg.body) == sproto.encode_object({0: 9001})


def test_aoi_update_move_body_is_single_wrapped():
    """h_move's aoi_update_move(510) push must be `{0: character_aoi_move}`.

    encode_aoi_update_move already returns the FULL push body; the old
    handler wrapped it again as `{0: <full body>}`, so the client's
    read_obj<character_aoi_move> hit a NESTED envelope and threw
    "read invalid integer size (30)" — other players never moved.
    """
    frame = P.encode_frame_raw(P.AOI_UPDATE_MOVE, encode_aoi_update_move(
        _FakeWorldPlayer(moving=True)))
    payload = sproto.FrameDecoder().feed(frame)[0]
    msg = P.parse_frame(payload)
    assert msg.type == P.AOI_UPDATE_MOVE
    m = sproto.decode_typed(sproto.as_bytes(msg.body[0]), AOI_MOVE_SPEC)
    assert m[0] == 7              # id is the plain int, not a blob length
    mov = sproto.decode_typed(sproto.as_bytes(m[1]), MOVEMENT_SPEC)
    assert 0 in mov               # position object present
    assert m[2] is True
    # and it must NOT decode as the old double-wrapped envelope
    # (reading the integer `id` as an object length raises SprotoError, or
    # runs past the buffer into struct.error)
    with pytest.raises((sproto.SprotoError, struct.error)):
        sproto.decode_typed(sproto.as_bytes(msg.body[0]), {0: "o"})


@pytest.mark.asyncio
async def test_move_relays_stop_as_aoi_stop_move(server):
    """A move frame with moving=false is relayed as aoi_stop_move(513).

    The receiving client's aoi_update_move handler only AddMovePoint-s (it
    never stops), so a mover that reports not-moving must produce the 513
    aoi_stop_move push the client uses to InterruptMove — otherwise a ghost
    keeps drifting toward the last relayed point forever.
    """
    srv, gate_port, game_port = server
    a, _ = await _login_and_create(game_port, "MoveA")
    b, _ = await _login_and_create(game_port, "MoveB",
                                   account=fresh_account(srv))
    for c in (a, b):
        await c.next_push(P.ENTER_MAP)
        await c.send_request(P.MAP_READY, {})
        await c.next_push(P.MAIN_PLAYER_CREATE)

    aoi = await b.next_push(P.AOI_ADD, timeout=3.0)
    assert aoi is not None, "A knows B before B moves"

    pos = {"x": 100, "y": 5, "z": 200, "o": 90}
    await a.send_request(P.MOVE, {
        0: P.encode_position(**pos),
        1: True, 2: 1, 3: 3500})
    move = await b.next_push(P.AOI_UPDATE_MOVE, timeout=3.0)
    assert move is not None
    m = sproto.decode_typed(sproto.as_bytes(move.body[0]), AOI_MOVE_SPEC)
    assert 0 in m and m[1] is not None       # id + movement object present

    # now A stops: the next movement-related push to B carries 513
    await a.send_request(P.MOVE, {
        0: P.encode_position(**pos),
        1: False, 2: 1, 3: 0})
    stop = await b.next_push(P.AOI_STOP_MOVE, timeout=3.0)
    assert stop is not None, "stopping mover relays aoi_stop_move(513)"
    sm = sproto.decode_typed(sproto.as_bytes(stop.body[0]), AOI_MOVE_SPEC)
    assert 0 in sm and 1 in sm
    assert sm[2] is False

    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_sync_skill_info_parses_with_client_schema(server):
    """sync_skill_info: map<string, skill_info> — skillId must be a STRING.

    The real client crashed with "Exception: invalid pos" in
    SprotoType.skill_info.decode() when the server sent skillId as an
    integer (read_string on an int-encoded field runs off the buffer),
    killing the packet loop and freezing the loading window at 90%.
    """
    srv, gate_port, game_port = server
    c, char_id = await _login_and_create(game_port, "SkillStr")

    skill = await c.next_push(P.SYNC_SKILL_INFO)
    assert skill is not None, "sync_skill_info pushed after pick"
    # client: deserialize.read_map((skill_info v) => v.skillId) == object array
    entries = decode_object_array(skill.body[0])
    assert entries, "at least one skill synced"
    for entry in entries:
        d = sproto.decode_typed(sproto.as_bytes(entry),
                                {0: "s", 1: "i"})
        assert isinstance(d[0], str) and d[0], "skillId must be a string"
        assert d[0].isdigit()
    await c.close()


@pytest.mark.asyncio
async def test_syn_friend_info_single_object(server):
    """syn_friend_info carries ONE friend_info object at tag 0 (fields:
    characterId(0), friendId(1), name(2), level(3), profession(4))."""
    srv, gate_port, game_port = server
    a, a_id = await _login_and_create(game_port, "FriendSyncA")
    b, b_id = await _login_and_create(game_port, "FriendSyncB",
                                      account=fresh_account(srv))
    for c in (a, b):
        await c.next_push(P.ENTER_MAP)
        await c.send_request(P.MAP_READY, {})
        await c.next_push(P.MAIN_PLAYER_CREATE)
    await a.drain(0.3)

    # ret_add_friend must be a PUSH (no client SetResponse on add_friend)
    await a.send_request(P.ADD_FRIEND, {0: b_id})
    push_add = await a.next_push(P.RET_ADD_FRIEND, timeout=1.5)
    assert push_add is not None
    fr = sproto.decode_typed(sproto.as_bytes(push_add.body[0]),
                             {0: "i", 1: "i", 2: "s", 3: "i"})
    assert fr[0] == b_id and fr[1] == b_id and fr[2] == "FriendSyncB"

    # any syn_friend_info push must parse as a single friend_info
    push = await a.next_push(P.SYN_FRIEND_INFO, timeout=1.5)
    if push is not None:
        d = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                                {0: "i", 1: "i", 2: "s", 3: "i"})
        assert d[2] == "FriendSyncB"
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_request_change_pk_mode_broadcast(server):
    """request_change_pk_mode(226) persists the mode (characters.pk_mode) and
    repaints it for nearby clients with an aoi_update_attribute push whose
    attribute_other.pkMode (tag 16) the real client reads as the in-world
    character's PkMode. The requesting client sets its own flag locally."""
    srv, gate_port, game_port = server
    a, a_id = await _login_and_create(game_port, "PkModeA")
    b, b_id = await _login_and_create(game_port, "PkModeB",
                                      account=fresh_account(srv))
    # put both in the main city (h_enter_map joins the world)
    await a.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await b.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await a.drain(0.3)
    await b.drain(0.3)
    # drop the pick-time self aoi_update_attribute (char's own id) so the
    # next one we see is the pk-mode broadcast
    a.pushes.clear()
    b.pushes.clear()
    await a.send_request(P.REQUEST_CHANGE_PK_MODE, {0: 1})
    push = await b.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2.0)
    assert push is not None
    ca = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                             {0: "i", 1: "o", 2: "o", 3: "o", 4: "o", 5: "o"})
    assert ca[0] == a_id
    attrs = sproto.decode_typed(sproto.as_bytes(ca[1]),
                                {0: "i", 1: "i", 2: "i", 3: "i", 16: "i"})
    assert attrs[16] == 1
    assert srv.db.get_character(a_id)["pk_mode"] == 1
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_player_vs_player_attack_syncs_hp(server):
    """local_character_attack(128) is gated by PK mode and, when allowed,
    applies the reported damage to the target's HP and pushes the new
    authoritative HP via aoi_update_attribute to the target and onlookers."""
    srv, gate_port, game_port = server
    a, a_id = await _login_and_create(game_port, "PvpA")
    b, b_id = await _login_and_create(game_port, "PvpB",
                                      account=fresh_account(srv))
    await a.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await b.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await a.drain(0.35)
    await b.drain(0.35)
    a.pushes.clear()
    b.pushes.clear()

    hp0, max_hp = srv.db.get_hp(b_id)
    assert hp0 == max_hp

    # a peace-mode attacker's report is ignored (client wouldn't send it)
    await a.send_request(P.LOCAL_CHARACTER_ATTACK, {0: b_id, 1: 999, 2: "1"})
    await asyncio.sleep(0.2)
    assert srv.db.get_hp(b_id)[0] == max_hp
    b.pushes.clear()

    # switch A to "all" mode, then attack B for a fixed 500
    await a.send_request(P.REQUEST_CHANGE_PK_MODE, {0: 1})
    await b.drain(0.4)
    b.pushes.clear()
    await a.send_request(P.LOCAL_CHARACTER_ATTACK, {0: b_id, 1: 500, 2: "1"})

    push = await b.next_push(P.AOI_UPDATE_ATTRIBUTE, timeout=2.0)
    assert push is not None
    ca = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                             {0: "i", 1: "o", 2: "o", 3: "o", 4: "o", 5: "o"})
    assert ca[0] == b_id
    attrs = sproto.decode_typed(sproto.as_bytes(ca[1]),
                                {0: "i", 1: "i", 2: "i", 3: "i", 16: "i"})
    assert attrs[0] == max_hp - 500
    assert attrs[16] == 0
    assert srv.db.get_hp(b_id)[0] == max_hp - 500

    # the damage popup rides show_damage_board(511) — the ONLY damage-board
    # tag NetReceiver wires (accept_damge 111 is client->server and would be
    # dropped) — with an object array of acceptdamge (target id, damage)
    board = await a.next_push(P.SHOW_DAMAGE_BOARD, timeout=2.0)
    assert board is not None, "show_damage_board push for the pvp hit"
    assert await a.next_push(P.ACCEPT_DAMGE, timeout=0.2) is None
    entries = board.body[0]
    assert isinstance(entries, list) and len(entries) == 1
    hit = sproto.decode_typed(entries[0],
                              {0: "i", 1: "i", 2: "s", 3: "s", 4: "i"})
    assert hit[0] == b_id and hit[1] == 500

    # lethal blow -> hp floors at 0 and the death notice (revive prompt)
    # goes out to the map for the target
    b.pushes.clear()
    await a.send_request(P.LOCAL_CHARACTER_ATTACK,
                         {0: b_id, 1: max_hp, 2: "1"})
    relife = await b.next_push(P.NOTICE_RELIFE_PLAYER, timeout=2.0)
    assert relife is not None
    assert relife.body[3] == b_id and relife.body[4] == "PvpB"
    assert srv.db.get_hp(b_id)[0] == 0
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_accept_damage_batch_rebroadcast_as_damage_board(server):
    """The client's accept_damge(111) batch (SkillLogic sends it after every
    hit loop) is client->server only — NetReceiver has no accept_damge HANDLER
    — so the server mirrors the batch back as show_damage_board(511), which
    IS handled, instead of echoing tag 111 (which the client would drop).
    """
    srv, gate_port, game_port = server
    c, char_id = await _login_and_create(game_port, "DmgBatch")
    await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await c.drain(0.4)
    c.pushes.clear()

    batch = P.encode_damage_board([
        P.encode_acceptdamge(char_id, 77, "3", cri=True),
        P.encode_acceptdamge(char_id + 1, 66, "1"),
    ])
    await c.send_request(P.ACCEPT_DAMGE, {0: batch})
    board = await c.next_push(P.SHOW_DAMAGE_BOARD, timeout=2.0)
    assert board is not None, "show_damage_board rebroadcast of the batch"
    assert await c.next_push(P.ACCEPT_DAMGE, timeout=0.2) is None
    entries = board.body[0]
    assert isinstance(entries, list) and len(entries) == 2
    hit0 = sproto.decode_typed(entries[0],
                               {0: "i", 1: "i", 2: "s", 3: "s", 4: "i"})
    hit1 = sproto.decode_typed(entries[1],
                               {0: "i", 1: "i", 2: "s", 3: "s", 4: "i"})
    assert (hit0[0], hit0[1], hit0[4]) == (char_id, 77, 1)
    assert (hit1[0], hit1[1]) == (char_id + 1, 66)
    await c.close()


@pytest.mark.asyncio
async def test_relife_player_broadcasts_aoi_character(server):
    """relife_player(132) revives to max HP and broadcasts aoi_relife_player
    (512) carrying a character blob (id + movement.pos), which is how the
    client's ObjMainPlayer/ObjOtherPlayer OnRelife is triggered."""
    srv, gate_port, game_port = server
    a, a_id = await _login_and_create(game_port, "RelifeA")
    b, b_id = await _login_and_create(game_port, "RelifeB",
                                      account=fresh_account(srv))
    await a.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await b.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    await a.drain(0.35)
    await b.drain(0.35)
    a.pushes.clear()
    b.pushes.clear()

    # kill B
    _, max_hp = srv.db.get_hp(b_id)
    await a.send_request(P.REQUEST_CHANGE_PK_MODE, {0: 1})
    await b.drain(0.4)
    await a.send_request(P.LOCAL_CHARACTER_ATTACK,
                         {0: b_id, 1: max_hp, 2: "1"})
    assert await b.next_push(P.NOTICE_RELIFE_PLAYER, timeout=2.0) is not None
    b.pushes.clear()
    a.pushes.clear()

    # B revives in place. aoi_relife_player.request carries a nested
    # character_relife object whose layout is id(0), attribute_other(1),
    # movement(2) — NOT the full `character` type (movement at 7); the
    # client's aoi_relife_player_handler reads character.movement.pos, so
    # the blob must carry movement at tag 2.
    await b.send_request(P.RELIFE_PLAYER, {})
    upb = await b.next_push(P.AOI_RELIFE_PLAYER, timeout=2.0)
    upa = await a.next_push(P.AOI_RELIFE_PLAYER, timeout=2.0)
    for up in (upa, upb):
        assert up is not None
        char = sproto.decode_typed(sproto.as_bytes(up.body[0]),
                                   {0: "i", 2: "o"})
        assert char[0] == b_id
        move = sproto.decode_typed(sproto.as_bytes(char[2]), {0: "o"})
        assert move[0] is not None     # movement.pos present
    assert srv.db.get_hp(b_id)[0] == max_hp
    await a.close()
    await b.close()


@pytest.mark.asyncio
async def test_change_potion_persists_potion_index(server):
    """change_potion(185) stores the selected quick-use potion and the next
    spawn blob carries it as character.potionIndex (tag 12)."""
    srv, _gate, game_port = server
    c, char_id = await _login_and_create(game_port, "PotionUser")
    await c.drain(0.4)
    await c.send_request(P.CHANGE_POTION, {0: 40002})
    await asyncio.sleep(0.2)
    assert srv.db.get_character(char_id)["potion_index"] == 40002
    # respawn via enter_map -> main_player_create; tag 12 must be 40002
    resp = await c.rpc(P.ENTER_MAP, {0: "11", 1: 0, 2: 1})
    mpc = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                              {0: "o", 1: "o"})
    char_blob = sproto.decode_typed(sproto.as_bytes(mpc[0]), {12: "i"})
    assert char_blob.get(12) == 40002
    await c.close()


@pytest.mark.asyncio
async def test_sync_common_data_carries_seal_state(server):
    """sync_common_data(614) must send server_level + start_time so the
    client's PlayerCommonData.ServerLevelSealRatio() does NOT start silently
    inhibiting displayed exp: without the tags mServerLevel defaults to 0 and
    past level ~4 the client looks up LevelSealData[(level-0)] (inhibit <1.0).
    The revival server reports an INACTIVE seal: server_level = MAX_LEVEL and
    a start_time in the future (next-seal countdown -> ratio 1.0)."""
    now = int(time.time())
    srv, _gate, game_port = server
    c, char_id = await _login_and_create(game_port, "SealUser")
    try:
        scd = await c.next_push(P.SYNC_COMMON_DATA, timeout=5.0)
        assert scd is not None, "world entry must push sync_common_data"
        # client wire tags: 12=seed, 13=server_level, 14=start_time
        assert scd.body[13] == config.MAX_LEVEL, \
            "server_level reports the max open level (no active seal)"
        assert scd.body[14] > now, \
            "start_time in the future keeps the seal countdown active"
        assert scd.body[4] == 10000, \
            "pvp_scale must ride wire tag 4 (1.0) -- not daily refresh (3)"
        assert scd.body[12] is not None
        assert scd.body[0] > 0
    finally:
        await c.close()
