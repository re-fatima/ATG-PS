#!/usr/bin/env bash
# Publish the revival server (this sandbox, 127.0.0.1:13103) to a real public
# TCP endpoint via a pinggy tunnel, so the phone's game can reach it directly
# over the internet while the server process + console stay in the sandbox.
#
# Usage:
#   tools/publish_server.sh [local-port]        # default 13103
#
# Prints the public endpoint (tcp://host:port) and its resolved IPv4. Point
# tools/frida/atg_redirect.js at that IP/port (default TARGET_IP/TARGET_PORT,
# or the setTarget rpc). Pinggy free tunnels expire after 60 minutes.
set -u

LOCAL_PORT="${1:-13103}"
LOG="${LOG:-/tmp/pinggy_server.log}"

echo "[publish] exposing 127.0.0.1:${LOCAL_PORT} via pinggy tcp ..."
ssh -p 443 -o StrictHostKeyChecking=no -o ServerAliveInterval=30 \
    -o ExitOnForwardFailure=yes \
    -R0:localhost:${LOCAL_PORT} tcp@free.pinggy.io >"$LOG" 2>&1 &
PID=$!
echo "$PID" > /tmp/pinggy_server.pid

for _ in $(seq 1 20); do
    sleep 1
    URL=$(sed 's/\r//g' "$LOG" | grep -oE 'tcp://[^ ]+' | head -1)
    [ -n "$URL" ] && break
done

if [ -z "${URL:-}" ]; then
    echo "[publish] ERROR: no tcp:// url yet — see $LOG" >&2
    sed 's/\r//g' "$LOG" | tail -10 >&2
    exit 1
fi

HOSTPORT="${URL#tcp://}"
HOST="${HOSTPORT%%:*}"
PORT="${HOSTPORT##*:}"
IP=$(getent hosts "$HOST" | awk '{print $1}' | head -1)

echo "[publish] endpoint : $URL"
echo "[publish] host     : $HOST"
echo "[publish] ip       : ${IP:-<unresolved>}"
echo "[publish] port     : $PORT"
echo "[publish] pid      : $PID   (log: $LOG)"
echo "[publish] set frida target: setTarget ${IP:-$HOST} $PORT"