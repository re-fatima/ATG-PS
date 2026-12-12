#!/usr/bin/env bash
# Run the device-facing (published) server with a DEDICATED database.
#
# CRITICAL: without an isolated ATG_DB_PATH this server shares the repo-root
# atg_server.db with every test/sim run. run_sim_client.py spawns servers with
# ATG_FRESH_DB=1, which unlink()s that file out from under the live server's
# open sqlite handle -> the handle goes read-only -> verify_account fails to
# UPDATE last_login -> the phone's verfiy never gets a reply -> the client
# hangs at the boot/login screen (a second "boot-stuck" failure mode).
#
# Usage:  nohup tools/run_live_server.sh [port] > /tmp/atg_server_run.log 2>&1 &
set -u
LOCAL_PORT="${1:-13103}"
DB_PATH="${ATG_DB_PATH:-/tmp/atg_live.db}"
cd "$(dirname "$0")/.."
exec env ATG_DB_PATH="$DB_PATH" ATG_PORT="$LOCAL_PORT" \
     ATG_BIND_HOST="0.0.0.0" python3 -m server.main