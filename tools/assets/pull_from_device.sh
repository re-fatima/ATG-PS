#!/usr/bin/env bash
# Pull the device's downloaded RES bundles (ResData_UNITY4) into
# assets/RES_<ver>/ so tools/assets/serve_assets.py can serve them to clients
# that connect to our server (the APK itself ships only the v200 built-ins).
#
# Usage: tools/assets/pull_from_device.sh <host> <port> [key] [user]
#   e.g. tools/assets/pull_from_device.sh udstk-....run.pinggy-free.link 44029
set -u

HOST="${1:?host}"; PORT="${2:?port}"
KEY="${3:-$HOME/.ssh/id_ed25519}"; USER="${4:-termux}"
VER="${ATG_DATA_VERSION:-235}"
DEST="assets/RES_${VER}"
FILES="/sdcard/Android/data/com.doodlemobile.vicecity/files"

mkdir -p "$DEST"
echo "[pull] $FILES/ResData_UNITY4 -> $DEST"
ssh -p "$PORT" -i "$KEY" -o StrictHostKeyChecking=no -o ConnectTimeout=15 "$USER@$HOST" \
    "su -c 'cd $FILES && tar cf - ResData_UNITY4'" \
  | tar xf - -C "$DEST" --strip-components=1

echo "[pull] $(find "$DEST" -type f | wc -l) files, $(du -sh "$DEST" | cut -f1)"
echo "[pull] serve with: python3 tools/assets/serve_assets.py --root $DEST --port 8080"
