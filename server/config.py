"""Server configuration (environment-overridable)."""

import os

# --- ports -------------------------------------------------------------------
# The real client connects its login gate to a fixed port (LoginPort from the
# server list / patched APK) and its game connection to whatever
# `game_server.serverPort` the gate advertises in update_game_server / verfiy.
#
# Single-port mode (default): one listener serves both the gate and game
# protocol — the connection handler is identical (the dispatcher accepts every
# tag), and the gate advertises the same port it listens on. The original
# servers used 9777 (gate) + 9555 (game); set ATG_SINGLE_PORT=0 to restore
# two-port mode with the original defaults.
SINGLE_PORT = os.environ.get("ATG_SINGLE_PORT", "1") != "0"
SINGLE_PORT_NUM = int(os.environ.get("ATG_PORT", "13103"))

GATE_PORT = int(os.environ.get("ATG_GATE_PORT", "9777"))
GAME_PORT = int(os.environ.get("ATG_GAME_PORT", "9555"))
BIND_HOST = os.environ.get("ATG_BIND_HOST", "0.0.0.0")

# the port advertised to clients in the server list (defaults to the actual
# listener port in single-port mode)
ADVERTISE_PORT = int(os.environ.get(
    "ATG_ADVERTISE_PORT",
    str(SINGLE_PORT_NUM if SINGLE_PORT else GAME_PORT)))

DB_PATH = os.environ.get("ATG_DB_PATH", "atg_server.db")

# v235 gate -> game handoff. The dev server's CHARACTER_PICK reply carries
# errno=1 (captured 16-byte frame), which the client's PickResponse does NOT
# act on — it leaves the connection open and starts processing the world-entry
# push burst. The server then closes the gate (GATE_HANDOFF_CLOSE) to force the
# client's fresh GAME connection, where the reconnect login (ReConnectSuccess
# sends logintype=0) is answered with type=1 -> the client auto-picks straight
# back into the world. errno=0 would make PickResponse LeaveGame() immediately
# and DROP the world-entry pushes that are pipelined right after the reply
# (the client is still on the Login scene, so no scene reload re-enters it).
# Disabled for the pytest/sim harness, which keeps a single connection alive.
GATE_HANDOFF_CLOSE = os.environ.get("ATG_GATE_HANDOFF", "1") != "0"

# character_pick success reply value (captured dev = {0:1}). errno=1 is the
# byte-faithful reply: the client keeps the connection and consumes the
# world-entry pushes. errno=1 is ALSO what the single-connection sim harness
# uses, so the same value serves both the real client and the harness.
PICK_RESPONSE_ERRNO = int(os.environ.get("ATG_PICK_ERRNO", "1"))

GAME_VERSION = "1.012.017"
DATA_VERSION = os.environ.get("ATG_DATA_VERSION", "235")
UNITY_VERSION = "Unity4.7"

# character level cap (number of BaseLvData rows in the APK table)
MAX_LEVEL = int(os.environ.get("ATG_MAX_LEVEL", "80"))
# starting level for a brand-new character (1 = normal creation behavior).
START_LEVEL = int(os.environ.get("ATG_START_LEVEL", "1"))
# starting cash (gold, ItemData 1001) for a brand-new character. The v235
# exact amount is unknown, so this mirrors the characters table DEFAULT 5000
# while letting the original-client harness fund a test character.
STARTING_GOLD = int(os.environ.get("ATG_STARTING_GOLD", "5000"))
# Concurrent-login cap. None = unlimited. When the live connection count
# reaches MAX_ONLINE, new logins are rejected with the client's
# login_max_count(578) push ("too many players on this server, please wait")
# and the session is dropped. Mirror of the original server's login gate.
MAX_ONLINE = int(os.environ["ATG_MAX_ONLINE"]) \
    if os.environ.get("ATG_MAX_ONLINE") else None

# Main-city map lines (channels). PlayerData.LineCount is driven by
# enter_map(503)/update_line_state(568) and the map-line switcher shows one
# button per line; change_scene_line(155) moves a player between them.
LINE_COUNT = int(os.environ.get("ATG_LINE_COUNT", "3"))
SERVER_ID = 1
SERVER_NAME = os.environ.get("ATG_SERVER_NAME", "Revival-1")

# visitor registration isolation. The client only sends `visitor` when it has
# no saved account (PlayerData.GetPlayerAccountId() is empty). We default to
# the STABLE heuristic: reuse the account holding the most characters so a
# client that loses its save and re-registers lands back on the same one
# instead of getting a fresh empty account (which the create flow would
# fill with a new default-role character — the "logged into a boxer" bug).
# Set ATG_STABLE_VISITOR=0 to mint a FRESH account per visitor instead.
STABLE_VISITOR = os.environ.get("ATG_STABLE_VISITOR", "1") != "0"

# IP advertised to clients for the game-server hop. The client uses whatever
# IP/hostname the APK points at for login by default; override for hosting
# behind a different public address.
ADVERTISE_IP = os.environ.get("ATG_ADVERTISE_IP", "78.154.103.21")
