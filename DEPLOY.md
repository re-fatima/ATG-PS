# DEPLOY — publishing Auto Theft Gangsters v1.19 on a host

A complete guide to taking this repo live: how the game works, how to point a
modified APK at your server, how to serve the assets, and how to run it on a VPS.

---

## 1. How the game actually works (why you need two servers)

The v1.19 APK is a **thin client** (~27 MB):

- It ships the game **code** (`assets/bin/Data/Managed/Assembly-CSharp.dll` etc.)
  and only a handful of built-in bundles (`assets/Bundle/{Animation,Data,Effect,
  Items,Model,Sound}` — 148 files).
- **Every map scene, model, texture and the event packs (Xmas, LuckySpin) are
  downloaded at runtime** from an asset CDN that is now dead.

So a working revival needs **two things running**:

| Service | What it does | Port |
|---|---|---|
| **Game server** (`server/`) | The sproto backend: login gate + game (visitor/verify/login, character list/create/pick, world, AOI, movement, skills, guild, economy, missions, mail, PvP, activities, asset‑download handshake). Single TCP listener. | `13103` |
| **Asset server** (`tools/assets/serve_assets.py`) | Serves the `RES_235/…` bundles so the client's "downloading resources" step succeeds (this is the "download packet" / Get‑Luxury‑Reward flow). | `8080` (any) |

The client is hardcoded to two dead endpoints:

- **Gate** `gangsterlogin.galaxyaura.com:9777` (`PlayerData.LoginIP`,
  also set in `MenuSceneController`).
- **Asset base** `http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4`
  (`FileUpdateHelper.mServerUrl`).

After the gate login, the client uses whatever **game server** the gate
advertises — that part **we control server‑side** (`ATG_ADVERTISE_IP`), so only
the *gate* and the *asset URL* need patching.

---

## 2. Redirect the client to your server

### Option A — modified APK, no root (what you ship publicly)

Patch the three hardcoded strings in `assets/bin/Data/Managed/Assembly-CSharp.dll`
(they are UTF‑16 in the .NET `#US` heap):

| Constant | Original | Length |
|---|---|---|
| `PlayerData.LoginIP` (and `MenuSceneController`) | `gangsterlogin.galaxyaura.com` | 28 |
| `PlayerData.LoginIpClassic` | `gangsterlogin2.galaxyaura.com` | 29 |
| `FileUpdateHelper.mServerUrl` | `http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4` | 49 |

Use the included tool:

```bash
python3 tools/patch/patch_dll.py <apk>/assets/bin/Data/Managed/Assembly-CSharp.dll --list
python3 tools/patch/patch_dll.py <apk>/assets/bin/Data/Managed/Assembly-CSharp.dll \
  --set gangsterlogin.galaxyaura.com=atg-gate-public-server.com \
  --set gangsterlogin2.galaxyaura.com=atg-gate-public-server2.com \
  --set http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4=http://atg.example.com/MMO_UNITY4
```

**The length rule (important).** .NET strings are length‑prefixed, so a byte
swap only works if the replacement has the **exact same character count**. The
tool enforces it. Two ways to satisfy it:

1. **Pick a hostname of the right length** and give it a DNS `A`/`CNAME` record
   to your server. For the gate that's a **28‑character** name (e.g.
   `atg-revival-gateway-01.example.com` — pad the subdomain until it's 28). For
   the asset base keep the `http://…/MMO_UNITY4` shape and make the whole string
   **49 characters**.
2. **Rebuild the assembly** with `dnlib`/`Mono.Cecil` (allows any length). Only
   needed if you can't control a matching‑length name.

Then repack and **re‑sign** (Android rejects a modified APK):

```bash
cd <apk-dir>
zip -r ../game-patched.apk .          # repack (or use apktool)
zipalign -f -p 4 ../game-patched.apk ../game-aligned.apk
apksigner sign --ks my.keystore --out game-release.apk ../game-aligned.apk
```

`apksigner`/`zipalign` come from the Android SDK build‑tools. Any keystore works
for sideloading.

### Option B — root + Frida (dev only, current flow)

Leave the APK stock and use `tools/frida/atg_redirect.js` to rewrite the sockets
at runtime (see `tools/README.md`). Requires a rooted device + 32‑bit
`frida-server`. Great for development, not for a public release.

---

## 3. Serve the assets

The asset server already speaks the client's protocol:

```bash
python3 tools/assets/serve_assets.py --root assets/RES_235 --port 8080
```

It serves exactly what `FileUpdateHelper` asks for:

```
GET /MMO_UNITY4/RES_235/UpdateFileList_1.info   # manifest: key,MD5HEX,size (generated on the fly)
GET /MMO_UNITY4/RES_235/<key>                   # one file per manifest line
```

`assets/RES_235/` (committed in this repo, ~91 MB) holds `Bundle/`, `Xmas/` and
`LuckySpin/`. If you patch `mServerUrl` to `http://host/MMO_UNITY4`, serve this
server on `host:80` (or put nginx in front). The server already sends
`dataVersionCode = 235` so the client requests `RES_235`.

> If you'd rather serve the files from nginx/any static server, generate the
> manifest once with `python3 tools/assets/serve_assets.py --root assets/RES_235
> --write-manifest` and host the whole `RES_235/` tree at `/MMO_UNITY4/RES_235/`.

---

## 4. Run the game server on a VPS

```bash
git clone https://github.com/ilynl7/Auto-Theft-Gangsters.git
cd Auto-Theft-Gangsters

# The gate must advertise YOUR public address for the game hop:
export ATG_ADVERTISE_IP=<your.public.ip>
export ATG_PORT=13103
python3 -m server.main          # or: nohup python3 -m server.main > server.log 2>&1 &
```

`server/config.py` knobs: `SINGLE_PORT_NUM`, `ADVERTISE_IP`/`ADVERTISE_PORT`,
`ATG_DATA_VERSION` (235). The SQLite DB (`atg_server.db`) is created on first
run (gitignored).

### systemd (recommended)

`/etc/systemd/system/atg-server.service`:

```ini
[Unit]
Description=Auto Theft Gangsters revival server
After=network.target

[Service]
WorkingDirectory=/opt/Auto-Theft-Gangsters
Environment=ATG_ADVERTISE_IP=YOUR.PUBLIC.IP
Environment=ATG_PORT=13103
ExecStart=/usr/bin/python3 -m server.main
Restart=always

[Install]
WantedBy=multi-user.target
```

Same pattern for the asset server (`ExecStart=/usr/bin/python3
tools/assets/serve_assets.py --root assets/RES_235 --port 8080`).

### Firewall / DNS

- Open TCP **13103** (game) and the asset port (**80/8080**).
- DNS: point your 28‑char gate name at the VPS, and your asset host at the VPS.
- TLS is optional — the client uses plain HTTP for assets and raw TCP for the
  gate.

---

## 5. Patching the Christmas logo + menu banner (textures)

Your art (added in commit `6c32b55`):

- `ATG Private_ Gritty Christmas Crew Logo.webp` — 1254×1254 (the logo)
- `ATG Private_ A Neon Christmas Heist.webp` — 1672×941 (the menu banner)

The in‑game login screen shows the banner as a `UITexture` (`LoginRootLogic.BottomPic`)
and the logo as a sprite/`UITexture` in the **login scene** (serialized in
`assets/bin/Data`). To swap them you replace the `Texture2D` by name with your
image (UnityPy), keeping the **same dimensions** so the UI layout is unchanged:

```bash
# 1. find the texture name(s) inside the extracted APK
python3 tools/patch/patch_texture.py --apk game.apk --list --filter logo,banner,bottom,login,title
# 2. replace by name (image is resized to the original WxH automatically)
python3 tools/patch/patch_texture.py --apk game.apk \
    --set BottomPic=ATG Private_ A Neon Christmas Heist.webp \
    --set <LogoTextureName>=ATG Private_ Gritty Christmas Crew Logo.webp \
    --out game-christmas.apk
```

Then `zipalign` + `apksigner` as in §2. (Replacing a texture also requires a
re‑sign — same pipeline as the DLL patch.)

> Note: the login/menu textures live in the **login scene's** serialized asset
> inside `bin/Data`; `--list` scans them all and prints names + sizes so you can
> pick the exact ones. The launcher icon is `ICON_2` (1024²) if you also want to
> replace the app icon.

---

## 6. What the player experiences

1. Install the patched, signed APK.
2. Launch → client resolves your gate name → connects to **your** game server.
3. Visitor login → character list → create/pick (server spawns them at level 80
   with gear/skills/power).
4. World entry → the client downloads `RES_235` bundles from **your** asset
   server ("downloading resources" → "Download complete" → claim reward).
5. In‑world: Bag/Chara/Gang/Vehicle/Ranking unlock after `start_enter_game`.

---

## 7. Release checklist

- [ ] Gate name is exactly **28 chars**, asset base exactly **49 chars** (or rebuild the DLL).
- [ ] DLL strings patched, APK re‑zipaligned and **re‑signed**.
- [ ] `ATG_ADVERTISE_IP` = your public IP; game port 13103 reachable.
- [ ] Asset server reachable at `<asset host>/MMO_UNITY4/RES_235/UpdateFileList_1.info`.
- [ ] `assets/RES_235/` present on the host (it's in the repo).
- [ ] Test login → create char (lv80) → world → download complete.
- [ ] (Optional) Christmas textures swapped + re‑signed.

---

## 8. Quick reference

| Thing | Value |
|---|---|
| Game server port | `13103` (single TCP) |
| Asset URL prefix | `/MMO_UNITY4/RES_235/` |
| Data version | `235` |
| Gate host (patch target) | 28‑char domain → your VPS |
| Asset host (patch target) | `http://<host>/MMO_UNITY4` (49 chars) |
| Packages / deps | Python 3.8+ (stdlib only for server) |
| Repo assets | `assets/RES_235` (~91 MB, committed) |
