# SETUP — new agent quickstart

Everything needed to (a) run the revival server and (b) drive the user's rooted
Android device that runs the v1.19 client. Full protocol/RE notes are in
[`AGENTS.md`](AGENTS.md); device tooling detail is in
[`tools/README.md`](tools/README.md).

## 0. One-time sandbox deps

```bash
pip install -r requirements.txt 2>/dev/null || true   # none required for the server core
python3 -c "import server.main"                       # sanity: imports cleanly
```

The server is pure Python 3 (stdlib + optional `UnityPy` for asset work).

## 1. Run the server (in this sandbox)

```bash
python3 -m server.main
# single-port: gate + game on 0.0.0.0:13103 (env ATG_PORT)
# SQLite DB auto-created at ./atg_server.db on first run (gitignored)
# background:
nohup python3 -m server.main > /tmp/atg_server.log 2>&1 &
```

`server/config.py` holds `SINGLE_PORT_NUM=13103`, `ADVERTISE_IP`/`ADVERTISE_PORT`
(the hop the gate advertises back to the client) and `ATG_DATA_VERSION` (235).

## 2. Publish the server to a real public endpoint

The phone must reach the server over the public internet (never phone loopback):

```bash
tools/publish_server.sh 13103
# prints:  tcp://<host>.run.pinggy-free.link:<port>   and its resolved IPv4
# pinggy free tunnels expire ~60 min — re-run and update the redirect target
```

Alternatively use a fixed public IP: set `ATG_ADVERTISE_IP=<public-ip>` when
starting the server and point the Frida redirect at that IP:port.

## 3. Connect to the phone (ask the user first)

The phone runs Termux + `sshd` (8022) behind a pinggy TCP tunnel. Ask the user to
run, in Termux on the phone, and paste back the printed `host:port`:

```bash
ssh -p 443 -o StrictHostKeyChecking=no -o ServerAliveInterval=30 \
    -R0:localhost:8022 tcp@free.pinggy.io
# prints: tcp://<host>.run.pinggy-free.link:<port>   ← give this to the agent
```

### This user's device (latest session values)

_Tunnels rotate every session; the host/port below are only the most recent.
Ask the user for the current `tcp://host:port` (they paste it from pinggy)._

| piece | value |
|-----|-------|
| control-plane ssh | `ssh -i ~/.ssh/id_ed25519 -p <PORT> termux@<host>.run.pinggy-free.link` |
| example (last seen) | `tcp://snfhg-45-108-84-94.run.pinggy-free.link:45731` |
| ssh user / key | `termux` / `~/.ssh/id_ed25519` (both `termux` and the `u0_a*` uid user work) |
| root | `su -c '<cmd>'` (Magisk; never plain `su 0`) |
| frida-server | `~/frida-server` on the phone (32-bit `frida-server-arm`), started by `tools/phone/run_frida.sh` |
| game package | `com.doodlemobile.vicecity` |

Quick connectivity check (must return in <5s):

```bash
timeout 5 ssh -o ConnectTimeout=3 -o BatchMode=yes -i ~/.ssh/id_ed25519 \
    -p <PORT> termux@<host>.run.pinggy-free.link 'echo SSH_OK'
```

### Where the device tooling lives (`tools/`)

| file | purpose |
|------|---------|
| `driver/frida_drive.py` | **frida driver**: SSH → phone frida-server → inject + RPC + follow. Flags: `--ctl-host/--ctl-port/--ctl-user/--ssh-key`, `--script`, `--pkg/--attach-name`, `--call setTarget IP PORT`, `--call redirect true`, `--follow`. NOTE `--call` = separate tokens (never quote "func args" together) |
| `frida/atg_redirect.js` | the injected hook (`getaddrinfo`/`connect`) that redirects gate+game sockets to the published server |
| `driver/phone.py` | screenshot / tap / swipe / key over SSH (`shot --crop game`) |
| `driver/relay_run.py` | fallback outbound-poll channel (only if inbound pinggy is unavailable) |
| `phone/run_frida.sh` | (re)start `frida-server` as root on the phone |
| `publish_server.sh` | expose sandbox `127.0.0.1:13103` to a public pinggy `tcp://` endpoint |
| `open_game_tunnel.sh` | fallback `ssh -R` so the phone reaches the sandbox via loopback |

Then, from the sandbox:

```bash
# screenshot / tap / swipe (device control over SSH)
python3 tools/driver/phone.py --ctl-host <H> --ctl-port <P> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 shot --crop game

# spawn the game and redirect its gate/game sockets to the published server
# NOTE: --call takes SEPARATE tokens (never quote "func args" together)
python3 tools/driver/frida_drive.py --ctl-host <H> --ctl-port <P> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 --script tools/frida/atg_redirect.js \
    --pkg com.doodlemobile.vicecity --call setTarget <IP> <PORT> --call diag --follow
```

### One-shot device test (republish + restart + redirect)

```bash
# 1. (re)start the revival server in the background
nohup python3 -m server.main > /tmp/atg_server.log 2>&1 &
# 2. publish 13103 to the public pinggy endpoint, read printed IP/PORT
tools/publish_server.sh 13103
# 3. force-stop the game over ssh (root)
timeout 40 ssh -i ~/.ssh/id_ed25519 -p <PORT> u0_a217@<host>.run.pinggy-free.link \
    'export PATH=$PATH:/system/bin:/system/xbin; su -c "am force-stop com.doodlemobile.vicecity"; echo stopped'
# 4. inject the redirect (long-running → background, monitor /tmp/atg_drive.log)
#    NOTE: --call takes SEPARATE tokens (never quote "func args" together)
nohup python3 tools/driver/frida_drive.py --ctl-host <H> --ctl-port <P> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 --script tools/frida/atg_redirect.js \
    --pkg com.doodlemobile.vicecity --call setTarget <IP> <PORT> \
    --call redirect true --follow --follow-ms 1800000 --no-manage \
    > /tmp/atg_drive.log 2>&1 &
```

Ask the user before starting frida/ssh/screenshots.

## 4. Install the client APK (only if the device needs it)

```bash
research/apk/AutoTheftGangsters_v1.19_com.doodlemobile.vicecity.apk
# adb install -r <apk>   or   su -c "pm install -r /sdcard/<apk>"
```

## Client facts (short)

- Package `com.doodlemobile.vicecity`, Unity 4.7 / Mono, 32-bit armeabi-v7a.
- Login gate `gangsterlogin.galaxyaura.com:9777` (NXDOMAIN) → game hop `:9555`.
  Both are redirected by `tools/frida/atg_redirect.js`.
- Frida must be the **32-bit** `frida-server-arm`, launched with `su -c`.

## House rules

- **No secrets in the repo**: no DBs (`*.db`), no tokens, no pulled RES bundles
  (`assets/` is gitignored). Runtime state stays local.
- **≤5s per command**: every command/test invocation MUST finish within ~5
  seconds. Use `timeout 5 <cmd>`; never run the full pytest suite as one
  blocking step (it exceeds far beyond 5s and some e2e tests hang). Instead
  run targeted per-test commands that return quickly (`pytest path::test_name
  -q -p no:cacheprovider`). Long-lived processes (server, pinggy tunnels,
  `frida_drive --follow`, asset server) are STARTED in the background with
  `nohup ... > /tmp/x.log 2>&1 &` and their logs are checked with `tail`.
- Start of a session: ask "SSH or manual?" and "screenshots yes/no?" before
  touching the device (see `tools/README.md`).
