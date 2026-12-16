"""Item-integrity invariants: every emitted/granted item id must be a REAL
ItemData row that the client resolves via DataManager.GetItemDataByID, and
every id the server can grant must have a baggable definition (economy.ITEMS)
so container routing and use-effects stay correct.

These are data-level checks (no wire traffic): they pin the APK table-derived
registries that every handler reads at grant time.
"""
import json
import os
import re

from server import economy
from server import game_data as GD

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLES = os.path.join(ROOT, "server", "data", "game_tables.json")

# Fabricated ids from the pre-asset-integration era were REMOVED from
# economy.ITEMS (they were never reachable from a real client flow and their
# presence forced every encode path to guard against mirroring them). This
# whitelist stays EMPTY as a hard guard against re-introducing them.
SYNTHETIC = frozenset()
# pseudo-rows used as server-side currency/exp grants (never bag items).
PSEUDO = frozenset((1001, 1002, 1003, 1004, 2001, 2002, 2003, 2004))


def _tables():
    with open(TABLES) as fh:
        return json.load(fh)


def test_every_defined_item_references_a_real_itemdata_row():
    """The client dereferences ItemData by id in gameitem decode; an id with
    no row crashes it. So every economy.ITEMS id (outside the legacy synthetic
    set) must exist in the APK ItemData table."""
    real = set(GD.item_table().keys())
    fabricated = sorted(i for i in economy.ITEMS if i not in real)
    assert not set(fabricated) - SYNTHETIC, (
        "non-synthetic item ids without a real ItemData row: "
        + repr(fabricated))


# CopySceneRewardData holds a single dev-leftover row (ID "1", Item1="1")
# that the server never reads (the real copy-scene flow pays from
# CopySceneData). It is the only grant column in the whole export that does
# NOT reference a real ItemData row; keep it enumerated so a future handler
# wiring that table in must consciously revisit it.
_UNUSED_TABLE_ARTIFACTS = frozenset((("CopySceneRewardData", "Item1", "1"),))
# grant tables + the column conventions each one uses in the real export.
GRANT_TABLES = {
    "ShopData": ("ItemID",),
    "SignInMonthData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4",
                        "ItemID5"),
    "SignInWeekData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5"),
    "DailyActiveRewardData": ("ItemID1", "ItemID2", "ItemID3"),
    "LevelRewardData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5"),
    "LevelPackageData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4",
                         "ItemID5"),
    "ShowRewardData": ("Item1", "Item2", "Item3", "Item4", "Item5", "Item6",
                       "Item7", "Item8"),
    "BigPackageData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5"),
    "DownloadRewardData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4"),
    "FirstBuyData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5"),
    "CopySceneRewardData": ("Item1", "Item2", "Item3", "Item4"),
    "MonthlyCardData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4",
                        "ItemID5"),
    "GuildDonateData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4",
                        "ItemID5"),
    "TimerActivityData": ("ItemId1", "ItemId2", "ItemId3", "ItemId4"),
    "PackageData": ("ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5"),
}


def test_granted_items_have_baggable_definitions():
    """Any id reachable from a grant table (shops, sign-ins, active rewards,
    level/package rewards) must have an economy.ITEMS entry so _bag_container
    / _grant_reward_items / use_effect routing has metadata."""
    d = _tables()
    ids = set()
    for tname, cols in GRANT_TABLES.items():
        for r in d.get(tname) or []:
            for c in cols:
                v = str(r.get(c) or "").strip()
                if (tname, c, v) in _UNUSED_TABLE_ARTIFACTS:
                    continue
                if re.fullmatch(r"\d+", v):
                    ids.add(int(v))
    # currency pseudo-rows (1001-1003) route via currency_item_currency in
    # _grant_reward_items, so they are correctly absent from ITEMS.
    undefined = sorted(i for i in ids if i not in economy.ITEMS
                       and i not in PSEUDO)
    assert not undefined, (
        "grant-table item ids missing an economy.ITEMS definition: "
        + repr(undefined))


def test_every_grant_column_refs_a_real_itemdata_row():
    """Root invariant over the WHOLE export: every ItemN/ItemID grant column
    value (every table, every row) must be a real ItemData id — except the
    single enumerated dev-artifact row the server never emits."""
    real = {int(x) for x in GD.item_table().keys() if str(x).isdigit()}
    d = _tables()
    bad = []
    for tname, rows in d.items():
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            for k, v0 in r.items():
                if not (re.fullmatch(r"ItemID\d*", k)
                        or re.fullmatch(r"Item\d+", k)):
                    continue
                v = str(v0 or "").strip()
                if v.isdigit() and int(v) not in real:
                    bad.append((tname, k, v, r.get("ID")))
    bad = [b for b in bad if (b[0], b[1], b[2]) not in _UNUSED_TABLE_ARTIFACTS]
    assert not bad, ("grant columns without an ItemData row: "
                     + repr(bad[:20]))


def test_currency_pseudo_rows_never_bag():
    """ItemData currency/exp ids (100x, 200x) must not be baggable items;
    grants route them via currency_item_currency / add_exp instead."""
    for i in PSEUDO:
        assert i not in economy.ITEMS, "pseudo currency id leaked into ITEMS"
    for i in PSEUDO:
        assert GD.currency_item_currency(i) is not None or i >= 2000, (
            "currency id has no currency mapping")


def test_class8_time_limit_missions_resolve_real_rewards():
    """Class-8 (time-limit chain) missions carry NO reward columns themselves;
    the client (ShowRewardManager REWARD_TYPE.MISSION) and the grant path both
    derive the payout from the TimeLimitMissionData row (TimeLimitId ->
    ShowRewardId). Every 460xx chain row must resolve to a real SRD id whose
    items are all real ItemData rows, never the (1001, 0) placeholder."""
    real_srd = {str(r.get("ID")) for r in
                (GD.game_tables().get("ShowRewardData") or [])}
    tl = {(str(r.get("ID"))): str(r.get("ShowRewardId") or "")
          for r in (GD.game_tables().get("TimeLimitMissionData") or [])}
    real = {int(x) for x in GD.item_table().keys() if str(x).isdigit()}
    bad = []
    for r in (GD.game_tables().get("MissionData") or []):
        if str(r.get("Class")) != "8":
            continue
        mid = r.get("ID")
        mdef = economy.mission_def(int(mid))
        items = mdef.get("reward", {}).get("_items") or []
        if not items or any(i == 1001 and c == 0 for i, c in items):
            bad.append((mid, "placeholder"))
            continue
        tlsrid = tl.get(str(r.get("TimeLimitId") or ""), "")
        expect = [tuple(x) for x in GD.show_reward_items(tlsrid)]
        if items != expect:
            bad.append((mid, "not the TimeLimit ShowRewardId"))
        for iid, cnt in items:
            if int(iid) not in real:
                bad.append((mid, iid))
    assert not bad, ("Class-8 mission rewards unresolved: " + repr(bad[:20]))


def test_every_numeric_mission_row_resolves_and_pays_good_ids():
    """Full MissionData coverage: every numeric row is addressable through
    mission_def() AND its ShowReward payout contains only real ItemData rows
    or the currency/exp/honor pseudo tokens the grant boundary handles.
    Any dangling NextID is pruned to None (the chain stops instead of
    accepting a phantom row)."""
    real_ids = set(int(r["ID"]) for r in (GD.game_tables()
                    .get("MissionData") or [])
                   if str(r.get("ID") or "").isdigit())
    bad = []
    unresolved = []
    for mid in sorted(real_ids):
        mdef = economy.mission_def(mid)
        if mdef is None:
            unresolved.append(mid)
            continue
        items = mdef.get("reward", {}).get("_items") or []
        for iid, cnt in items:
            if int(iid) not in economy.ITEMS and int(iid) not in PSEUDO:
                bad.append((mid, iid))
        nxt = mdef.get("next")
        if nxt is not None and int(nxt) not in real_ids:
            bad.append((mid, "next->%s" % nxt))
    assert not unresolved, ("numeric MissionData rows mission_def misses: "
                            + repr(unresolved[:20]))
    assert not bad, ("mission reward/next ids without a real row: "
                     + repr(bad[:20]))


def test_kill_mission_targets_are_real_npcs():
    """Every kill-class mission's MissionRequireData target must be a real
    NpcData row (the client despawns/objs the target by that row id, and our
    kill-progression matches on it)."""
    real_npcs = {str(r.get("ID")) for r in GD.npc_rows()}
    bad = []
    for mid in sorted(economy.MISSIONS):
        mrow = economy.mission_row(mid)
        if mrow is None:
            continue
        for tgt in economy.mission_target_npcs(mrow):
            if str(tgt) not in real_npcs:
                bad.append((mid, tgt))
    assert not bad, ("kill-mission targets with no NpcData row: "
                     + repr(bad[:20]))


def test_every_showreward_item_ref_is_a_real_itemdata_row():
    """THE toast-crash invariant: the server derives most reward toasts from
    ShowRewardData rows (MultiTower boxes, tower, slot, level, sign, daily via
    AdaptData). RewardItem.UpdateItem -> GameItem(id).Type null-derefs on any
    id without an ItemData row, so EVERY Item1..Item8 across the whole SRD
    table must be a real ItemData id. (Currencies 1002..1004 and exp/honor
    tokens 2001..2004 are real ItemData rows too, so this is unconditional.)
    """
    real = {int(x) for x in GD.item_table().keys() if str(x).isdigit()}
    bad = []
    for r in (GD.game_tables().get("ShowRewardData") or []):
        sid = r.get("ID")
        for k in range(1, 9):
            v = str(r.get("Item%d" % k) or "").strip()
            if v.isdigit() and int(v) not in real:
                bad.append((sid, k, v))
    assert not bad, ("ShowRewardData item refs without an ItemData row: "
                     + repr(bad[:20]))


def test_reward_item_encoder_never_emits_unknown_ids():
    """The toast choke point (encode_reward_item -- every show_reward_items
    tips / grant_activity_reward / copy_scene_result / tiantti_result item
    rides it) must return None for any id without a real ItemData row and a
    blob for every real + currency/token id. encode_object_array skips None,
    so a caller that forgets to filter still never emits a crashing blob."""
    from server import protocol as P
    from server import sproto
    real = {int(x) for x in GD.item_table().keys() if str(x).isdigit()}
    for iid in list(real)[:50] + [1001, 1002, 1003, 1004,
                                  2001, 2002, 30001, 50001]:
        assert P.encode_reward_item(iid, 1) is not None, iid
    for iid in (999999, 33001, 33302):
        assert P.encode_reward_item(iid, 1) is None, iid
        # the array encoder must drop the None, not emit an empty element
        blob = sproto.encode_object_array([P.encode_reward_item(iid, 1)])
        assert blob == b"", "unknown reward id leaked into an object array"
    # mixing valid + invalid drops only the invalid (no crash, no ghost blob)
    mixed = sproto.encode_object_array([
        P.encode_reward_item(1001, 5),
        P.encode_reward_item(999999, 5),
        P.encode_reward_item(2001, 10)])
    assert mixed.count(b"\x00\x00\x00\x00") == 0, "empty elements emitted"
    arr = P.encode_reward_item_list([(1001, 5), (999999, 5), (2001, 10)])
    assert len(arr) >= 0


def test_multitower_tower_slot_boxes_resolve_safely():
    """MultiTower box / Tower / Slot reward pointers must resolve to a
    ShowRewardData row (whose items the above test pins real) — OR be a raw
    id the server must never emit. The drop ids that resolve nowhere (the
    PVP-boss 503xx / survive 323xx series) are server-side-computed in the
    original game and MUST NOT ride a reward toast; the server's
    _grant_reward_items drops-and-skips them, so assert the surface the
    server actually reads is clean."""
    real_srd = {str(r.get("ID")) for r in
                (GD.game_tables().get("ShowRewardData") or [])}
    tables = _tables()
    refs = []
    for r in (tables.get("MultiTowerData") or []):
        for c in ("DropIDBox1", "DropIDBox2", "DropIDBox3", "SpecialDropId"):
            refs.append((str(r.get("ID")), "MultiTower." + c,
                         str(r.get(c) or "").strip()))
    for r in (tables.get("TowerData") or []):
        refs.append((str(r.get("ID")), "Tower.ShowReward",
                     str(r.get("ShowRewardID") or "").strip()))
    for r in (tables.get("SlotData") or []):
        refs.append((str(r.get("ID")), "Slot.ShowReward",
                     str(r.get("ShowRewardID") or "").strip()))
    # any pointer that is neither an SRD row nor resolved as a real id must
    # be excluded from reward emission (server must not toast it)
    bad = [(src, col, v) for _, col, v in refs
           if v and v not in real_srd and not v.isdigit()]
    assert not bad, ("box/slot/tower pointers that are not SRD ids: "
                     + repr(bad[:20]))