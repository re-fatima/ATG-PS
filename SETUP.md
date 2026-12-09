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

Then, from the sandbox:

```bash
# screenshot / tap / swipe (device control over SSH)
python3 tools/driver/phone.py --ctl-host <H> --ctl-port <P> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 shot --crop game

# spawn the game and redirect its gate/game sockets to the published server
python3 tools/driver/frida_drive.py --ctl-host <H> --ctl-port <P> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 --script tools/frida/atg_redirect.js \
    --pkg com.doodlemobile.vicecity --call "setTarget <IP> <PORT>" --call diag --follow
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
- Start of a session: ask "SSH or manual?" and "screenshots yes/no?" before
  touching the device (see `tools/README.md`).
