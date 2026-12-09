#!/usr/bin/env python3
"""Minimal remote-control helper for the rooted Termux phone.

See the screen and send touches over the same SSH (pinggy) tunnel that the
Frida driver uses.

    python3 tools/driver/phone.py shot  --host H --port P
    python3 tools/driver/phone.py tap   --host H --port P 600 1750
    python3 tools/driver/phone.py swipe --host H --port P 600 1600 600 900 300
    python3 tools/driver/phone.py key   --host H --port P KEYCODE_BACK
    python3 tools/driver/phone.py size  --host H --port P

`screencap -p` and `input` need root — this runs them via `su -c` (Magisk).
Screenshots are pulled to /tmp/phoneshot.png (override with --out).
"""
import argparse
import os
import subprocess
import sys
import time

LOCAL_SHOT = "/tmp/phoneshot.png"


def ssh_base(a):
    base = ["ssh", "-p", str(a.port),
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=15",
            "-o", "LogLevel=ERROR"]
    if getattr(a, "key", None):
        base += ["-i", a.key]
    return base


def target(a):
    return "%s@%s" % (a.user, a.host)


def remote(a, cmd):
    r = subprocess.run(ssh_base(a) + [target(a), cmd],
                       capture_output=True, text=True, timeout=60)
    if r.stdout:
        sys.stdout.write(r.stdout)
    if r.returncode != 0:
        sys.stderr.write(r.stderr or "")
        sys.exit(r.returncode)
    return r


def remote_out(a, cmd):
    r = subprocess.run(ssh_base(a) + [target(a), cmd],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.stderr.write(r.stderr or "")
        sys.exit(r.returncode)
    return r.stdout


def scp_pull(a, remote_path, local_path):
    scp = ["scp", "-P", str(a.port), "-o", "StrictHostKeyChecking=accept-new",
           "-o", "LogLevel=ERROR"]
    if getattr(a, "key", None):
        scp += ["-i", a.key]
    r = subprocess.run(
        scp + ["%s:%s" % (target(a), remote_path), local_path],
        capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.stderr.write(r.stderr or r.stdout)
        sys.exit(r.returncode)


def crop_game(path, spec):
    """Crop the pulled screenshot. spec: 'game' (left 51% split), 'left:N'
    (left N/100 of width), or 'x,y,w,h' explicit; 'none' = leave as-is."""
    if not spec or spec == "none":
        return
    from PIL import Image
    im = Image.open(path)
    W, H = im.size
    if spec == "game":
        box = (0, 0, int(W * 0.51), H)
    elif spec.startswith("left:"):
        frac = float(spec.split(":", 1)[1]) / 100.0
        box = (0, 0, int(W * frac), H)
    else:
        x, y, w, h = [int(v) for v in spec.split(",")]
        box = (x, y, x + w, y + h)
    im.crop(box).save(path)
    print("[phone] cropped %s -> %dx%d" % (path, box[2] - box[0], box[3] - box[1]))


def main():
    conn = argparse.ArgumentParser(add_help=False)
    conn.add_argument("--host", required=True)
    conn.add_argument("--port", required=True, type=int)
    conn.add_argument("--user", default="termux")
    conn.add_argument("--key", default=None)

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("shot", parents=[conn])
    s.add_argument("--out", default=LOCAL_SHOT)
    s.add_argument("--crop", default="none",
                   help="none | game (left 51%%) | left:N | x,y,w,h")

    t = sub.add_parser("tap", parents=[conn])
    t.add_argument("x", type=int)
    t.add_argument("y", type=int)

    w = sub.add_parser("swipe", parents=[conn])
    w.add_argument("x1", type=int)
    w.add_argument("y1", type=int)
    w.add_argument("x2", type=int)
    w.add_argument("y2", type=int)
    w.add_argument("--ms", type=int, default=300)

    k = sub.add_parser("key", parents=[conn])
    k.add_argument("code")

    sub.add_parser("size", parents=[conn])

    a = p.parse_args()

    if a.cmd == "shot":
        home = remote_out(a, "echo $HOME").strip().splitlines()[-1]
        rpath = home + "/phoneshot.png"
        remote(a, "su -c 'screencap -p %s'" % rpath)
        scp_pull(a, rpath, a.out)
        crop_game(a.out, a.crop)
        print("[phone] screenshot -> %s (%d bytes)" % (a.out, os.path.getsize(a.out)))
    elif a.cmd == "tap":
        remote(a, "su -c 'input tap %d %d' && echo \"[phone] tap %d %d\"" % (a.x, a.y, a.x, a.y))
    elif a.cmd == "swipe":
        remote(a, "su -c 'input swipe %d %d %d %d %d' && echo \"[phone] swipe\"" %
               (a.x1, a.y1, a.x2, a.y2, a.ms))
    elif a.cmd == "key":
        remote(a, "su -c 'input keyevent %s' && echo \"[phone] key %s\"" % (a.code, a.code))
    elif a.cmd == "size":
        remote(a, "su -c 'wm size'")


if __name__ == "__main__":
    main()
