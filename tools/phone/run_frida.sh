#!/data/data/com.termux/files/usr/bin/bash
# tools/phone/run_frida.sh — (re)start frida-server as root, bound for remote use.
#
# Run on the phone from Termux. Idempotent: kills any old instance first.
# Everything is overridable via environment so the driver can pass FRIDA_BIN/PORT/BIND.
#
#   FRIDA_BIN   path to frida-server binary          (default ~/frida-server)
#   PORT        TCP port to listen on                (default 27042)
#   BIND        address to bind                       (default 127.0.0.1)
#
#   BIND=127.0.0.1 (default) → reach only via ssh -L (recommended).
#   BIND=0.0.0.0             → public on your LAN/WAN. ONLY for a private/firewalled
#                             environment. frida-server = root code exec; do NOT
#                             expose it on the internet.
set -u

FRIDA_BIN="${FRIDA_BIN:-$HOME/frida-server}"
PORT="${PORT:-27042}"
BIND="${BIND:-127.0.0.1}"

if [ ! -x "$FRIDA_BIN" ]; then
  echo "ERR: frida-server not found or not executable: $FRIDA_BIN"
  exit 1
fi

echo "[run_frida] binary : $FRIDA_BIN"
echo "[run_frida] bind   : $BIND:$PORT"

# Root sanity check (Magisk su: must use `-c` to run a command non-interactively;
# plain `su 0 id` hangs without a TTY).
if ! su -c true 2>/dev/null; then
  echo "ERR: root not available (su failed) — grant root in Magisk or fix su."
  exit 1
fi

# Stop any previous instance (pkill -x = exact process-name match; NEVER
# pkill -f here — that matches this script's own command line and self-kills).
echo "[run_frida] stopping previous instance..."
su -c 'killall frida-server 2>/dev/null; pkill -x frida-server 2>/dev/null; true'
sleep 1

# Start fresh under root, detached.
echo "[run_frida] starting..."
su -c "nohup '$FRIDA_BIN' -l $BIND:$PORT >/dev/null 2>&1 &"
sleep 1

# Verify it is listening (hex port in /proc/net/tcp).
HEXPORT=$(printf '%04X' "$PORT")
if su -c "grep -q ':$HEXPORT ' /proc/net/tcp /proc/net/tcp6 2>/dev/null"; then
  echo "[run_frida] OK — frida-server listening on $BIND:$PORT"
else
  echo "[run_frida] WARN — could not confirm listening port; process list:"
fi
su -c 'ps -A 2>/dev/null | grep -i frida' || true