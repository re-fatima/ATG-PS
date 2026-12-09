#!/usr/bin/env bash
# Keep the phone's game client talking to the revival server in THIS sandbox,
# with both ends "here" and no public host involved.
#
# The phone runs pinggy (`ssh -R0:localhost:8022 tcp@free.pinggy.io`) and pastes
# back  tcp://<host>.run.pinggy-free.link:<port>.  We ssh INTO that endpoint and
# open `-R` so the PHONE listens on 127.0.0.1:<remote_port> and forwards every
# connection back to this sandbox's revival server (127.0.0.1:13103).
#
# Usage:
#   tools/open_game_tunnel.sh <pinggy-host> <pinggy-port> [remote-port]
#
#   pinggy-host/port   the host:port the phone printed from pinggy
#   remote-port        port to listen on the phone's loopback (default 13104)
#                      → tools/frida/atg_redirect.js TARGET_PORT must match
#
# Test: while it runs, on the phone (as root via the control-plane ssh) run
#   `echo hi | nc 127.0.0.1 13104`  and the revival server should log a connect.

set -u

HOST="${1:?usage: open_game_tunnel.sh <pinggy-host> <pinggy-port> [remote-port]}"
PORT="${2:?usage: open_game_tunnel.sh <pinggy-host> <pinggy-port> [remote-port]}"
REMOTE_PORT="${3:-13104}"
LOCAL_IP="${LOCAL_IP:-127.0.0.1}"
LOCAL_PORT="${LOCAL_PORT:-13103}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_ed25519}"
USER="${CTL_USER:-termux}"

if ! nc -z "$LOCAL_IP" "$LOCAL_PORT" >/dev/null 2>&1 \
   && ! (exec 3<>"/dev/tcp/$LOCAL_IP/$LOCAL_PORT") 2>/dev/null; then
    echo "WARN: revival server not reachable at $LOCAL_IP:$LOCAL_PORT — start it first" >&2
fi

echo "[tunnel] opening ssh -R ${REMOTE_PORT}:${LOCAL_IP}:${LOCAL_PORT} -> ${USER}@${HOST}:${PORT}"
ssh -N \
    -o StrictHostKeyChecking=accept-new \
    -o ServerAliveInterval=30 \
    -o ServerAliveCountMax=3 \
    -o ExitOnForwardFailure=yes \
    -i "$SSH_KEY" \
    -R "${REMOTE_PORT}:${LOCAL_IP}:${LOCAL_PORT}" \
    -p "$PORT" "${USER}@${HOST}"
echo "[tunnel] ssh exited (rc=$?)"