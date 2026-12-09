#!/usr/bin/env python3
"""relay_run.py — client for the outbound-poll relay: run a shell command on the
phone (Termux) and get its stdout/stderr/exit code back.

Usage:
  python3 tools/driver/relay_run.py 'whoami'
  python3 tools/driver/relay_run.py --push Scripts/mark.js --to mark.js
  python3 tools/driver/relay_run.py --check          # is the phone connected?

Requires relay_server.py to be running in this sandbox (it reads the key/base
from tools/relay/.key and .base).
"""

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RELAY_DIR = os.path.join(REPO_ROOT, "tools", "relay")
KEY_FILE = os.path.join(RELAY_DIR, ".key")
BASE_FILE = os.path.join(RELAY_DIR, ".base")


def load_config():
    if not (os.path.exists(KEY_FILE) and os.path.exists(BASE_FILE)):
        die("relay not configured — is relay_server.py running? (need %s, %s)"
            % (KEY_FILE, BASE_FILE))
    key = open(KEY_FILE).read().strip()
    base = open(BASE_FILE).read().strip()
    if not base:
        die("RELAY_BASE empty — restart relay with RELAY_BASE set")
    return key, base


def die(msg, code=2):
    sys.stderr.write("ERR: %s\n" % msg)
    sys.exit(code)


def _http(method, url, fields=None, timeout=120):
    data = None
    headers = {"User-Agent": "relay-driver"}
    if fields is not None:
        if method == "POST":
            data = urllib.parse.urlencode(fields).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif method == "GET":
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(fields)
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return json.dumps({"error": "http %d" % e.code, "body": e.read().decode("utf-8", "replace")[:500]})


def run_on_phone(cmd, timeout=120):
    key, base = load_config()
    body = _http("POST", "%s/queue?k=%s" % (base, key),
                 {"cmd": cmd, "sync": "1", "timeout_s": timeout}, timeout=timeout + 30)
    try:
        j = json.loads(body)
    except Exception:
        die("bad relay response: %s" % body[:400])
    if j.get("timeout"):
        return {"timed_out": True, "code": -1, "out": "", "err": "command timed out"}
    if not j.get("done"):
        die("relay error: %s" % body[:400])
    return {"code": int(j.get("code") or 0), "out": j.get("out", ""), "err": j.get("err", "")}


def check_phone():
    key, base = load_config()
    try:
        ok = _http("GET", "%s/health?k=%s" % (base, key), timeout=20)
    except Exception as e:
        die("relay not reachable: %s" % e)
    health = "ok" if ok == "ok" else ""
    # probe with a marker command to confirm a worker is actually polling
    marker = "relay-probe-%d" % int(time.time() * 1000)
    try:
        r = run_on_phone("echo %s && whoami && echo TERMUX_OK" % marker, timeout=20)
    except Exception as e:
        die("phone did not answer a probe (is remote_agent.sh running?): %s" % e)
    out = r.get("out", "")
    if marker in out:
        print("phone connected  |  whoami=%s  | %s" %
              (out.strip().splitlines()[1] if len(out.splitlines()) > 1 else "?", health))
        return True
    print("relay up, but no phone worker answered (health=%s)" % health)
    return False


def push(local_path, remote_path):
    if not os.path.exists(local_path):
        die("local file not found: %s" % local_path)
    data = base64.b64encode(open(local_path, "rb").read()).decode("ascii")
    size_mb = len(data) / 1024 / 1024
    if size_mb > 4:
        die("file too big for the relay (%d MB) — not supported yet" % size_mb)
    remote_dir = os.path.dirname(remote_path)
    mk = ("mkdir -p '%s'; " % remote_dir) if remote_dir else ""
    cmd = ("%sprintf '%%s' '%s' | base64 -d > '%s' && ls -l '%s'") % (
        mk, data, remote_path, remote_path)
    r = run_on_phone(cmd, timeout=120)
    if r.get("timed_out"):
        die("push timed out")
    return r


def main(argv):
    ap = argparse.ArgumentParser(prog="relay_run.py")
    sub = ap.add_mutually_exclusive_group(required=False)
    sub.add_argument("command", nargs="?", default=None, help="shell command to run on the phone")
    sub.add_argument("--push", metavar="LOCAL", help="push a local file to the phone")
    sub.add_argument("--check", action="store_true", help="verify phone is connected")
    ap.add_argument("--to", default=None, help="remote path/name for --push (default: filename)")
    args = ap.parse_args(argv)

    if args.check:
        return 0 if check_phone() else 1
    if args.push:
        remote = args.to or os.path.basename(args.push)
        r = push(args.push, remote)
    elif args.command:
        r = run_on_phone(args.command)
    else:
        ap.error("need a command, --push, or --check")

    if r.get("out"):
        sys.stdout.write(r["out"])
        if not r["out"].endswith("\n"):
            sys.stdout.write("\n")
    if r.get("err"):
        sys.stderr.write(r["err"].rstrip() + "\n")
    sys.stdout.flush()
    return 0 if (r.get("code") == 0 and not r.get("timed_out")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))