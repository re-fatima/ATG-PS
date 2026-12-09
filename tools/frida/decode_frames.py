#!/usr/bin/env python3
"""Decode sProto game frames captured by atg_redirect.js (TX/RX hex lines).

Usage: python3 tools/frida/decode_frames.py /tmp/fr_cap.log

The Frida script logs one line per send/recv on the captured game socket(s):
    [atg] TX fd=217 n=54 <hex>
    [atg] RX fd=217 n=34 <hex>
We reassemble each fd+direction stream in order and split it with the client's
own sProto framing (server.sproto.FrameDecoder), then print the Package header
(type for pushes / session for responses) plus the body field tags.
"""
import re
import sys
from collections import defaultdict

sys.path.insert(0, ".")
from server import sproto, protocol as P  # noqa: E402

LINE = re.compile(r"\[atg\] (TX|RX) fd=(\d+) n=(\d+) ([0-9a-fA-F]+)")


def main(path: str) -> None:
    streams = defaultdict(bytearray)  # (dir, fd) -> bytes
    order = []
    for line in open(path, errors="ignore"):
        m = LINE.search(line)
        if not m:
            continue
        direction, fd, _n, hexs = m.groups()
        key = (direction, int(fd))
        if key not in order:
            order.append(key)
        streams[key] += bytes.fromhex(hexs)

    for key in order:
        direction, fd = key
        data = bytes(streams[key])
        print(f"\n===== {direction} fd={fd} total={len(data)} bytes =====")
        # manual split: 2-byte big-endian length prefix; length 0 = keepalive (skip)
        payloads = []
        i, n = 0, len(data)
        while i + 2 <= n:
            ln = int.from_bytes(data[i:i + 2], "big")
            i += 2
            if ln == 0:
                continue
            if i + ln > n:
                print(f"  partial frame want={ln} have={n - i}")
                break
            packed = data[i:i + ln]
            i += ln
            try:
                payloads.append(sproto.sproto_unpack(packed))
            except Exception as e:  # noqa: BLE001
                print(f"  unpack-error {e!r} len={ln}")
        seen = set()
        for idx, payload in enumerate(payloads):
            if payload in seen:      # send+write / recv+read duplicates
                continue
            seen.add(payload)
            try:
                msg = P.parse_frame(payload, response=(direction == "RX"))
                print(f"  [{idx}] type={msg.type} session={msg.session} "
                      f"len={len(payload)} body={msg.body}")
            except Exception as e:  # noqa: BLE001
                print(f"  [{idx}] len={len(payload)} decode-error {e!r} "
                      f"hex={payload[:24].hex()}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fr_cap.log")
