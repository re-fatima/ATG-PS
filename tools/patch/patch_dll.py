#!/usr/bin/env python3
"""Patch the hardcoded host/URL strings inside the game's Assembly-CSharp.dll.

The v1.19 client hardcodes these as UTF-16LE in the .NET `#US` string heap:

  gangsterlogin.galaxyaura.com                         (PlayerData.LoginIP, MenuSceneController)
  gangsterlogin2.galaxyaura.com                        (PlayerData.LoginIpClassic)
  http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4     (FileUpdateHelper.mServerUrl)

.NET strings are length-prefixed, so an in-place byte swap only works when the
replacement has the SAME number of characters. This tool enforces that (pick a
DNS name of the right length, or rebuild the assembly with dnlib/Mono.Cecil).

Usage:
  patch_dll.py Assembly-CSharp.dll --list
  patch_dll.py Assembly-CSharp.dll \
      --set gangsterlogin.galaxyaura.com=atg-gate-public-server-01.com \
      --set gangsterlogin2.galaxyaura.com=atg-gate-public-server-02.com \
      --set http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4=http://atg.example.com/MMO_UNITY4 \
      --out Assembly-CSharp.patched.dll
"""
from __future__ import annotations

import argparse
import sys

DEFAULTS = [
    "gangsterlogin.galaxyaura.com",
    "gangsterlogin2.galaxyaura.com",
    "http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4",
]


def _enc(s: str) -> bytes:
    return s.encode("utf-16-le")


def _find_all(hay: bytes, needle: bytes):
    out, i = [], hay.find(needle)
    while i != -1:
        out.append(i)
        i = hay.find(needle, i + 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dll", help="path to Assembly-CSharp.dll")
    ap.add_argument("--list", action="store_true", help="list known strings + offsets")
    ap.add_argument("--set", action="append", default=[], metavar="OLD=NEW",
                    help="replace OLD with NEW (must be same length); repeatable")
    ap.add_argument("--out", help="output path (default: overwrite the input)")
    a = ap.parse_args()

    data = bytearray(open(a.dll, "rb").read())

    if a.list or not a.set:
        for s in DEFAULTS:
            offs = _find_all(bytes(data), _enc(s))
            print("%-52s chars=%-3d hits=%d offsets=%s" %
                  (s, len(s), len(offs), offs[:5]))
        return

    for pair in a.set:
        if "=" not in pair:
            sys.exit("bad --set %r (expected OLD=NEW)" % pair)
        old, new = pair.split("=", 1)
        if len(old) != len(new):
            sys.exit("LENGTH MISMATCH: %r (%d chars) != %r (%d chars).\n"
                     "Pick a replacement with the exact same character count "
                     "(e.g. a DNS CNAME of that length), or rebuild the assembly."
                     % (old, len(old), new, len(new)))
        ob, nb = _enc(old), _enc(new)
        offs = _find_all(bytes(data), ob)
        if not offs:
            sys.exit("not found: %r" % old)
        for off in offs:
            data[off:off + len(ob)] = nb
        print("patched %r -> %r (%d occurrence(s))" % (old, new, len(offs)))

    out = a.out or a.dll
    open(out, "wb").write(data)
    print("wrote", out)


if __name__ == "__main__":
    main()
