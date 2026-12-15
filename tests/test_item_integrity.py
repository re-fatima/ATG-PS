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


def test_granted_items_have_baggable_definitions():
    """Any id reachable from a grant table (shops, sign-ins, active rewards,
    level/package rewards) must have an economy.ITEMS entry so _bag_container
    / _grant_reward_items / use_effect routing has metadata."""
    d = _tables()
    rows = []
    rows += d.get("ShopData") or []
    rows += d.get("SignInMonthData") or []
    rows += d.get("SignInWeekData") or []
    rows += d.get("DailyActiveRewardData") or []
    rows += d.get("LevelRewardData") or []
    rows += d.get("LevelPackageData") or []
    rows += d.get("ShowRewardData") or []
    rows += d.get("BigPackageData") or []
    rows += d.get("DownloadRewardData") or []
    rows += d.get("FirstBuyData") or []
    rows += d.get("CopySceneRewardData") or []
    cols = ("ItemID", "ItemID1", "ItemID2", "ItemID3", "ItemID4", "ItemID5")
    ids = set()
    for r in rows:
        for c in cols:
            v = str(r.get(c) or "").strip()
            if re.fullmatch(r"\d+", v):
                ids.add(int(v))
    # currency pseudo-rows (1001-1003) route via currency_item_currency in
    # _grant_reward_items, so they are correctly absent from ITEMS.
    undefined = sorted(i for i in ids if i not in economy.ITEMS
                       and i not in PSEUDO)
    assert not undefined, (
        "grant-table item ids missing an economy.ITEMS definition: "
        + repr(undefined))


def test_currency_pseudo_rows_never_bag():
    """ItemData currency/exp ids (100x, 200x) must not be baggable items;
    grants route them via currency_item_currency / add_exp instead."""
    for i in PSEUDO:
        assert i not in economy.ITEMS, "pseudo currency id leaked into ITEMS"
    for i in PSEUDO:
        assert GD.currency_item_currency(i) is not None or i >= 2000, (
            "currency id has no currency mapping")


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