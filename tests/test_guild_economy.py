"""Guild economy (M11): guild shop (req_open_guild_shop / req_buy_guild_goods,
generic ask_shop_list/buy_shop_item with type 3), guild donate, guild logs and
the DB/currency changes they exercise."""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from server import economy
from server import protocol as P
from server import sproto

from tests.test_e2e import server  # noqa: F401  (pytest fixture)
from tests.test_economy import (decode_object_array, fresh_account,
                                login_and_pick)

# Client decode-switch wire tags (sproto skips unused wires): shop_item has no
# tag 6 (curNum=7, Discount=8, Class=9); guild_info skips tag 15 (guildBoss=16,
# guildBattle=17, viceNum=18, elderNum=19, playerJob=20, icon=21,
# disactiveState=22).
SHOP_ITEM_SPEC = {0: "s", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i",
                  7: "i", 8: "i", 9: "i"}
GUILD_INFO_SPEC = {0: "i", 1: "s", 2: "s", 3: "i", 4: "i", 5: "i",
                   6: "i", 7: "i", 8: "i", 9: "i", 10: "i", 11: "i",
                   12: "s", 13: "b", 14: "i", 16: "b", 17: "b",
                   18: "i", 19: "i", 20: "i", 21: "i", 22: "i"}
MEMBER_INFO_SPEC = {0: "i", 1: "i", 2: "s", 3: "i", 4: "i", 5: "i",
                    6: "i", 7: "i", 8: "i", 9: "i", 10: "i", 11: "i",
                    12: "i"}


def _decode_string_list(blob) -> list:
    """A `sa` field arrives pre-decoded as a list; a raw blob still needs the
    u32 total prefix read_string_list expects."""
    if isinstance(blob, list):
        return list(blob)
    raw = sproto.as_bytes(blob)
    return sproto.Decoder(struct.pack("<I", len(raw)) + raw).read_string_list()


async def _new_guild(srv, game_port, name):
    """Create a guild with a leader and one member, return (leader, member,
    guild_id, leader_id, member_id)."""
    leader, leader_id = await login_and_pick(game_port, name + "L")
    member, member_id = await login_and_pick(
        game_port, name + "M", account=fresh_account(srv))
    # ret_guild_create(567): {guild_info, state} — the guild id rides the
    # guild_info object field 0; ret_guild_join(566) echoes {guildId}
    resp = await leader.rpc(P.GUILD_CREATE, {0: name, 1: 1})
    assert resp.body[1] == 0
    guild_id = sproto.decode_typed(sproto.as_bytes(resp.body[0]),
                                   {0: "i"})[0]
    resp = await member.rpc(P.GUILD_JOIN, {0: guild_id})
    assert resp.body[0] == guild_id
    return leader, member, guild_id, leader_id, member_id


@pytest.mark.asyncio
async def test_guild_shop_dedicated_handlers(server):
    """req_open_guild_shop (171) lists all GUILD_SHOP goods with the right
    price types; req_buy_guild_goods (172) spends the matching currency."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Shop")

    shop = await member.rpc(P.REQ_OPEN_GUILD_SHOP)
    assert shop.body[0] == 3
    goods = [sproto.decode_typed(g, SHOP_ITEM_SPEC)
             for g in decode_object_array(shop.body[1])]
    assert sorted(int(g[0]) for g in goods) == \
        sorted(g["goods_id"] for g in economy.GUILD_SHOP)
    for g in goods:
        item = next(x for x in economy.GUILD_SHOP
                    if x["goods_id"] == int(g[0]))
        assert g[3] == economy.PRICE_TYPE_BY_CURRENCY[item["currency"]]
        assert g[4] == item["price"]

    # buy one item with guild contribution
    good = next(x for x in economy.GUILD_SHOP
                if x["currency"] == economy.CURRENCY_CONTRIBUTE)
    srv.db.add_currency(member_id, economy.CURRENCY_CONTRIBUTE, good["price"])
    buy = await member.rpc(P.REQ_BUY_GUILD_GOODS,
                           {0: str(good["goods_id"]), 1: 1})
    assert buy.body[0] == str(good["item_id"])
    assert buy.body[2] == good["price"]
    assert srv.db.get_item_count(member_id, good["item_id"]) >= good["count"]
    assert srv.db.get_currency(member_id, economy.CURRENCY_CONTRIBUTE) == 0

    # insufficient balance: push still reports cost, nothing is granted
    other = next(x for x in economy.GUILD_SHOP
                 if x["currency"] == economy.CURRENCY_CONTRIBUTE
                 and x["goods_id"] != good["goods_id"])
    buy = await member.rpc(P.REQ_BUY_GUILD_GOODS,
                           {0: str(other["goods_id"]), 1: 1})
    assert buy.body[2] == other["price"]
    assert srv.db.get_item_count(member_id, other["item_id"]) == 0

    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_guild_shop_via_generic_shop_type3(server):
    """ask_shop_list(3) + buy_shop_item(type 3) reach the same GUILD_SHOP
    catalog through the generic shop path."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Gen")

    resp = await member.rpc(P.ASK_SHOP_LIST, {0: 3})
    assert resp.body[0] == 3
    goods = [sproto.decode_typed(g, SHOP_ITEM_SPEC)
             for g in decode_object_array(resp.body[3])]
    assert any(int(g[0]) == economy.GUILD_SHOP[0]["goods_id"]
               for g in goods)

    good = next(x for x in economy.GUILD_SHOP
                if x["currency"] == economy.CURRENCY_CONTRIBUTE)
    srv.db.add_currency(member_id, economy.CURRENCY_CONTRIBUTE, good["price"])
    buy = await member.rpc(P.BUY_SHOP_ITEM,
                           {0: str(good["goods_id"]), 1: 1, 2: 3})
    assert buy.body[0] == 0
    assert srv.db.get_item_count(member_id, good["item_id"]) >= good["count"]

    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_guild_donate_and_limits(server):
    """guild_donate spends currency, credits member + guild all_contribute,
    grows guild exp/level and enforces the per-option daily count."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Dona")

    opt = "1"  # 200k cash -> +60 contribute, +600 guild exp, 10/day
    # mint enough cash for the daily cap plus one failure
    srv.db.add_currency(leader_id, economy.CURRENCY_CASH, 20)
    cash0 = srv.db.get_currency(leader_id, economy.CURRENCY_CASH)
    srv.db.add_currency(leader_id, economy.CURRENCY_CASH, 200000 * 10)

    for i in range(10):
        donate = await leader.rpc(P.GUILD_DONATE, {0: opt})
        assert donate.body[0] == 0
        assert donate.body[2] == 60 * (i + 1)
        assert donate.body[3] == 60 * (i + 1)
        assert donate.body[5] == 600 * (i + 1)

    # 11th effort within the same day must fail (daily cap reached)
    donate = await leader.rpc(P.GUILD_DONATE, {0: opt})
    assert donate.body[0] == 3

    # an unknown donate id fails with state 2 and spends nothing
    cash_now = srv.db.get_currency(leader_id, economy.CURRENCY_CASH)
    donate = await leader.rpc(P.GUILD_DONATE, {0: "999"})
    assert donate.body[0] == 2
    assert srv.db.get_currency(leader_id, economy.CURRENCY_CASH) == cash_now

    # guild exp/level persisted in the guilds table
    g = srv.db.get_guild(guild_id)
    assert g["exp"] == 6000
    assert g["level"] >= 1
    assert g["all_contribute"] == 600

    await leader.close()
    await member.close()


GUILD_SKILL_SPEC = {0: "i", 1: "i"}
GUILD_STAR_SPEC = {0: "s", 1: "i"}


@pytest.mark.asyncio
async def test_guild_skill_list_and_level(server):
    """req_guild_skill pushes all skill types (level 0); guild_skill_level
    spends cash + contribution and caps at the guild level."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Skil")

    skills = await leader.rpc(P.REQ_GUILD_SKILL)
    rows = [sproto.decode_typed(g, GUILD_SKILL_SPEC)
            for g in decode_object_array(skills.body[0])]
    assert sorted(int(r[0]) for r in rows) == \
        sorted(int(t) for t in __import__("server.game_data",
                                          fromlist=["guild_skill_types"])
               .guild_skill_types())
    assert all(r[1] == 0 for r in rows), "fresh guild has no skill levels"

    # level 1 takes cost 10000 cash + 10000 contribution (guild level 1 ok)
    cash0 = srv.db.get_currency(member_id, economy.CURRENCY_CASH)
    srv.db.add_currency(member_id, economy.CURRENCY_CASH, 1000000)
    srv.db.add_currency(member_id, economy.CURRENCY_CONTRIBUTE, 1000000)
    out = await member.rpc(P.GUILD_SKILL_LEVEL, {0: 0})
    assert out.body[0] == 0, "state ok"
    assert out.body[1] == 0
    assert out.body[3] == 1
    assert srv.db.get_guild_skill(guild_id, 0) == 1
    assert srv.db.get_currency(member_id, economy.CURRENCY_CASH) == cash0 + 990000

    # level 2 is blocked: skill level may never exceed the guild level (1)
    out = await member.rpc(P.GUILD_SKILL_LEVEL, {0: 0})
    assert out.body[0] == 3
    assert srv.db.get_guild_skill(guild_id, 0) == 1

    # unknown skill type fails without spending
    cash = srv.db.get_currency(member_id, economy.CURRENCY_CASH)
    out = await member.rpc(P.GUILD_SKILL_LEVEL, {0: 99})
    assert out.body[0] == 2
    assert srv.db.get_currency(member_id, economy.CURRENCY_CASH) == cash

    # insufficient cash -> state 4, no level change (contribution still high)
    srv.db.set_guild_level(guild_id, 10)
    srv.db.add_currency(member_id, economy.CURRENCY_CASH, -cash0 - 970000)
    srv.db.add_currency(member_id, economy.CURRENCY_CASH, -100)
    assert srv.db.get_currency(member_id, economy.CURRENCY_CASH) == 19900
    out = await member.rpc(P.GUILD_SKILL_LEVEL, {0: 0})
    assert out.body[0] == 4
    assert srv.db.get_guild_skill(guild_id, 0) == 1

    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_guild_star_chart_and_upgrade(server):
    """req_guild_star pushes the full 102-star chart (fresh = all locked);
    update_guild_star spends contribution+cash to activate the first open
    star and rejects out-of-order / repeated / unaffordable upgrades."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Star")
    gd = __import__("server.game_data", fromlist=["guild_star_rows"])

    chart = await leader.rpc(P.REQ_GUILD_STAR)
    stars = [sproto.decode_typed(g, GUILD_STAR_SPEC)
             for g in decode_object_array(chart.body[0])]
    assert len(stars) == len(gd.guild_star_rows())
    assert all(r[1] == 0 for r in stars), "fresh guild has no stars"

    first = gd.guild_star_rows()[0]
    cost1 = int(first["Cost1"])
    cost2 = int(first["Cost2"])
    srv.db.add_currency(leader_id, economy.CURRENCY_CONTRIBUTE, cost1)
    srv.db.add_currency(leader_id, economy.CURRENCY_CASH, cost2)

    # out-of-order upgrade (a later star) is rejected before any spend
    later = gd.guild_star_rows()[1]
    out = await leader.rpc(P.UPDATE_GUILD_STAR, {0: later["ID"]})
    assert out.body == {}, "failure push carries no map"
    assert srv.db.get_currency(leader_id, economy.CURRENCY_CONTRIBUTE) == cost1

    # locking the first star succeeds and spends both currencies
    cash0 = srv.db.get_currency(leader_id, economy.CURRENCY_CASH)
    out = await leader.rpc(P.UPDATE_GUILD_STAR, {0: first["ID"]})
    assert out is not None, "success push carries the refreshed chart"
    assert srv.db.get_currency(leader_id, economy.CURRENCY_CONTRIBUTE) == 0
    assert srv.db.get_currency(leader_id, economy.CURRENCY_CASH) == cash0 - cost2
    assert srv.db.get_guild_star_states(guild_id)[first["ID"]] == 1
    # the pushed chart reflects the new state
    stars2 = [sproto.decode_typed(g, GUILD_STAR_SPEC)
              for g in decode_object_array(out.body[0])]
    assert dict((r[0], r[1]) for r in stars2)[first["ID"]] == 1

    # repeated activation is rejected (empty chart push, no state change)
    out = await leader.rpc(P.UPDATE_GUILD_STAR, {0: first["ID"]})
    assert out.body == {}
    assert srv.db.get_guild_star_states(guild_id)[first["ID"]] == 1

    # unknown star rejected
    acont = srv.db.get_currency(leader_id, economy.CURRENCY_CONTRIBUTE)
    out = await leader.rpc(P.UPDATE_GUILD_STAR, {0: "9999"})
    assert out.body == {}
    assert srv.db.get_currency(leader_id, economy.CURRENCY_CONTRIBUTE) == acont

    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_guild_member_info_and_logs(server):
    """req_guild_member_info pushes full member rows (vip/profession/level/
    contribute/all_contribute/combValue/battle); guild_log returns the
    recorded entries as a string array."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Info")

    srv.db.add_currency(leader_id, economy.CURRENCY_CASH, 200000)
    await leader.rpc(P.GUILD_DONATE, {0: "1"})

    resp = await leader.rpc(P.REQ_GUILD_MEMBER_INFO, {0: guild_id})
    mlist = await leader.next_push(P.RET_GUILD_MEMBER_INFO)
    members = {sproto.decode_typed(m, MEMBER_INFO_SPEC)[1]:
               sproto.decode_typed(m, MEMBER_INFO_SPEC)
               for m in decode_object_array(mlist.body[0])}
    assert leader_id in members and member_id in members
    me = members[leader_id]
    assert me[6] == 60, "member contribute after donation"
    assert me[11] == 60, "all_contribute"
    assert me[9] == 0, "chief job"
    assert me[12] == 0

    resp = await leader.rpc(P.GUILD_LOG)
    log = await leader.next_push(P.RET_GUILD_LOG)
    assert log is not None
    lines = _decode_string_list(log.body[0])
    text = "\n".join(lines)
    assert "founded" in text and "joined" in text and "donated" in text
    # GuildLogUIRootLogic.GetLogs splits on '^' and reads the unix-seconds
    # timestamp from array[Length-2] — every line must be "<text>^<sec>^".
    assert all(
        len(line.split("^")) == 3 and int(line.split("^")[1]) > 0
        for line in lines)

    await leader.close()
    await member.close()


@pytest.mark.asyncio
async def test_guild_invite(server):
    """guild_invite (247) pushes guild_invite_accept (639) to an online
    guildless target; already-guilded targets are rejected."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Inv")

    # a member already in a guild cannot be invited
    resp = await leader.rpc(P.GUILD_INVITE, {0: member_id})
    assert resp.body[0] == 3

    # a guildless online player gets the push (name/guildId/guildName)
    outsider, outsider_id = await login_and_pick(
        game_port, "Outsider", account=fresh_account(srv))
    resp = await leader.rpc(P.GUILD_INVITE, {0: outsider_id})
    assert resp.body[0] == 0
    inv = await outsider.next_push(P.GUILD_INVITE_ACCEPT)
    assert inv is not None
    assert inv.body[1] == guild_id
    assert inv.body[2] == "Inv"

    # an unknown target is rejected
    resp = await leader.rpc(P.GUILD_INVITE, {0: 999999})
    assert resp.body[0] == 2

    await leader.close()
    await member.close()
    await outsider.close()


@pytest.mark.asyncio
async def test_guild_new_member_push_carries_member_info(server):
    """sync_guild_new_member (580) must carry a FULL guild_member_info object
    at field 0 (client handler AddNewMember(request.guild_member_info)) — a
    bare name string there desyncs the recipient's sproto pump."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Nmp")
    # drain the member-join notifications from _new_guild so each side's next
    # sync_guild_new_member is about the following joiner
    await leader.drain(0.3)
    await member.drain(0.3)

    joiner, joiner_id = await login_and_pick(
        game_port, "NmpJoin", account=fresh_account(srv))
    resp = await joiner.rpc(P.GUILD_JOIN, {0: guild_id})
    assert resp.body[0] == guild_id

    for who, who_id in ((leader, leader_id), (member, member_id)):
        push = await who.next_push(P.SYNC_GUILD_NEW_MEMBER, timeout=2.0)
        assert push is not None, "online guild members must be notified"
        info = sproto.decode_typed(sproto.as_bytes(push.body[0]),
                                   MEMBER_INFO_SPEC)
        assert info[1] == joiner_id, "new member characterId"
        assert info[2] == "NmpJoin", "new member name rides field 2"
        assert info[9] in (3, 4), "job is Member/Candidate"

    await leader.close()
    await member.close()
    await joiner.close()


@pytest.mark.asyncio
async def test_guild_approve_reserve_and_job_change(server):
    """guild_approve_resverve (154): a Candidate (job 4, guild requires
    approval) is promoted to Member (job 3) or kicked; guild_job_change (150)
    {characterId, jobId} promotes a member to a higher rank — both answered
    by full ret pushes {characterId, isAgree/job, state}."""
    srv, gate_port, game_port = server
    leader, member, guild_id, leader_id, member_id = \
        await _new_guild(srv, game_port, "Aprv")
    # all open membership notifications drained below use per-joiner pushes
    await leader.drain(0.3)
    await member.drain(0.3)

    # requirement approval -> joiners land as Candidates
    resp = await leader.rpc(P.REQ_SETING_GUILD_APPRO,
                            {0: guild_id, 1: True})
    assert resp.body[0] == 0
    cand, cand_id = await login_and_pick(
        game_port, "Cand", account=fresh_account(srv))
    resp = await cand.rpc(P.GUILD_JOIN, {0: guild_id})
    assert resp.body[0] == guild_id
    row = srv.db.get_guild_member(guild_id, cand_id)
    assert row["job"] == 4, "joiner is a Candidate when approval required"
    await leader.drain(0.3)

    # leader approves -> Member
    resp = await leader.rpc(P.GUILD_APPROVE_RESVERVE, {0: cand_id, 1: 1})
    assert resp.body[0] == 0
    ret = await leader.next_push(P.RET_GUILD_APPROVE_RESVERVE)
    assert ret is not None and ret.body[0] == cand_id
    assert ret.body[1] == 1 and ret.body[2] is True
    assert srv.db.get_guild_member(guild_id, cand_id)["job"] == 3

    # leader promotes the approved member to a higher rank; the rpc is
    # ONE-WAY (alias 589) so the response we read IS the ret_guild_job_change
    # push {characterId, job, state}
    resp = await leader.rpc(P.GUILD_JOB_CHANGE, {0: cand_id, 1: 2})
    assert resp.body[0] == cand_id
    assert resp.body[1] == 2 and resp.body[2] is True
    assert srv.db.get_guild_member(guild_id, cand_id)["job"] == 2

    # reject the next candidate -> removed from the guild
    cand2, cand2_id = await login_and_pick(
        game_port, "Cand2", account=fresh_account(srv))
    await cand2.rpc(P.GUILD_JOIN, {0: guild_id})
    await leader.drain(0.3)
    resp = await leader.rpc(P.GUILD_APPROVE_RESVERVE, {0: cand2_id, 1: 0})
    assert resp.body[0] == 0
    assert srv.db.get_guild_member(guild_id, cand2_id) is None

    await leader.close()
    await member.close()
    await cand.close()
    await cand2.close()
