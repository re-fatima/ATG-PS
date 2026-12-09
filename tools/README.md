# Device tooling for Auto Theft Gangsters v1.19

Control-plane helpers to drive the **rooted Android phone** that runs the
installed v1.19 APK (`com.doodlemobile.vicecity`), adapted from the
NullsBrawl-RE control plane (`github.com/ilynl7/NullsBrawl-RE/tools`).

## What the tools do

```
┌──────────────┐  ssh (or HTTP relay)    ┌──────────────────────────┐
│ this sandbox │ ───────────────────────▶ │ Termux sshd (port 8022)  │
│ frida_drive.py│  ┌───────────────────┐ │   └ su 0 (root)           │
│ phone.py     │  │ ssh -L tunnel      │ │   └ frida-server          │
│              │ ◀┘ 127.0.0.1:27042    │ └──────────┬───────────────┘
└──────┬───────┘        script streams │            ▼
       │   tools/frida/*.js            │  game process (com.doodlemobile.vicecity)
       └────────── over the wire ─────▶│
```

The script **never lives on the phone**: `frida_drive.py` reads the repo `.js`
and streams it into the session over the SSH tunnel. `phone.py` sees/touches
the screen over the same tunnel.

## Connection options

### A. SSH via pinggy (recommended, full frida drive)

Have the user run this in Termux on the phone and paste back the printed
`host:port`:

```bash
ssh -p 443 -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R0:localhost:8022 tcp@free.pinggy.io
# prints:  tcp://<host>.run.pinggy-free.link:<port>   ← paste this to the agent
```

Then drive the game:

```bash
python3 tools/driver/frida_drive.py \
    --ctl-host <host> --ctl-port <port> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 \
    --script tools/frida/atg_redirect.js --attach-name vicecity \
    --call redirect true --call diag --wait-ms 5000
```

### B. HTTP relay (outbound-poll, work-1 host on port 12000)

When the phone cannot be reached inbound, run the relay here so it is public on
the work-1 URL, and have the phone poll it (see
`tools/relay/relay_server.py` + `tools/driver/relay_run.py`).

## Redirecting the game to the revival server

The client hardcodes `gangsterlogin.galaxyaura.com:9777` as its login gate.
`tools/frida/atg_redirect.js` hooks `getaddrinfo` (so the dead domains resolve)
and `connect` (so any IPv4 connect for the old login/game ports or to our
server addresses lands on the target).

The server runs **in this sandbox** (`python3 -m server.main`, `0.0.0.0:13103`)
so the console and logs are local. To make it reachable from the phone, publish
it to a real public TCP endpoint with a pinggy tunnel, then point the client at
that endpoint. The redirect target is a real public IP:port — never phone
loopback:

```bash
# 1. run the server here (console/logs stay in the sandbox)
python3 -m server.main

# 2. publish 13103 to the internet, note the printed ip:port
tools/publish_server.sh 13103
#   [publish] endpoint : tcp://xxxx-...run.pinggy-free.link:PORT
#   [publish] ip       : 91.236.230.6   [publish] port : 36537

# 3. point the frida script at that public ip:port (defaults in the script, or)
#    set it per-session:
python3 tools/driver/frida_drive.py \
    --ctl-host <phone-pinggy-host> --ctl-port <phone-pinggy-port> --ctl-user termux \
    --ssh-key ~/.ssh/id_ed25519 \
    --script tools/frida/atg_redirect.js --attach-name "auto theft" \
    --call setTarget 91.236.230.6 36537 --call diag --follow --follow-ms 900000
```

**`--call` takes separate tokens**: `--call <func> [args...]` (e.g.
`--call setTarget 1.2.3.4 5678 --call redirect true`). Do NOT quote the whole
"func arg" string — `--call "setTarget 1.2.3.4 5678"` makes the whole string
the function name and it fails with "unable to find method".

The client → `91.236.230.6:36537` → pinggy → sandbox `127.0.0.1:13103`.

RPC exports:

| RPC | purpose |
|-----|---------|
| `redirect(on)` | toggle redirection |
| `setTarget(ip, port)` | change target server (e.g. `--call setTarget 91.236.230.6 36537`) |
| `diag()` | `{enabled, targetIp, targetPort, hits, last}` |
| `stats()` | counter info |

The **game hop** the gate advertises (`server/config.py ADVERTISE_IP`, default
`78.154.103.21`) is re-routed: the connect hook rewrites any connect to a
`SELF_HOST` address (default `78.154.103.21`, `127.0.0.1`) to the published
target too, so the second connection also lands on the sandbox server. Keep
`SELF_HOSTS` in sync with `ADVERTISE_IP`.

Fallback when inbound publishing is unavailable: `tools/open_game_tunnel.sh
<pinggy-host> <port>` opens `ssh -R 13104:127.0.0.1:13103`, i.e. the phone's
`127.0.0.1:13104` forwards into the sandbox — use it only if you cannot publish
outbound.

## Session start (ask the user first)

1. **Manual testing or SSH testing?** — SSH: user runs the pinggy command above
   and pastes `host:port`. Manual: the user runs the script in Termux by hand.
2. **Should I take screenshots?** — Yes → `phone.py shot --crop game`;
   No → skip (faster, pure packet work).

Do not start frida-server / ssh / screenshots before both are answered.

## One-time phone setup (Termux)

```bash
pkg install openssh       # sshd
ssh-keygen -t ed25519 -N '' -f ~/.ssh/id_ed25519
echo "exit-on-idle 0" >> ~/.ssh/sshd_config
sshd                     # port 8022
# put this sandbox's public key (~/.ssh/id_ed25519.pub) into:
#   mkdir -p ~/.ssh && nano ~/.ssh/authorized_keys
```

frida-server binary at `~/frida-server` (current on-device path).

## Files

- `frida/atg_redirect.js` — server redirect + diag hook for the game
- `driver/frida_drive.py` — SSH → frida-server → load script → call RPCs
- `driver/phone.py` — screenshot / tap / swipe / key over SSH
- `driver/relay_run.py` + `relay/` — outbound-poll "poor-man's SSH" channel