"""Unit tests for the sproto codec (pack/unpack, object encode/decode)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import sproto


def pad8(data: bytes) -> bytes:
    """The client's pack zero-pads the final 8-byte group; unpack restores
    those zeros. The sproto decoder is header-driven, so the padding is
    harmless — but byte-exact round-trips must account for it."""
    rem = len(data) % 8
    return data if rem == 0 else data + b"\x00" * (8 - rem)


def test_pack_roundtrip_all_zero():
    data = b"\x00" * 64
    assert sproto.sproto_unpack(sproto.sproto_pack(data)) == pad8(data)


def test_pack_roundtrip_all_nonzero():
    data = bytes(range(1, 65))
    assert sproto.sproto_unpack(sproto.sproto_pack(data)) == pad8(data)


def test_pack_roundtrip_random_patterns():
    import random
    rng = random.Random(1234)
    for trial in range(200):
        length = rng.randint(0, 300)
        data = bytes(rng.randint(0, 255) for _ in range(length))
        packed = sproto.sproto_pack(data)
        assert sproto.sproto_unpack(packed) == pad8(data), "trial %d" % trial


def test_pack_never_grows_past_two_x():
    data = bytes(range(256)) * 4
    packed = sproto.sproto_pack(data)
    # worst case: literal blocks add ~2 bytes per 8 bytes
    assert len(packed) <= len(data) + (len(data) // 8) * 2 + 2


def test_frame_roundtrip():
    payload = sproto.encode_object({0: 218, 1: 42})
    wire = sproto.frame_encode(payload)
    dec = sproto.FrameDecoder()
    frames = dec.feed(wire)
    # unpacked payload may carry zero padding from the final 8-byte group
    assert frames[0] == pad8(payload)


def test_frame_split_across_feed():
    payload = sproto.encode_object({0: 7})
    wire = sproto.frame_encode(payload)
    dec = sproto.FrameDecoder()
    assert dec.feed(wire[:3]) == []
    frames = dec.feed(wire[3:])
    assert frames[0] == pad8(payload)


def test_encode_object_small_int():
    enc = sproto.encode_object({0: 5})
    assert sproto.decode_fields(enc) == {0: 5}


def test_encode_object_negative_small_int():
    # the client never header-encodes negatives (uint cast in write_integer);
    # they go into the body as 4-byte ints
    enc = sproto.encode_object({0: -1})
    assert sproto.decode_typed(enc, {0: "i"}) == {0: -1}


def test_encode_object_int32():
    enc = sproto.encode_object({0: 100000})
    assert sproto.decode_typed(enc, {0: "i"}) == {0: 100000}


def test_encode_object_int64():
    enc = sproto.encode_object({0: 5_000_000_000})
    assert sproto.decode_typed(enc, {0: "i"}) == {0: 5_000_000_000}


def test_encode_object_negative_int64():
    enc = sproto.encode_object({0: -5_000_000_000})
    assert sproto.decode_typed(enc, {0: "i"}) == {0: -5_000_000_000}


def test_encode_object_bool():
    assert sproto.decode_fields(sproto.encode_object({1: True})) == {1: 1}
    assert sproto.decode_fields(sproto.encode_object({1: False})) == {1: 0}


def test_encode_object_string():
    enc = sproto.encode_object({3: "hello gangster"})
    assert sproto.decode_fields(enc) == {3: "hello gangster"}


def test_encode_object_sparse_tags():
    enc = sproto.encode_object({0: 1, 100: 2, 101: "x"})
    assert sproto.decode_fields(enc) == {0: 1, 100: 2, 101: "x"}


def test_nested_object():
    pos = sproto.encode_object({0: 10, 1: 20, 2: 30, 3: 45})
    enc = sproto.encode_object({0: pos})
    d = sproto.decode_typed(enc, {0: "o"})
    inner = sproto.decode_typed(d[0], {0: "i", 1: "i", 2: "i", 3: "i"})
    assert inner == {0: 10, 1: 20, 2: 30, 3: 45}


def test_integer_array_roundtrip():
    blob = sproto.encode_integer_array([1, 2, 3, -4])
    assert blob[0] == 4  # element width byte
    enc = sproto.encode_object({5: blob})
    assert sproto.decode_typed(enc, {5: "ia"}) == {5: [1, 2, 3, -4]}

def test_object_array_roundtrip():
    objs = [{0: 1, 1: "x"}, {0: 2, 1: "yy"}]
    blob = sproto.encode_object_array(objs)
    enc = sproto.encode_object({5: blob})
    elems = sproto.decode_typed(enc, {5: "oa"})[5]
    decoded = [sproto.decode_fields(e) for e in elems]
    assert decoded == objs


def test_decoder_reader_stream():
    """Simulate the client's exact wire decode: Package + body in one payload."""
    pkg = sproto.encode_object({0: 4, 1: 77})   # type=4(login) session=77
    body = sproto.encode_object({0: 77, 1: "12345", 2: 0})
    payload = pkg + body

    dec = sproto.Decoder(payload)
    ptype = session = None
    while (tag := dec.next_tag()) is not None:
        if tag == 0:
            ptype = dec.read_integer()
        elif tag == 1:
            session = dec.read_integer()
    assert (ptype, session) == (4, 77)
    body_fields = sproto.decode_fields(payload, dec.pos)
    assert body_fields == {0: 77, 1: "12345", 2: 0}


# --- client wire-tag contract: encoders must use the client's DECODE-switch
# tags, which can skip "unused" wires (old fields removed from the class).
# Property set_field(N) indices in the decompiled classes may differ from the
# wire tags — the decode switch is authoritative (see mail_update/guild_info/
# shop_item). These tests pin each fixed encoder against that switch.

CLIENT_MAIL_UPDATE_SPEC = {0: "i", 1: "i", 3: "s", 4: "i", 5: "i", 6: "i",
                           7: "s", 8: "i", 9: "i", 11: "i"}
CLIENT_GUILD_INFO_SPEC = {0: "i", 1: "s", 2: "s", 3: "i", 4: "i", 5: "i",
                          6: "i", 7: "i", 8: "i", 9: "i", 10: "i", 11: "i",
                          12: "s", 13: "b", 14: "i", 16: "b", 17: "b",
                          18: "i", 19: "i", 20: "i", 21: "i", 22: "i"}
CLIENT_SHOP_ITEM_SPEC = {0: "s", 1: "s", 2: "i", 3: "i", 4: "i", 5: "i",
                         7: "i", 8: "i", 9: "i"}


def test_encode_mail_update_matches_client_decode_switch():
    from server import protocol as P
    blob = P.encode_mail_update(123, 5, "Hey", 456, 789, 0, "Pay up",
                                0, 10, gold=7, diamond=8, expireday=30)
    d = sproto.decode_typed(sproto.as_bytes(blob), CLIENT_MAIL_UPDATE_SPEC)
    assert d[0] == 123 and d[1] == 5 and d[3] == "Hey"
    assert d[5] == 789 and d[7] == "Pay up"
    assert d[11] == 30            # expireday rides tag 11, not 10
    assert 2 not in d             # tag 2 is never on the wire


def test_encode_guild_info_matches_client_decode_switch():
    from server import protocol as P
    blob = P.encode_guild_info(7, "Crew", "Boss", chief_id=9, exp=10,
                               skill_point=2, level=3, member_num=5,
                               combo=4, apply_num=1, apply_max=5,
                               max_player=50, notice="hi",
                               is_need_appro=True, state=0, job=2,
                               vice_num=2, elder_num=3, icon=11)
    d = sproto.decode_typed(sproto.as_bytes(blob), CLIENT_GUILD_INFO_SPEC)
    assert d[0] == 7 and d[1] == "Crew" and d[2] == "Boss"
    assert d[13] is True and d[14] > 0
    assert d[18] == 2 and d[19] == 3       # viceNum/elderNum live at 18/19
    assert d[20] == 2 and d[21] == 11      # playerJob/icon, NOT declaration 19/20
    assert d[22] == 0
    assert 15 not in d                     # wire tag 15 is unused


def test_encode_shop_item_matches_client_decode_switch():
    from server import protocol as P
    blob = P.encode_shop_item(1001, "20001", price_type=1, price=50,
                              limit=10, cur_num=6, discount=80, quality=3,
                              class0=4)
    d = sproto.decode_typed(sproto.as_bytes(blob), CLIENT_SHOP_ITEM_SPEC)
    assert d[0] == "1001" and d[1] == "20001"
    assert d[7] == 6 and d[8] == 80 and d[9] == 4   # curNum/Discount/Class
    assert 6 not in d                                # wire tag 6 is unused
