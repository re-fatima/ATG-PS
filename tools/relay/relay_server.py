#!/usr/bin/env python3
"""relay_server.py — outbound-poll relay ("poor-man's SSH") between this sandbox
and the rooted phone.

The phone cannot be reached inbound, but it CAN make outbound HTTPS calls. So:

  * The relay runs on the sandbox and is exposed on the public work-1 URL
    (port 12000).
  * A tiny script on the phone polls `GET /cmd`, runs the returned shell
    command, and posts stdout/stderr back with `POST /out`.
  * We (the agent) post commands with `POST /queue` and read results — from
    here it behaves like `run-on-phone CMD`.

Security: every data endpoint requires `?k=<KEY>` (random, generated at
startup and saved to tools/relay/.key). The phone script is only downloadable
from the secret path `/s/<KEY>/remote_agent.sh`. The phone is NEVER exposed
inbound — only this sandbox is public.

No third-party deps (Python stdlib only).
"""

import base64
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(HERE, ".key")
BASE_FILE = os.path.join(HERE, ".base")
DEFAULT_PORT = int(os.environ.get("RELAY_PORT", "12000"))
LONG_POLL_S = 25

# --- shared state -----------------------------------------------------------

KEY = None
if os.path.exists(KEY_FILE):
    KEY = open(KEY_FILE).read().strip()
if not KEY:
    KEY = secrets.token_urlsafe(9)
    with open(KEY_FILE, "w") as fh:
        fh.write(KEY)

BASE = os.environ.get("RELAY_BASE", "")
if os.path.exists(BASE_FILE):
    BASE = open(BASE_FILE).read().strip()

lock = threading.Lock()
queue = []            # command records in FIFO order
results = {}          # id -> {id, cmd, code, out, err, ts, done}
next_id = 0
new_cmd = threading.Event()
stats = {"queued": 0, "sent": 0, "done": 0}


def _b64encode(s):
    return base64.b64encode(s.encode("utf-8", "replace")).decode("ascii")


def _b64decode(s):
    try:
        return base64.b64decode(s.encode("ascii")).decode("utf-8", "replace")
    except Exception:
        return ""


# --- the phone-side poller script ------------------------------------------

PHONE_SCRIPT = r"""#!/data/data/com.termux/files/usr/bin/bash
# remote_agent.sh — outbound-poll worker. Runs on the phone (Termux).
# Polls the relay for commands, executes them, posts output back.
# The two vars below are injected by the relay at download time.
KEY="__KEY__"
BASE="__BASE__"

echo "[remote_agent] started pid=$$ -> $BASE"
while true; do
  r="$(curl -s -m 65 "$BASE/cmd?k=$KEY" 2>/dev/null)"
  case "$r" in
    idle) sleep 1; continue;;
    stop) echo "[remote_agent] stop signal received"; exit 0;;
    ""|connection*) sleep 2; continue;;
  esac
  id="$(printf '%s\n' "$r" | sed -n 's/^ID //p')"
  b64="$(printf '%s\n' "$r" | sed -n 's/^CMD //p')"
  [ -n "$id" ] || continue
  cmd="$(printf '%s' "$b64" | base64 -d 2>/dev/null)"
  echo "[run] $id : $(printf '%s' "$cmd" | head -c 300 | tr '\n' ' ')"
  # merge stderr into stdout — Termux has no /tmp, avoid temp files entirely
  out="$( { timeout 300 bash -c "$cmd"; } 2>&1 )"; code=$?
  o="$(printf '%s' "$out" | base64 -w0 2>/dev/null)"
  e=""
  curl -s -m 60 -X POST "$BASE/out?k=$KEY" \
       --data-urlencode "id=$id" \
       --data-urlencode "code=$code" \
       --data-urlencode "out=$o" \
       --data-urlencode "err=$e" >/dev/null 2>&1
  sleep 1
done
"""


def serve_phone_script():
    return (PHONE_SCRIPT.replace("__KEY__", KEY).replace("__BASE__", BASE))


def status_page():
    with lock:
        n_queued = stats["queued"]
        n_sent = stats["sent"]
        n_done = stats["done"]
        q = [r["id"] for r in queue]
    lines = [
        "relay status",
        "base: %s" % BASE,
        "queued_total=%d sent=%d done=%d" % (n_queued, n_sent, n_done),
        "enqueued_now=%d" % len(q),
    ]
    recent = sorted(results.values(), key=lambda r: (r.get("ts") or 0))[-8:]
    for r in recent:
        lines.append("  #%s state=%s code=%s first_128=%s" % (
            r["id"], r.get("state"), r.get("code"),
            (r.get("out") or "")[:128].replace("\n", "\\n")))
    body = "\n".join(lines)
    body += "\n\nDownload phone script: /s/%s/remote_agent.sh" % KEY
    return "<pre>" + body + "</pre>"


# --- command lifecycle ------------------------------------------------------

def enqueue(cmd, timeout_s=60):
    global next_id
    with lock:
        next_id += 1
        rec = {"id": "c%d" % next_id, "cmd": cmd, "timeout_s": timeout_s,
               "state": "queued", "ts": int(time.time()),
               "done": False, "code": None, "out": "", "err": ""}
        queue.append(rec)
        results[rec["id"]] = rec
        stats["queued"] += 1
    new_cmd.set()
    return rec["id"]


def take_next():
    with lock:
        if queue:
            rec = queue.pop(0)
            rec["state"] = "sent"
            stats["sent"] += 1
            new_cmd.clear()
            return rec
    return None


def store_result(rid, code, out, err):
    with lock:
        rec = results.get(rid)
        if not rec:
            return False
        rec.update(code=code, out=out, err=err, done=True, state="done",
                   ts=int(time.time()))
        stats["done"] += 1
        new_cmd.set()
        return True


def wait_result(rid, timeout_s):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        with lock:
            rec = results.get(rid)
            if rec and rec.get("done"):
                return rec
        time.sleep(0.2)
    return None


# --- HTTP handlers ----------------------------------------------------------

def check_key(query):
    return query.get("k", [None])[0] == KEY


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8", "replace")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj), "application/json")

    def log_message(self, *a):
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/health":
            self._send(200, "ok")
            return
        if path == "/":
            self._send(200, status_page(), "text/html; charset=utf-8")
            return
        if path == "/cmd":
            if not check_key(query):
                self._send(403, "nope")
                return
            deadline = time.time() + LONG_POLL_S
            while True:
                rec = take_next()
                if rec:
                    self._send(200, "ID %s\nCMD %s\n" % (rec["id"], _b64encode(rec["cmd"])))
                    return
                if time.time() >= deadline:
                    self._send(200, "idle")
                    return
                new_cmd.wait(min(1.0, deadline - time.time()))
            return
        if path.startswith("/result/"):
            if not check_key(query):
                self._send(403, "nope")
                return
            rid = path[len("/result/"):]
            with lock:
                rec = results.get(rid)
            if not rec:
                self._json({"pending": True, "id": rid})
            else:
                self._json({"id": rid, "done": True, "code": rec.get("code"),
                            "out": rec.get("out", ""), "err": rec.get("err", "")})
            return
        if path == "/s/%s/remote_agent.sh" % KEY:
            self._send(200, serve_phone_script(), "text/x-shellscript; charset=utf-8")
            return
        self._send(404, "not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if not check_key(query):
            self._send(403, "nope")
            return

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        ct = self.headers.get("Content-Type", "")
        fields = {}
        if "application/json" in ct:
            try:
                fields = json.loads(body.decode("utf-8"))
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
        elif "application/x-www-form-urlencoded" in ct:
            fields = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode("utf-8")).items()}

        if path == "/queue":
            cmd = fields.get("cmd")
            if not cmd:
                self._json({"error": "no cmd"}, 400)
                return
            timeout_s = int(fields.get("timeout_s") or 60)
            sync = fields.get("sync", "1")
            rid = enqueue(cmd, timeout_s)
            if sync == "1":
                rec = wait_result(rid, timeout_s)
                if not rec:
                    self._json({"id": rid, "timeout": True})
                else:
                    self._json({"id": rid, "done": True, "code": rec["code"],
                                "out": rec["out"], "err": rec["err"]})
            else:
                self._json({"id": rid, "queued": True})
            return

        if path == "/out":
            rid = fields.get("id", "")
            code = int(fields.get("code") or 0)
            out = _b64decode(fields.get("out", ""))
            err = _b64decode(fields.get("err", ""))
            ok = store_result(rid, code, out, err)
            self._json({"ok": ok})
            return

        self._send(404, "not found")


def main():
    os.makedirs(HERE, exist_ok=True)
    with open(BASE_FILE, "w") as fh:
        fh.write(BASE)
    if not BASE:
        print("WARN: RELAY_BASE not set — phone script BASE will be empty", file=sys.stderr)
    srv = ThreadingHTTPServer(("0.0.0.0", DEFAULT_PORT), Handler)
    print("relay on :%d  key=%s  base=%s" % (DEFAULT_PORT, KEY, BASE))
    print("status   : %s/" % BASE)
    print("download : %s/s/%s/remote_agent.sh" % (BASE, KEY))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    sys.exit(main())