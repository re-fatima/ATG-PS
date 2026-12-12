#!/usr/bin/env bash
# Publish the revival server (this sandbox, 127.0.0.1:13103) to a real public
# TCP endpoint via a pinggy tunnel, so the phone's game can reach it directly
# over the internet while the server process + console stay in the sandbox.
#
# Usage:
#   tools/publish_server.sh [local-port]        # default 13103
#
# Prints the public endpoint (tcp://host:port) and its resolved IPv4, then
# PATCHES tools/frida/atg_redirect.js TARGET_IP/TARGET_PORT so a re-push to the
# phone always points at the current tunnel. Pinggy free tunnels expire after
# 60 minutes — re-run this script when they do.
#
# Why the ingress retry: free.pinggy.io round-robins its load-balancer IPs and
# a resolved IP is often DEAD (SYN dropped). The phone connecting to such an
# IP hangs the client on the boot/update screen forever, so this script probes
# the candidate ingress IPs (resolved + known-good fallbacks) directly and
# keeps the first one that actually grants a tunnel.
set -u

LOCAL_PORT="${1:-13103}"
LOG="${LOG:-/tmp/pinggy_server.log}"
REDIRECT="${REDIRECT:-$PWD/tools/frida/atg_redirect.js}"

# candidate pinggy ingress IPs: the DNS answer first (it changes), then the
# ingress IPs this project has observed working.
CANDIDATES=()
DNS_IPS=$(getent hosts free.pinggy.io | awk '{print $1}' | sort -u)
for ip in $DNS_IPS; do CANDIDATES+=("$ip"); done
for ip in 104.128.228.141 91.236.230.6 45.33.62.68; do
    case " ${CANDIDATES[*]} " in *" $ip "*) ;; *) CANDIDATES+=("$ip") ;; esac
done

SSH_OPTS=(-p 443 -T -o StrictHostKeyChecking=no -o ConnectTimeout=12 \
    -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes)

URL=""
PID=""
for IP in "${CANDIDATES[@]}"; do
    if ! timeout 5 bash -c "cat < /dev/null > /dev/tcp/$IP/443" 2>/dev/null; then
        echo "[publish]   ingress $IP unreachable on 443 — skipping"
        continue
    fi
    echo "[publish] trying ingress $IP ..."
    ssh "${SSH_OPTS[@]}" -R0:localhost:${LOCAL_PORT} tcp@$IP >"$LOG" 2>&1 &
    PID=$!
    echo "$PID" > /tmp/pinggy_server.pid
    for _ in $(seq 1 15); do
        sleep 1
        URL=$(sed 's/\r//g' "$LOG" | grep -oE 'tcp://[^ ]+' | head -1)
        [ -n "$URL" ] && break
    done
    if [ -n "$URL" ]; then
        break
    fi
    echo "[publish]   ingress $IP did not yield a tunnel; retrying another ..."
    kill "$PID" 2>/dev/null
    sleep 1
done

if [ -z "${URL:-}" ]; then
    echo "[publish] ERROR: no tcp:// url from any ingress — see $LOG" >&2
    sed 's/\r//g' "$LOG" | tail -10 >&2
    exit 1
fi

HOSTPORT="${URL#tcp://}"
HOST="${HOSTPORT%%:*}"
PORT="${HOSTPORT##*:}"
IP=$(getent hosts "$HOST" | awk '{print $1}' | head -1)
[ -n "$IP" ] || IP="${HOST%%:*}"
FINAL_IP="${IP:-$HOST}"

# Patch the frida redirect so re-pushing the script targets the live tunnel.
if [ -f "$REDIRECT" ]; then
    sed -i "s/^var TARGET_IP = .*/var TARGET_IP = '$FINAL_IP';   \/\/ pinggy ingress -> this sandbox:13103/; s/^var TARGET_PORT = .*/var TARGET_PORT = $PORT;/" "$REDIRECT"
    echo "[publish] patched $REDIRECT -> ${FINAL_IP}:${PORT}"
fi

echo "[publish] endpoint : $URL"
echo "[publish] host     : $HOST"
echo "[publish] ip       : $FINAL_IP"
echo "[publish] port     : $PORT"
echo "[publish] pid      : $PID   (log: $LOG)"
echo "[publish] push to phone: tools/driver/frida_drive.py ... / tools/frida/atg_redirect.js"
echo "[publish] set frida target: setTarget ${FINAL_IP} $PORT"