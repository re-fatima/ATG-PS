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


def test_friends_scenario():
    """Friends panel (159/160/126 -> 570/571/534) driven by the ORIGINAL
    client: a fresh account pulls the random-online list, searches by name and
    refreshes friend useinfo; every ret push decodes through the client's own
    read_map (that's what would crash on a wire mismatch)."""
    r = _run(os.path.join(SCENARIOS, "friends.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc req_random_online_character_list [159] sent (fire-and-forget)" in out, out
    assert "push ret_random_online_character_list [570] decoded=request" in out, out
    assert "expect HasFriend_list == True" in out, out
    assert "rpc search_online_character_by_name [160] sent (fire-and-forget)" in out, out
    assert "push ret_search_online_character_by_name [571] decoded=request" in out, out
    assert "rpc request_update_friend_useinfo [126] sent (fire-and-forget)" in out, out
    assert "push ret_request_update_friend_useinfo [534] decoded=request" in out, out
    assert "expect type == 1" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_login_and_spawn_scenario():
    """The full login + world-entry burst (login_and_spawn.json) decoded by
    the ORIGINAL client request classes: enter_map/main_player_create/aoi all
    decode (the exact pushes that crashed the live client in M8)."""
    r = _run(os.path.join(SCENARIOS, "login_and_spawn.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push enter_map [503] decoded=request" in out, out
    assert "expect mapInfoId == 11" in out, out
    assert "push main_player_create [504] decoded=request" in out, out
    assert "push sync_skill_info [540] decoded=request" in out, out
    assert "push aoi_update_attribute [510] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_signin_scenario():
    """Weekly/30-day sign-in (253/255/252/254 -> 641/643/640/642) driven by
    the ORIGINAL client: claims reward pushes that also decode
    show_reward_items_tips, and the info refresh pushes carry the claimed
    day + state fields the SignIn UI reads."""
    r = _run(os.path.join(SCENARIOS, "signin.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc sign_week [255] sent (fire-and-forget)" in out, out
    assert "push ret_sign_week [643] decoded=request" in out, out
    assert "expect cur_sign == 1" in out, out
    assert "rpc request_sign_week_info [253] sent (fire-and-forget)" in out, out
    assert "push ret_request_sign_week_info [641] decoded=request" in out, out
    assert "rpc sign_30_day [254] sent (fire-and-forget)" in out, out
    assert "push ret_sign_30_day [642] decoded=request" in out, out
    assert "rpc request_sign_30_day_info [252] sent (fire-and-forget)" in out, out
    assert "push ret_request_30_day_info [640] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_team_scenario():
    """Team lifecycle (109/213/165/450/166 -> 518/574) driven by the ORIGINAL
    client: invite create -> goal reconfig (min/max level) -> list -> urge ->
    leave; update_team's client-side Team object fields all decode."""
    r = _run(os.path.join(SCENARIOS, "team.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc req_invite_team [109] sent (fire-and-forget)" in out, out
    assert "push update_team [518] decoded=request" in out, out
    assert "expect team.isVerfiy == 1" in out, out
    assert "expect team.goalId == 1" in out, out
    assert "rpc req_change_team_goal [213] sent (fire-and-forget)" in out, out
    assert "expect team.minLevel == 10" in out, out
    assert "rpc get_team_list [165] sent (fire-and-forget)" in out, out
    assert "push ret_get_team_list [574] decoded=request" in out, out
    assert "rpc leave_team [166] sent (fire-and-forget)" in out, out
    assert "expect HasTeam == False" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_damage_board_scenario():
    """In-world damage popups ride show_damage_board(511) — the ONLY
    damage-board push the client wires (accept_damge 111 is client->server).
    The attack_local_npc flow is driven with the ORIGINAL client: it decodes
    npc_create to learn the server's npc id, sends the attack, and must
    decode the returned 511 object-array (HasDamges) without throwing."""
    r = _run(os.path.join(SCENARIOS, "damage_board.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc attack_local_npc [317] sent (fire-and-forget)" in out, out
    assert "push show_damage_board [511] decoded=request" in out, out
    assert "expect HasDamges == True" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_chat_scenario():
    """Chat relay (120 -> 528) + offline queue (168 -> 579) decoded by the
    ORIGINAL client: the world chat broadcast must come back as a ret_chat
    object-list (chat_item decode includes intdata/stringdata/combValue
    fields) and req_offline_chat must re-deliver the persisted history."""
    r = _run(os.path.join(SCENARIOS, "chat.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc chat [120] sent (fire-and-forget)" in out, out
    assert "push ret_chat [528] decoded=request" in out, out
    assert "expect chat_list.Count == 1" in out, out
    assert "rpc req_offline_chat [168] sent (fire-and-forget)" in out, out
    assert "push ret_offline_chat [579] decoded=request" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_shop_scenario():
    """Shop list + purchase (143/144 -> 554/652) decoded by the ORIGINAL
    client: the shop_item object-list decodes through the client's read_obj_list
    and the buy result carries the granted shop_item + count."""
    r = _run(os.path.join(SCENARIOS, "shop.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc ask_shop_list [143] sent (fire-and-forget)" in out, out
    assert "push ret_ask_shop_list [554] decoded=request" in out, out
    assert "expect maxPage == 3" in out, out  # EQUIP_SHOP class-filtered (prof 1): 47 rows
    assert "expect shop_list.Count == 20" in out, out
    assert "rpc buy_shop_item [144] sent (fire-and-forget)" in out, out
    assert "push ret_buy_shop_item [652] decoded=request" in out, out
    assert "expect state == 0" in out, out
    assert "expect count == 1" in out, out
    assert "rpc character_list [103] decoded=response" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_shop_wire_scenario():
    """ShopData-derived fields ride the REAL client's shop_item decode:
    ask_shop_list pages 47 equip rows (prof 2) into 20-item pages and the
    client's read_obj<shop_item> parses the ShopData Limit/curNum/Price/
    PriceType tags from ret_buy_shop_item without a decode crash."""
    r = _run(os.path.join(SCENARIOS, "shop_wire_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc ask_shop_list [143] sent (fire-and-forget)" in out, out
    assert "push ret_buy_shop_item [652] decoded=request" in out, out
    assert "expect shop_list.Count == 20" in out, out
    assert "expect shop_item.ItemID == 9001" in out, out
    assert "expect shop_item.PriceType == 0" in out, out
    assert "expect shop_item.Limit == 0" in out, out
    assert "expect shop_item.curNum == 0" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_inventory_scenario():
    """Buy -> use -> sell inventory cycle decoded by the ORIGINAL client:
    the buy pushes update_item(525) with the granted gameitem (indexId saved
    and reused), ret_use_item(526) consumes one (stack left, HasGameitem),
    and selling the last one pushes an update_item WITH NO gameitem (the
    client's container Reset path)."""
    r = _run(os.path.join(SCENARIOS, "inventory.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc buy_shop_item [144] sent (fire-and-forget)" in out, out
    assert "push update_item [525] decoded=request" in out, out
    assert "expect containertype == 2" in out, out
    assert "rpc use_item [115] sent (fire-and-forget)" in out, out
    assert "push ret_use_item [526] decoded=request" in out, out
    assert "expect success == 1" in out, out
    assert "expect indexId == 1" in out, out
    assert "rpc sell_item [129] sent (fire-and-forget)" in out, out
    assert "expect HasGameitem == False" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_core_sweep_scenario():
    r = _run("tools/sim_client/scenarios/core_sweep_flow.json")
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)
    assert "push ret_buy_shop_item [652] decoded=request" in out, out
    assert "push ret_use_item [526] decoded=request" in out, out
    assert "push ret_accept_mission [520] decoded=request" in out, out


def test_big_pack_scenario():
    """Welfare / Mystery / ShopBigSale packs decoded by the ORIGINAL client:
    request_big_pack (260->648) and request_special_big_pack (274->656) ship
    the special_big_packs read_map keyed by the pack ID; buy_big_pack (272)
    after funding via rewarded ads grants the pack (reward tips + state flip).
    Also guards against the corrupt BigPackageData designer-note rows whose
    item refs don't exist in ItemData (client GetItemDataByID crash)."""
    from server import economy
    from server import game_data as GD
    rows = GD.game_tables().get("BigPackageData") or []
    junk = [str(r.get("ID")) for r in rows
            if not economy.big_package_shippable(r)]
    assert "蓝装备" in junk and "卖时装！" in junk and "紫装备" in junk, junk
    ids = [str(r.get("ID")) for r in rows
           if economy.big_package_shippable(r)
           and economy.big_package_eligible(economy._big_package_row(r), 1)]
    assert set(ids) == {"1", "2", "3", "4", "7", "601", "606"}, ids
    r = _run("tools/sim_client/scenarios/big_pack_flow.json")
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)
    assert "push ret_request_big_pack [648] decoded=request" in out, out
    assert "push ret_special_big_pack [656] decoded=request" in out, out
    assert "special_big_packs.601.ID == 601" in out, out
    assert "special_big_packs.601.state == 1" in out, out


def test_welfare2_scenario():
    """Welfare wire-map sweep under the ORIGINAL client: the read_map-by-ID
    object-array pushes (daily_actives/daily_rewards 649, daily_buys 646,
    invest_pack 645) and the single vip obj (678) must decode through the
    client's own sproto without desync — the same bug class that previously
    dropped the special_big_packs frame. Also pins the server-side row counts
    and that require_daily_active_reward on a score-0 char stays unclaimable."""
    from server import economy
    from server import game_data as GD
    from server import handlers_welfare
    assert len(GD.game_tables().get("DailyActiveData") or []) == 21
    assert len(GD.game_tables().get("DailyActiveRewardData") or []) == 16
    assert len(GD.game_tables().get("InvestData") or []) == 17
    assert len(GD.game_tables().get("DailyBuyData") or []) == 3
    assert handlers_welfare.INVEST_RETURN_DAYS == 7
    r = _run("tools/sim_client/scenarios/welfare2_flow.json")
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)
    assert "push ret_request_daily_active [649] decoded=request" in out, out
    assert "push ret_request_daily_buy [646] decoded=request" in out, out
    assert "push ret_request_invest_pack [645] decoded=request" in out, out
    assert "push ret_require_vip_info [678] decoded=request" in out, out
    assert "daily_actives=<dict 21" in out, out
    assert "daily_rewards=<dict 16" in out, out
    assert "invest_pack=<dict 17" in out, out
    assert "daily_buys=<dict 3" in out, out
    assert "vip=<vip> HasVip=True" in out, out
    assert "vip.state == -1" in out, out
    # A fresh level-1 char has daily-active score 0, so tier 1 (threshold 50)
    # is not claimable: the require path acks 1 and grants nothing.
    assert "pumped 1s" in out, out


def test_diamond_shop_scenario():
    """Buy Diamond tab (shop type 4) decoded by the ORIGINAL client: the
    click sends ask_shop_list{type=4} and the server replies with an EMPTY
    shop_list (HasShop_list=false). The stripped APK ships no PurchaseData
    table, so any product row would map to a null PurchaseData and crash
    BuyDiamondItem.Reset / PopDiamondBuyRootLogic.Reset. The empty shape must
    survive the client's own decode (wait box closes, panel renders empty)."""
    r = _run(os.path.join(SCENARIOS, "diamond_shop_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc ask_shop_list [143] sent (fire-and-forget)" in out, out
    assert "push ret_ask_shop_list [554] decoded=request" in out, out
    assert "expect type == 4" in out, out
    assert "expect HasShop_list == False" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_mission_flow_scenario():
    """Accept/complete a mission cycle (112/113 -> 520/521) decoded by the
    ORIGINAL client: the server's mission push after accept (ret_accept_mission
    with the accepted mission object) and the complete_mission reward ack."""
    r = _run(os.path.join(SCENARIOS, "mission_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc accept_mission [112] sent (fire-and-forget)" in out, out
    assert "push ret_accept_mission [520] decoded=request" in out, out
    assert "rpc complete_mission [113] sent (fire-and-forget)" in out, out
    assert "push ret_complete_mission [521] decoded=request" in out, out
    # dialog-driven multi-delivery mission (1001, count=2): the story dialog
    # advances one sub-step per update_misison_parm(178) and finishes with
    # update_misison_complete(182); every bump re-syncs via sync_mission(519).
    assert "rpc update_misison_parm [178] sent (fire-and-forget)" in out, out
    assert "rpc update_misison_complete [182] sent (fire-and-forget)" in out, out
    assert "push sync_mission [519] decoded=request" in out, out
    assert "push ret_chat [528] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_copy_flow_scenario():
    """enter_copy_scene (107) decoded by the ORIGINAL client: the server's
    copy-scene burst (npc_create + count_down) must decode as the client's
    request classes after the forced handoff."""
    r = _run(os.path.join(SCENARIOS, "copy_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc enter_copy_scene [107] sent (fire-and-forget)" in out, out
    assert "push npc_create [509] decoded=request" in out, out
    assert "push count_down [553] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_survive_scene_flow_scenario():
    """Survive run end-to-end through the ORIGINAL client: enter -> the
    transport tower respawn (enter_teleport_point 251 must NOT scene-switch)
    -> leave_copy_scene warps back to the city via enter_map. Pins the fixed
    handler semantics with the real Mono sproto decoder."""
    r = _run(os.path.join(SCENARIOS, "survive_scene_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc enter_survive_batttle [246] sent (fire-and-forget)" in out, out
    assert "push npc_create [509] decoded=request" in out, out
    assert "rpc enter_teleport_point [251] sent (fire-and-forget)" in out, out
    assert "rpc leave_copy_scene [108] sent (fire-and-forget)" in out, out
    assert "push enter_map [503] decoded=request" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_item_flow_scenario():
    """Item-state flows decoded by the ORIGINAL client: unequip_item (117)
    pushes update_item(525) + sync_backpack_item(592), change_item_state (240)
    persists, use_item (115) acks via ret_use_item(526)."""
    r = _run(os.path.join(SCENARIOS, "item_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc unequip_item [117] sent (fire-and-forget)" in out, out
    assert "push update_item [525] decoded=request" in out, out
    assert "push sync_backpack_item [592] decoded=request" in out, out
    assert "rpc change_item_state [240] sent (fire-and-forget)" in out, out
    assert "rpc use_item [115] sent (fire-and-forget)" in out, out
    assert "push ret_use_item [526] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_equip_flow_scenario():
    """Equip/unequip state decoded by the ORIGINAL client: buy_shop_item (144)
    drops the armor into the equipment bag (update_item 525), equip_item (116)
    pops it (525 no item), returns the previously worn piece to the bag
    (525 item) and adds the piece to the worn container (525 container=1
    indexId=10002 — the bought Chest Lv.1 is EquipData slot 2), then
    refreshes the attribute blob (aoi_update_attribute 510). Uses
    {"drain":true} so the world-entry burst's 525/510 pushes can't satisfy
    these per-push assertions."""
    r = _run(os.path.join(SCENARIOS, "equip_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "drained" in out, out
    assert "rpc buy_shop_item [144] sent (fire-and-forget)" in out, out
    assert "push update_item [525] decoded=request" in out, out
    assert "rpc equip_item [116] sent (fire-and-forget)" in out, out
    assert "expect containertype == 1" in out, out
    assert "expect indexId == 10002" in out, out
    assert "push aoi_update_attribute [510] decoded=request" in out, out
    assert "expect HasCharacter == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_appraise_flow_scenario():
    """equip_appraise (303) through the ORIGINAL client: a freshly bought body
    armor rolls its random stats, is flagged appraised (appraise=1) and is
    pushed back as update_item(525) whose gameitem.random_attri map must
    decode through the client's own read_map path (the same wire class that
    crashed the client pre-M8)."""
    r = _run(os.path.join(SCENARIOS, "appraise_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc equip_appraise [303] sent (fire-and-forget)" in out, out
    assert "push update_item [525] decoded=request" in out, out
    assert "expect gameitem.HasAppraise == True" in out, out
    assert "expect gameitem.appraise == 1" in out, out
    assert "expect gameitem.HasRandom_attri == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_skill_up_flow_scenario():
    """Skill progression through the ORIGINAL client: skill_level_up (130)
    spends gold and the server re-pushes sync_skill_info (540) whose
    skill_dict map<string, skill_info> must decode through the client's own
    read_map path; change_skill_position (192) persists the bar slot."""
    r = _run(os.path.join(SCENARIOS, "skill_up_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc skill_level_up [130] sent (fire-and-forget)" in out, out
    assert "push sync_skill_info [540] decoded=request" in out, out
    assert "expect HasSkill_dict == True" in out, out
    assert "rpc change_skill_position [192] sent (fire-and-forget)" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_refine_flow_scenario():
    """equip_refine (183) response decoded by the ORIGINAL client: a fresh
    character lacks the 100k gold fee, so the server replies state=2 with the
    current part/level and the client's refiner keeps the level."""
    r = _run(os.path.join(SCENARIOS, "refine_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc equip_refine [183] decoded=response" in out, out
    assert "expect state == 2" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_pack_open_flow_scenario():
    """open_item_package (224) through the ORIGINAL client: buy the Starter
    Crate (good 106), then OPEN it by its backpack index — the ret_
    open_item_package (617) items List<item> decodes through the client's own
    read_list path. Guards the indexId (not itemId) request semantics."""
    r = _run(os.path.join(SCENARIOS, "pack_open_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc buy_shop_item [144] sent (fire-and-forget)" in out, out
    assert "rpc open_item_package [224] sent (fire-and-forget)" in out, out
    assert "push ret_open_item_package [617] decoded=request" in out, out
    assert "expect items.Count == 1" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_lock_box_flow_scenario():
    """LOCK1 box open (open_item_package 224 with indexId + indexId2 the KEY's
    index) through the ORIGINAL client: the badge case 9403 + its key 9404 are
    bought from the Big Sale shop and opened together; the ret_ open_item_
    package items List decodes on the client and the bag refresh carries both
    the consumed box and key."""
    r = _run(os.path.join(SCENARIOS, "lock_box_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "saved boxIdx = " in out, out
    assert "saved keyIdx = " in out, out
    assert "rpc open_item_package [224] sent (fire-and-forget)" in out, out
    assert "push ret_open_item_package [617] decoded=request" in out, out
    assert "expect items.Count == 1" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_storage_flow_scenario():
    """Storage open (139 -> 550 push), put (140) and take (141) must
    round-trip through the ORIGINAL client: the request classes carry a single
    indexId field (put = backpack row, take = storage row keyed by item id),
    and every mutation refreshes the storage container via the 550 push."""
    r = _run(os.path.join(SCENARIOS, "storage_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "saved itemIdx = " in out, out
    assert "rpc put_item_storagepack [140] sent (fire-and-forget)" in out, out
    assert "rpc take_item_storagepack [141] sent (fire-and-forget)" in out, out
    assert "gameitems=<dict 1>" in out, out  # storage held the item after put


def test_rank_list_scenario():
    """Leaderboard round-trip through the ORIGINAL client.

    PlayerRankInfoRootLogic.OnClickRankType fire-and-forgets
    request_top_rank_list (191, no response registered in the Protocol) and
    the server answers with a type-only ret_top_rank_list (598) push whose
    sort_items/list + sortType/0/1 layout the client's own request class
    decodes (FIELD FIGHT level boards carry the fresh character; LADDER is a
    well-formed empty list).
    """
    r = _run(os.path.join(SCENARIOS, "rank_list.json"))
    out = r.stdout
    assert "ret_top_rank_list [598] decoded=request" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_first_buy_scenario():
    """Welfare first-buy panel through the ORIGINAL client: the opened panel
    (request_first_buy 259, session-less) is answered with ret_request_first_buy
    647 {ID, state}; an IAP purchase (check_purchase 266) flips state to 1
    (claimable, ret_commercail_reward 650 type=3 BIGSALE); require_first_buy_reward
    264 {ID} pays out and pushes 650 type=2 FIRSTBUY, parm2=id (the client's
    ret_commercail_reward_handler closes the wait box and FirstBuyRootLogic.
    UpdateInfo), and re-opening now reports state 2 (claimed)."""
    r = _run(os.path.join(SCENARIOS, "first_buy.json"))
    out = r.stdout
    assert "rpc request_first_buy [259] sent (fire-and-forget)" in out, out
    assert "rpc check_purchase [266] sent (fire-and-forget)" in out, out
    # state: fresh 0 -> after IAP 1 (claimable) -> after claim 2 (claimed)
    positions = [out.index("expect state == 0", out.index("ID == 1")),
                 out.index("expect state == 1"),
                 out.index("expect state == 2")]
    assert positions[0] < positions[1] < positions[2], out
    assert "expect parm2 == 1" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_enemy_revenge_scenario():
    """Enemy-revenge via the ORIGINAL client: update_player_map_info (324)
    is sent WITH a callback (EnemyItemLogic.OnClickRevengeBtn -> Ret_Ask_
    Character_info) and decodes {state, mapid, pos} through the client's
    response class; gather_other_player (321) fires session-less (Enemy
    RevengeRootLogic.OnClickWarpBtn). A self-query on the main city (type 10,
    not MAPTYPE.BIG_WORLD) must report state 0 so the Trace/Warp buttons stay
    locked — no decode exception, connection healthy afterwards."""
    r = _run(os.path.join(SCENARIOS, "enemy_revenge.json"))
    out = r.stdout
    assert "expect state == 0" in out and "expect mapid == 11" in out, out
    assert "rpc gather_other_player [321] sent (fire-and-forget)" in out, out
    assert "decode exception" not in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_line_state_scenario():
    """Map-line counts + line switch through the ORIGINAL client.

    The map UI opens with a session-less `request_line_state` (219, EMPTY
    body) and the server's `update_line_state` (568) push decodes through
    update_line_state.request {mapInfoId(s,0), line_count(i,1),
    line_states(il,2)}. Regression: the old handler answered with the counts
    blob at tag 0, which the client read as the mapInfoId STRING (garbage) and
    update_line_state_handler gated on RunningMapIdStr == mapInfoId -> the
    line switcher never updated. change_scene_line (155) fires session-less
    and leaves the connection healthy."""
    r = _run(os.path.join(SCENARIOS, "line_state.json"))
    out = r.stdout
    assert "rpc request_line_state [219] sent (fire-and-forget)" in out, out
    assert "expect mapInfoId == 11" in out, out
    assert "expect line_count == 3" in out, out
    assert "rpc change_scene_line [155] sent (fire-and-forget)" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_pk_flow_scenario():
    """PK-mode toggle (request_change_pk_mode 226) through the ORIGINAL
    client. The request (Sent via OuXiangKuangLogic/DialogUI-taking the PK btn)
    carries `pk` and the server repaints every nearby + the requesting session
    with an aoi_update_attribute(510) push whose attribute_other.pkMode (tag
    16) the client's own class decodes."""
    r = _run(os.path.join(SCENARIOS, "pk_flow.json"))
    out = r.stdout
    assert "rpc request_change_pk_mode [226] sent (fire-and-forget)" in out, out
    assert "expect character.attribute_other.pkMode == 1" in out, out
    assert "expect character.attribute_other.pkMode == 3" in out, out
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_mount_flow_scenario():
    """Car buy/list/color/ride round-trip through the ORIGINAL client.

    buy_car_shop (323) carries the REAL mount id (PlayerCarRootLogic sets
    request.mountId = MountData.ID, e.g. "1001"); the server must resolve it
    against the car shop's car_id and answer with the ret_buy_car_shop (691)
    push. request_mount_info (235) -> ret_mount_info (630), mount_use_color
    (241) -> ret_mount_use_color (632, default color selected free), and
    change_mount_state (267) all decode with the client's own classes.
    """
    r = _run(os.path.join(SCENARIOS, "mount_flow.json"))
    out = r.stdout
    assert "rpc buy_car_shop [323] sent (fire-and-forget)" in out, out
    assert "ret_buy_car_shop [691] decoded=request" in out, out
    assert "expect mountId == 1001" in out, out
    assert "expect state == 1" in out, out
    assert "ret_mount_info [630] decoded=request" in out, out
    assert "expect mount_info.1001.state == 2" in out, out  # riding after equip
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)


def test_badge_flow_scenario():
    """Badge buy -> equip_badge -> sync_badgepack_item -> unequip, all
    decoded by the ORIGINAL client. The badge buy rides the legacy goods
    (BIGSALE tab) and equip_badge (197) is a session echo."""
    r = _run(os.path.join(SCENARIOS, "badge_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc buy_shop_item [144] sent (fire-and-forget)" in out, out
    assert "rpc equip_badge [197] sent (fire-and-forget)" in out, out
    assert "push sync_badgepack_item [604] decoded=request" in out, out
    assert "rpc unequip_badge [198] sent (fire-and-forget)" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_shop_real_flow_scenario():
    """The real APK Tool/Equip shops (SHOP_TYPE 0/1, ShopData rows) listed
    through the ORIGINAL client: both ret_ask_shop_list (554) pushes decode
    their shop_list of real items."""
    r = _run(os.path.join(SCENARIOS, "shop_real_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc ask_shop_list [143] sent (fire-and-forget)" in out, out
    assert "expect type == 0" in out, out
    assert "expect type == 1" in out, out
    assert "expect HasShop_list == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_tower_flow_scenario():
    """Tower climb through the ORIGINAL client: request_tower_copy_info
    (202) -> the ret_request_tower_copy_info (606) tower_info object push,
    continue_tower_copy (205) -> the npc_create spawn, enter_tower_copy_info
    (204) re-fetch, the free tower_wipe_out (208 -> 607 tower_info push),
    grant_tower_reward (203 -> 625 type/items/tower_info), and tower_reset
    (230 -> 626 state bool), all decoded by the client's own classes."""
    r = _run(os.path.join(SCENARIOS, "tower_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_request_tower_copy_info [606] decoded=request" in out, out
    assert "expect HasTower_info == True" in out, out
    assert "rpc continue_tower_copy [205] sent (fire-and-forget)" in out, out
    assert "expect HasNpc_attribute == True" in out, out
    assert "rpc enter_tower_copy_info [204] sent (fire-and-forget)" in out, out
    assert "rpc tower_wipe_out [208] sent (fire-and-forget)" in out, out
    assert "push ret_tower_wipe_out [607] decoded=request" in out, out
    assert "rpc grant_tower_reward [203] sent (fire-and-forget)" in out, out
    assert "push ret_grant_tower_reward [625] decoded=request" in out, out
    assert "expect type == 0" in out, out
    assert "rpc tower_reset [230] sent (fire-and-forget)" in out, out
    assert "push ret_tower_reset [626] decoded=request" in out, out
    assert "expect HasState == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_welfare_flow_scenario():
    """Level rewards + sign-in (296/253/255/254 -> 674/641/643/642) decoded
    by the ORIGINAL client: the welfare pushes' map/object payloads must parse
    through the client's read_map/read_obj paths."""
    r = _run(os.path.join(SCENARIOS, "welfare_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc req_level_reward [296] sent (fire-and-forget)" in out, out
    assert "push ret_level_reward [674] decoded=request" in out, out
    assert "rpc sign_week [255] sent (fire-and-forget)" in out, out
    assert "push ret_sign_week [643] decoded=request" in out, out
    assert "rpc sign_30_day [254] sent (fire-and-forget)" in out, out
    assert "push ret_sign_30_day [642] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_escort_accept_scenario():
    """Class-4 escort accept through the ORIGINAL client: accept_mission
    (missionId 30001) hits the EscortData-fed pool and the server's
    ret_accept_mission(520) push (missionquality 0/ret 0 + ownmission field
    3) decodes, while request_activity_info(619) shows the daily token
    consumed (30001 CurNum 2 -> 1)."""
    r = _run(os.path.join(SCENARIOS, "escort_accept_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert r.returncode == 0, (out + r.stderr)
    assert "rpc accept_mission [112] sent (fire-and-forget)" in out, out
    assert "ret_accept_mission [520] decoded=request" in out, \
        "accept must round-trip through the client decode\n" + out
    assert "expect activity_info.30001.CurNum == 1" in out, out


def test_welfare_scenario():
    """Welfare panels (261/258/257/225/299/300 -> 649/646/645/619/678/679)
    driven by the ORIGINAL client: daily-active task/reward maps, daily-buy,
    invest-pack, activity rows (Type/State) and the nested vip card all
    decode through the client's read_map paths."""
    r = _run(os.path.join(SCENARIOS, "welfare.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc request_daily_active [261] sent (fire-and-forget)" in out, out
    assert "push ret_request_daily_active [649] decoded=request" in out, out
    assert "expect score == 0" in out, out
    assert "expect daily_actives.6.Type == 5" in out, out
    assert "rpc request_daily_buy [258] sent (fire-and-forget)" in out, out
    assert "push ret_request_daily_buy [646] decoded=request" in out, out
    assert "rpc request_invest_pack [257] sent (fire-and-forget)" in out, out
    assert "push ret_request_invest_pack [645] decoded=request" in out, out
    assert "expect invest_pack.0.state == -1" in out, out
    assert "rpc request_activity_info [225] sent (fire-and-forget)" in out, out
    assert "push ret_request_activity_info [619] decoded=request" in out, out
    assert "expect activity_info.101.State == 1" in out, out
    assert "rpc require_vip_info [299] sent (fire-and-forget)" in out, out
    assert "push ret_require_vip_info [678] decoded=request" in out, out
    assert "expect vip.state == -1" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_guild_scenario():
    """Guild city/domination/boss panels (319/310/195/318/233/194/311/312 ->
    689/684/599/688/628 + npc_create/count_down) driven by the ORIGINAL
    client: guild_map_info / domin_info / guild_boss read_map decodes, and
    entering the boss/domin copy scenes spawns NPCs the client's npc_create
    request class accepts."""
    r = _run(os.path.join(SCENARIOS, "guild.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc request_guild_map_info [319] sent (fire-and-forget)" in out, out
    assert "push ret_request_guild_map_info [689] decoded=request" in out, out
    # unowned city node reads state 1 (capturable) for a fresh character
    assert "expect guild_map_info.101.state == 1" in out, out
    assert "rpc request_domin_info [310] sent (fire-and-forget)" in out, out
    assert "push ret_domin_info [684] decoded=request" in out, out
    assert "expect domin_infos.1.state == 0" in out, out
    assert "rpc request_guild_map_domine_top [318] sent (fire-and-forget)" in out, out
    assert "expect my_rank == -1" in out, out
    assert "rpc open_guild_boss [233] sent (fire-and-forget)" in out, out
    assert "push ret_open_guild_boss [628] decoded=request" in out, out
    assert "expect ok == True" in out, out
    assert "push npc_create [509] decoded=request" in out, out
    assert "push count_down [553] decoded=request" in out, out
    # the damage-board poll the guild-boss scene drives while in the fight
    assert "rpc request_battle_info [231] sent (fire-and-forget)" in out, out
    assert "push ret_battle_info [627] decoded=request" in out, out
    assert "expect battle_info.my_rank == 1" in out, out
    assert "expect battle_info.all_damage == 0" in out, out
    assert "expect battle_info.HasEnd_time == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_guild_battle_scenario():
    """Weekly guild-vs-guild war (285/289/288/290/287/291/295/286 ->
    662/666/665/669/663/667/673/677), driven by the ORIGINAL client after a
    real guild_create: signup, member lookup, betting, ranks, score info,
    state and (outside the window) a state=2 enter reply all decode through
    the ret_* request classes. Covers the error-wire fix: ret_guild_battle_info
    / _state / _score_info carry OBJECTS and _member/_rank carry obj-lists —
    never the bare ints that desynced the client reader."""
    r = _run(os.path.join(SCENARIOS, "guild_battle.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc guild_create [146] sent (fire-and-forget)" in out, out
    assert "push ret_guild_create [567] decoded=request" in out, out
    assert "expect state == 0" in out, out
    assert "rpc req_guild_battle_info [285] sent (fire-and-forget)" in out, out
    assert "push ret_guild_battle_info [662] decoded=request" in out, out
    # battle_info.state is schedule-derived (0 outside the window, 3/5 in a
    # live round), so the scenario saves it from the FIRST query and expects
    # the SAME value on the state re-query — consistency, no wall-clock coupling.
    assert "saved gmbState" in out, out
    assert "expect battle_info.state ==" in out, out
    assert "rpc set_guild_battle_member [289] sent (fire-and-forget)" in out, out
    assert "push ret_set_guild_battle_member [666] decoded=request" in out, out
    assert "rpc req_guild_battle_member [288] sent (fire-and-forget)" in out, out
    assert "push ret_guild_battle_member [665] decoded=request" in out, out
    assert "rpc guild_battle_guess [290] sent (fire-and-forget)" in out, out
    assert "push ret_guild_battle_guess [669] decoded=request" in out, out
    assert "rpc req_guild_battle_rank [287] sent (fire-and-forget)" in out, out
    assert "push ret_guild_battle_rank [663] decoded=request" in out, out
    assert "rpc req_guild_score_info [291] sent (fire-and-forget)" in out, out
    assert "push ret_guild_score_info [667] decoded=request" in out, out
    assert "rpc req_guild_battle_state [295] sent (fire-and-forget)" in out, out
    assert "push ret_guild_battle_state [673] decoded=request" in out, out
    assert "rpc enter_guild_battle [286] sent (fire-and-forget)" in out, out
    assert "push ret_enter_guild_battle [677] decoded=request" in out, out
    # outside the weekly window the enter reply carries state=2 (an int,
    # decodable either way); inside a live round it is 0 — both decode.
    assert r.returncode == 0, (out + r.stderr)


def test_guild_inner_scenario():
    """Inner guild panels (notice 169, member info 170, log 174, donate 175,
    skill 212/151, star 293/294, shop 171/172 -> 581/584/585/609/564/671/
    672/582/583) driven by the ORIGINAL client after a real guild_create:
    every ret_* map/obj/list push decodes through the client's request
    classes, including the empty-ret forms (update star / buy / donate when
    the fresh character lacks funds)."""
    r = _run(os.path.join(SCENARIOS, "guild_inner.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc guild_create [146] sent (fire-and-forget)" in out, out
    assert "push ret_guild_create [567] decoded=request" in out, out
    assert "tag=563 decoded=request" in out, out   # ret_guild_req_info (not in a see-window)
    assert "rpc req_guild_notice [169] sent (fire-and-forget)" in out, out
    assert "push ret_guild_member_info [581] decoded=request" in out, out
    assert "rpc guild_log [174] sent (fire-and-forget)" in out, out
    assert "push ret_guild_log [584] decoded=request" in out, out
    assert "rpc req_guild_skill [212] sent (fire-and-forget)" in out, out
    assert "push ret_req_guild_skill [609] decoded=request" in out, out
    assert "rpc guild_skill_level [151] sent (fire-and-forget)" in out, out
    assert "push ret_guild_skill_level [564] decoded=request" in out, out
    assert "rpc req_guild_star [293] sent (fire-and-forget)" in out, out
    assert "push ret_guild_star [671] decoded=request" in out, out
    assert "rpc update_guild_star [294] sent (fire-and-forget)" in out, out
    assert "push ret_update_guild_star [672] decoded=request" in out, out
    assert "rpc req_open_guild_shop [171] sent (fire-and-forget)" in out, out
    assert "push ret_open_guild_shop [582] decoded=request" in out, out
    assert "expect type == 3" in out, out
    assert "rpc req_buy_guild_goods [172] sent (fire-and-forget)" in out, out
    assert "push ret_buy_guild_goods [583] decoded=request" in out, out
    assert "rpc guild_donate [175] sent (fire-and-forget)" in out, out
    assert "push ret_guild_donate [585] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_mail_flow_scenario():
    """Mailbox flow (send_mail 122 -> mail_update 531 push, mail_operation
    123 read, offline re-delivery via req_offline_chat 168, and the GM
    report form send_mail_box 284) driven by the ORIGINAL client. There is
    NO mailbox fetch RPC — FriendInfo.UserMailList is populated only by
    mail_update pushes, so self-mail + the req_offline_chat re-delivery are
    the two push paths the inbox UI actually consumes."""
    r = _run(os.path.join(SCENARIOS, "mail_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc send_mail [122] sent (fire-and-forget)" in out, out
    assert "push mail_update [531] decoded=request" in out, out
    assert "expect context == hello sim mail" in out, out
    assert "expect receiveId == 1" in out, out
    assert "rpc mail_operation [123] sent (fire-and-forget)" in out, out
    assert "expect context == second mail" in out, out
    assert "rpc req_offline_chat [168] sent (fire-and-forget)" in out, out
    assert "[PASS] push mail_update [531] decoded=request" in out, out
    assert "rpc send_mail_box [284] sent (fire-and-forget)" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_copy_complete_flow_scenario():
    """Full copy run through the ORIGINAL client: enter_copy_scene (107) ->
    single_copy_scene_npc_die (127) for every wave NPC (characterId(0) = the
    pushed npc_attribute.id, npcdataid(1) = NpcData row string) ->
    next_wave (515) -> victory (update_copyscene_info 561, copy_scene_result
    552, show_reward_items_tips 638). Dies are fire-and-forget request-only
    tags; the server ack rides the same request class."""
    r = _run(os.path.join(SCENARIOS, "copy_complete_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc enter_copy_scene [107] sent (fire-and-forget)" in out, out
    assert "push count_down [553] decoded=request" in out, out
    assert "push next_wave [515] decoded=request" in out, out
    assert "rpc single_copy_scene_npc_die [127] sent (fire-and-forget)" in out, out
    assert "push copy_scene_result [552] decoded=request" in out, out
    assert "push update_copyscene_info [561] decoded=request" in out, out
    assert "push show_reward_items_tips [638] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_enhance_flow_scenario():
    """Equip-enhance end-to-end through the ORIGINAL client: story dialog
    missions 1001->1002 pay a free Body Armor (bag id 2), copy 906 clear
    drops the 3001 enhance material, equip_enhance (167) spends gold +
    material and the updated item rides update_item (525). All pushes are
    decoded by the client's own sproto classes."""
    r = _run(os.path.join(SCENARIOS, "enhance_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_accept_mission [520] decoded=request" in out, out
    assert "push sync_mission [519] decoded=request" in out, out
    assert "rpc enter_copy_scene [107] sent (fire-and-forget)" in out, out
    assert "push copy_scene_result [552] decoded=request" in out, out
    assert "rpc equip_enhance [167] sent (fire-and-forget)" in out, out
    assert "push update_item [525] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_download_reward_flow_scenario():
    """Download reward through the ORIGINAL client: download_finish (270) is
    fire-and-forget (DownLoadResRootLogic.OnClickDownloadFinishBtn uses
    Send<download_finish>() with NO rsp handler) so the server ack (270) and
    the whole claim ride pushes: show_reward_items_tips (638), the backpack
    refresh (592/604/616/611), and start_enter_game (654, IsFinishDownload)."""
    r = _run(os.path.join(SCENARIOS, "download_reward_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc download_finish [270] sent (fire-and-forget)" in out, out
    assert "tag=638 decoded=request {items=" in out, out
    assert "tag=654 decoded=request {state=1" in out, out
    assert "tag=611 decoded=request {gameitems=<dict 4>" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_kill_npc_flow_scenario():
    """Open-world kill through the ORIGINAL client: attack_local_npc (317,
    request.damge = the pushed npc_attribute.id, effinfoId STRING = skillId)
    ticks show_damage_board (511); a lethal hit broadcasts local_npc_die (307,
    npcid(0)=NpcData row string, type(3)) + drop_item_info (527, flat
    serverId/pos_x/pos_z/type/item/ownServerId), and settles exp/gold/level
    via aoi_update_attribute (510)."""
    r = _run(os.path.join(SCENARIOS, "kill_npc_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc attack_local_npc [317] sent (fire-and-forget)" in out, out
    assert "push show_damage_board [511] decoded=request" in out, out
    assert "push local_npc_die [307] decoded=request" in out, out
    assert "expect npcid == 21131" in out, out
    assert "push aoi_update_attribute [510] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_inherit_flow_scenario():
    """Attribute-inhert (302) through the ORIGINAL client. The real client is
    FIRE-AND-FORGET here: EquipInhertRootLogic.OnClickInhertBtn calls
    Send<Protocol.attribute_inhert> with NO RpcRspHandler, and Protocol.cs
    registers 302 with SetRequest but NO SetResponse — so the frame is a
    session-less TYPE push and the result rides the update_item (525)
    pushes for the worn source + bag target. index1=leftitem.IndexId (worn
    10000+slot), index2=rightitem.IndexId, attribute_index1/2 are the
    client's CurSelectIndex+1 (the server rolls attrs at 0-based index 0)."""
    r = _run(os.path.join(SCENARIOS, "inherit_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc attribute_inhert [302] sent (fire-and-forget)" in out, out
    assert "saved armorIdx = 1" in out, out
    assert "expect containertype == 1" in out, out
    assert "expect indexId == 10001" in out, out
    assert "expect gameitem.HasRandom_attri == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_consign_sale_flow_scenario():
    """consign_sale_item (186) FIRE-AND-FORGET happy path through the ORIGINAL
    client (ConsignSellLogic.ClickSell: Send<Protocol.consign_sale_item> with
    no RpcRspHandler, itemType = ItemData.ItemType). The listing commits,
    ret_consign_sale_item (593) rides back with success 0 (no gameitem when
    the stack fully leaves), shows up in ret_consign_ask_my_items (595) and
    the market browse ret_consign_ask_items_info (596), then
    consign_cancel_sale (187) returns it (594)."""
    r = _run(os.path.join(SCENARIOS, "consign_sale_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc consign_sale_item [186] sent (fire-and-forget)" in out, out
    assert "push ret_consign_sale_item [593] decoded=request" in out, out
    assert "expect success == 0" in out, out
    assert "expect HasGameitem == False" in out, out
    assert "saved listingId = 1" in out, out
    assert "expect consign_items.1.itemId == 20003" in out, out
    assert "expect id == 1" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_potion_flow_scenario():
    """change_potion (185) through the ORIGINAL client
    (PotionLogic.ClickSelectItem: fire-and-forget, indexId of the chosen
    potion). Consumables land in ITEM_BACKPACK (containertype 2), which the
    quick-use list is drawn from."""
    r = _run(os.path.join(SCENARIOS, "potion_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc change_potion [185] sent (fire-and-forget)" in out, out
    assert "saved potionIdx = 1" in out, out
    assert "expect containertype == 2" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_rename_flow_scenario():
    """re_name (301) through the ORIGINAL client
    (ReNameRootLogic.ClickRenameBtn: fire-and-forget, name string); the
    confirm rides ret_re_name (680) {name, state=1}."""
    r = _run(os.path.join(SCENARIOS, "rename_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc re_name [301] sent (fire-and-forget)" in out, out
    assert "push ret_re_name [680] decoded=request" in out, out
    assert "expect name == MonoFired" in out, out
    assert "expect state == 1" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_badge_merge_flow_scenario():
    """badge_merge (199) through the ORIGINAL client: the only session-based
    flow worn this pass (BadgeMergeRootLogic sends with a response callback).
    A fresh char can't afford 4x + 100000 cash, so the request+response wire
    is validated via the state=2 (unmergeable) branch. Also pins the
    container fix: badge buys now push update_item to BADGE_BACKPACK (3),
    not ITEM_BACKPACK (2) — update_item looks the index up in exactly the
    named container."""
    r = _run(os.path.join(SCENARIOS, "badge_merge_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc badge_merge [199] decoded=response" in out, out
    assert "expect state == 2" in out, out
    assert "expect containertype == 3" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_trip_flow_scenario():
    """enter_new_map (106) through the ORIGINAL client: TeleportPoint.cs sends
    {mapInfoId STRING} FIRE-AND-FORGET (Send<T>, no response class). A {0:0}
    ack pushed back on 106 desyncs the client (field 0 is a string; sproto
    throws "invalid pos."), so the world switch must be reply-less. Also
    sweeps change_scene_line (155) and the invalid-map refusal."""
    r = _run(os.path.join(SCENARIOS, "trip_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc enter_new_map [106] sent (fire-and-forget)" in out, out
    assert "rpc change_scene_line [155] sent (fire-and-forget)" in out, out
    assert "push npc_create [509] decoded=request" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_character_info_flow_scenario():
    """ask_character_info (142) is a two-way RPC whose response field 0 is a
    FULL SprotoType.character_look (general/attribute/attribute_other/visual/
    equip/skills) — the client's RetAskCharacterinfo dereferences
    character.general.profession and the OtherPlayerInfoUILogic reads the
    equip map. Also sweeps request_daily_mission (121, fire-and-forget, the
    client only learns dailies from send_daily_mission pushes) and
    enter_teleport_point (251, fire-and-forget {0:0} int ack decodes fine)."""
    r = _run(os.path.join(SCENARIOS, "character_info_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "[PASS]   expect character.id == 1" in out, out
    assert "saved dailyMission = " in out, out
    assert "push send_daily_mission [530] decoded=request" in out, out
    assert "rpc ask_character_info [142] decoded=response" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_skill_use_flow_scenario():
    """skill_use (102): ObjMainPlayer sends {targetId, skillId STRING, combo,
    List<attack_list>{id,value}, parm} fire-and-forget; the server broadcasts
    ret_skill_use (508) {sendderId, targetId, skillId} (decoded by the client's
    request class)."""
    r = _run(os.path.join(SCENARIOS, "skill_use_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc skill_use [102] sent (fire-and-forget)" in out, out
    assert "saved echoSkill = 301" in out, out
    assert "push ret_skill_use [508] decoded=request" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_abandon_mission_flow_scenario():
    """abandon_mission (114) {missionId STRING, parm} — MissionManager.
    AbandonMission; the server confirms with a ret_abandon_mission (522)
    push (the client registers ret_abandon_mission_handler)."""
    r = _run(os.path.join(SCENARIOS, "abandon_mission_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "[PASS]   expect missionId == 1001" in out, out
    assert "[PASS]   expect ret == 0" in out, out
    assert "[PASS]   expect ret == 2" in out, out
    assert "push ret_abandon_mission [522] decoded=request" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_combat_flow_scenario():
    """Combat-reporter sweep: accept_damge (111) sends List<acceptdamge>
    {id,damage,skillId,effinfoId,cri} fire-and-forget and the server
    rebroadcasts it as show_damage_board (511); impact_npc (298) is sent with
    an EMPTY body (rpcReq has one `type` field, never set) and acks cleanly;
    tutorial_finish (306) and change_show_type (223) sends return {0:0}
    pushes that decode from the request classes."""
    r = _run(os.path.join(SCENARIOS, "combat_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push show_damage_board [511] decoded=request" in out, out
    assert "rpc impact_npc [298] sent (fire-and-forget)" in out, out
    assert "push tutorial_finish [306] decoded=request" in out, out
    assert "push change_show_type [223] decoded=request" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_panel_flow_scenario():
    """Panels & status sweep: update_game_server (7) sync-decodes its
    game_server[] response; change_skill_index (316, request field `index`,
    no response class -> {0:0} rides back as a request push); request_level_pack
    (256) pushes ret_request_level_pack (644); level claims stay silent below
    their gates; heart_beat (218) echo decodes as its response; the {} acks of
    update_client_state/game_check/refresh_online_state/start_download decode
    as request pushes."""
    r = _run(os.path.join(SCENARIOS, "panel_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc update_game_server [7] decoded=response" in out, out
    assert "push change_skill_index [316] decoded=request" in out, out
    assert "push ret_request_level_pack [644] decoded=request" in out, out
    assert "expect time == 100" in out, out
    for tag in {"update_client_state": 280, "game_check": 308,
                "refresh_online_state": 281, "start_download": 269}.items():
        assert "push %s [%d] decoded=request" % tag in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_misc_flow_scenario():
    """Misc single-player sweep against the REAL Mono client: no-go/welfare/
    social-side RPCs that have NO response class or a string request field 0
    (refresh_online_misison 309, update_guild_dance_time 315, use_dance_sound_box
    314, ask_pickup_item 119, equip_inlay 304, mount_unequip 237 whose ID is a
    STRING, buy_invest_pack 271, buy_big_pack 272), plus the wait-boxed
    request_big_pack (260 -> ret 648 push) and request_special_big_pack
    (274 -> ret 656 push), fashion equip/unequip (221/222) and syn_friend_info
    (538). Each request must decode from the REAL request/response class —
    a wrong ack shape here desyncs sproto exactly like use_skill_buff.
    Batch 2: start_battle (220, never replied), title_req_level_up (156, gated
    no-push ack), require_daily_active_reward (265, string status ack),
    open_multi_tower_reward (283, real one-shot claim -> SHOW_REWARD_ITEMS_TIPS
    push), copy_swipe_out (232, string status ack via the response class)."""
    r = _run(os.path.join(SCENARIOS, "misc_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_request_big_pack [648] decoded=request" in out, out
    assert "push ret_special_big_pack [656] decoded=request" in out, out
    assert "rpc equip_inlay [304] sent (fire-and-forget)" in out, out
    assert "rpc mount_unequip [237] sent (fire-and-forget)" in out, out
    assert "rpc start_battle [220] sent (fire-and-forget)" in out, out
    assert "push show_reward_items_tips [638] decoded=request" in out, out
    assert "rpc copy_swipe_out [232] sent (fire-and-forget)" in out, out
    assert "push ret_get_team_list [574] decoded=request" in out, out
    assert "rpc leave_team [166] sent (fire-and-forget)" in out, out
    assert "rpc leave_game [234] sent (fire-and-forget)" in out, out
    assert "rpc sign_bar_fight [282] sent (fire-and-forget)" in out, out
    assert "rpc request_bar_fight [206] sent (fire-and-forget)" in out, out
    assert "rpc equip_inhert [184] sent (fire-and-forget)" in out, out
    assert "rpc weapon_inhert [305] sent (fire-and-forget)" in out, out
    assert "rpc tianti_req_win_count_rewards [157] sent (fire-and-forget)" in out, out
    assert "rpc attribute_inhert [302] sent (fire-and-forget)" in out, out
    assert "rpc gather_team [177] sent (fire-and-forget)" in out, out
    assert "rpc mount_equip [236] sent (fire-and-forget)" in out, out
    assert "rpc random_select_team [214] sent (fire-and-forget)" in out, out
    assert "tag=577 decoded=request {rank=1 HasRank=True" in out, out
    assert "rpc stop_random_select_team [216] sent (fire-and-forget)" in out, out
    assert "rpc enter_survive_batttle [246] sent (fire-and-forget)" in out, out
    assert "rpc enter_scuffle_batttle [273] sent (fire-and-forget)" in out, out
    assert "rpc facebook_link [5] decoded=response" in out, out
    assert "rpc facebook_unlink [6] decoded=response" in out, out
    assert "rpc guild_req_list [152] sent (fire-and-forget)" in out, out
    assert "rpc guild_req_info [153] sent (fire-and-forget)" in out, out
    assert "rpc search_guild [176] sent (fire-and-forget)" in out, out
    assert "rpc request_guild_reward [196] sent (fire-and-forget)" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_social_flow_scenario():
    """Side-channel sweep against the REAL Mono client: use_skill_buff (209,
    List<buff> request, NO response class) must be acked with an EMPTY body —
    an int ack decoded on the array slot throws 'invalid array value' and
    desyncs sproto; car_chase_result (193) replies state=false; ask_copyscenes
    (145) is answered through the sync_copyscenes_info (555) push alias;
    del_friend is confirmed with ret_del_friend (535); the {0:N} acks of
    update_sex_mini_score (277), enter_empty_scene (451) and the retrieve_account
    (660) refusal decode as request pushes. No pump decode exceptions."""
    r = _run(os.path.join(SCENARIOS, "social_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "tag=209 decoded=request {HasBuffs=False}" in out, out
    assert "tag=555 decoded=request" in out, out        # sync_copyscenes_info
    assert "tag=193 decoded=request" in out, out        # car_chase_result
    assert "tag=535 decoded=request" in out, out        # ret_del_friend
    assert "tag=660 decoded=request {id=1 HasId=True}" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_skill_flow_scenario():
    """Skill bar through the ORIGINAL client: skill_level_up (130, skillId as
    a STRING) spends gold and re-syncs via sync_skill_info (540 push, decoded
    as the client's map<string,skill_info>), and change_skill_position (192)
    persists a drag onto a bar slot with another 540 push."""
    r = _run(os.path.join(SCENARIOS, "skill_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc skill_level_up [130] sent (fire-and-forget)" in out, out
    assert "push sync_skill_info [540] decoded=request" in out, out
    assert "rpc change_skill_position [192] sent (fire-and-forget)" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_relife_flow_scenario():
    """In-place revival driven by the ORIGINAL client. relife_player(132)
    sends {isInplace} fire-and-forget; the server broadcasts
    aoi_relife_player(512) whose nested character_relife object is DECODED
    by the client (not the `character` sproto — movement rides tag 2, not
    7). Handlers read character.movement.pos to place the revived body, so
    the push must carry movement at 2 or the client sees a null movement."""
    r = _run(os.path.join(SCENARIOS, "relife_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc relife_player [132] sent (fire-and-forget)" in out, out
    assert "push aoi_relife_player [512] decoded=request" in out, out
    assert "expect character.id == 1" in out, out
    assert "expect character.movement.HasPos == True" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_rank_pvp_scenario():
    """Rank-PvP ladder (133/210/134/135/136 -> 542/541/543/547/545/551)
    driven by the ORIGINAL client: the opponent picker cards and rankPos
    list decode, select starts the fight on rank_pvp_start, one lethal
    attack resolves to the rank_pvp_reward + tiantti_result (win bool,
    items list) pushes the ladder UI reads."""
    r = _run(os.path.join(SCENARIOS, "rank_pvp.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc request_random_rank_pvp_opponent [133] sent (fire-and-forget)" in out, out
    assert "push ret_request_random_rank_pvp_opponent [542] decoded=request" in out, out
    assert "expect characters.Count == 3" in out, out
    assert "rpc request_rank_pvp_data [210] sent (fire-and-forget)" in out, out
    assert "push syn_rank_pvp_data [541] decoded=request" in out, out
    assert "push ret_request_top_rank_pvp_list [543] decoded=request" in out, out
    assert "rpc select_pk_character [135] sent (fire-and-forget)" in out, out
    assert "push rank_pvp_start [547] decoded=request" in out, out
    assert "rpc rank_pvp_player_attack [136] sent (fire-and-forget)" in out, out
    assert "push rank_pvp_reward [545] decoded=request" in out, out
    assert "push tiantti_result [551] decoded=request" in out, out
    assert "expect win == True" in out, out
    assert "expect items.Count == 2" in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_slot_scenario():
    """City slot machine (242/243/244 -> 633/634/635) decoded by the ORIGINAL
    client: the machine state object, the SlotData map (keyed by row ID) and
    the sum-reward items list all parse."""
    r = _run(os.path.join(SCENARIOS, "slot.json"))
    out = r.stdout
    if "FAILURES=0" not in re_summary(out):
        with open("/tmp/slot_last_out.log", "w") as f:
            f.write(out + "\n--- STDERR ---\n" + r.stderr)
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc request_slot_info [242] sent (fire-and-forget)" in out, out
    assert "push ret_slot_info [633] decoded=request" in out, out
    assert "expect slot_datas.1.ID == 1" in out, out
    assert "expect slot_datas.9999.ID == 9999" in out, out
    assert "rpc spin_slot [243] sent (fire-and-forget)" in out, out
    assert "push ret_spin_slot [634] decoded=request" in out, out
    assert "rpc request_slot_sum_reward [244] sent (fire-and-forget)" in out, out
    assert "push ret_slot_sum_reward [635] decoded=request" in out, out
    assert "expect HasItems == True" in out, out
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
            # 50001 = real ItemData badge row; h_consign_sale_item refuses
            # non-ItemData ids because the auction rides the id into every
            # buyer's bag (Bag tabs NullReference on unknown ids).
            srv.db.add_item(seller_id, 50001, 20)
            srv.db.add_currency(seller_id, 1, 5000)    # cash for commission
            idx = None
            rows = srv.db.list_items(seller_id)
            for r in rows:
                if r["item_id"] == 50001:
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
                                     "consign_items.%d.itemId" % lid: "50001",
                                     "consign_items.%d.stack" % lid: 4,
                                     "consign_items.%d.price" % lid: 3,
                                     "consign_items.%d.time" % lid: 1,
                                     "consign_items.%d.quality" % lid: q}}]},
                {"rpc": "consign_buy_item", "mode": "fb",
                 "request": {"id": lid, "itemId": "50001"}},
                {"wait_pushes": 2.0,
                 "see": [{"tag": "ret_consign_buy_item",
                          "expect": {"id": lid, "success": 0,
                                     "itemId": "50001"}}]},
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
        assert f"expect consign_items.{lid}.itemId == 50001" in out, out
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


def test_guild_city_capture_scenario():
    """Guild city capture against the REAL Mono client: request_guild_map_info
    (319) -> ret_request_guild_map_info (689) lists the city nodes (each
    guild_map_info blob must decode), and enter_guild_city_scene (322) starts
    the capture fight whose NPC_CREATE + COUNT_DOWN pushes decode through the
    client's request classes."""
    r = _run(os.path.join(SCENARIOS, "guild_city_capture.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "push ret_request_guild_map_info [689] decoded=" in out, out
    assert "push npc_create [509] decoded=" in out, out
    assert "push count_down [553] decoded=" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_rob_car_event_scenario():
    """local_npc_die (307) rob-car mission event through the REAL Mono
    client: CitySimController sends {type=2/6} with no npcid after a car
    theft. The server must ack EMPTY (field 0 is the STRING npcid in the
    request class, so an int reply would desync); the transport must keep
    decoding the final character_list probe cleanly."""
    r = _run(os.path.join(SCENARIOS, "rob_car_event.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc local_npc_die [307] sent (fire-and-forget)" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_guild_social_flow_scenario():
    """Single-player guild admin: create -> req_seting_guild_appro {guildId,
    isNeedAppro} through the REAL Mono client (SetGuildNeedAppro is leader-only
    and reachable in solo). As in the v235 client, GUILD_LEAVE is NOT sent by
    the chief (CanLeaveGuild is false for JOB_Chief), so it is exercised only
    by the multi-player python test."""
    r = _run(os.path.join(SCENARIOS, "guild_social_flow.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc guild_create [146] sent (fire-and-forget)" in out, out
    assert "rpc req_seting_guild_appro [173] sent (fire-and-forget)" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)


def test_rank_pvp_zombie_die_scenario():
    """Ladder win via rank_pvp_other_player_die (137): RankPVPLocalSceneManager
    .SuccessMission() sends it with an EMPTY request class (no fields) when
    the zombie opponent dies — NOT the {characterId, damage} attack shape.
    The server must force the win and push tiantti_result + rank_pvp_reward."""
    r = _run(os.path.join(SCENARIOS, "rank_pvp_zombie_die.json"))
    out = r.stdout
    assert "FAILURES=0" in re_summary(out), out
    assert "rpc rank_pvp_other_player_die [137] sent (fire-and-forget)" in out, out
    assert "expect win == True" in out, out
    assert "pump decode exception" not in out, out
    assert r.returncode == 0, (out + r.stderr)
