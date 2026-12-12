"""Server-side damage boards for the polled battle scenes.

The v235 client's BarFight/GuildBoss/WildBoss scene managers poll
`request_battle_info(231)` every ~2 s and render `ret_battle_info(627)`
{battle_info{damage_list, my_rank, my_damage, all_damage, lastKill,
end_time}, type} in MultiRankSmallRootLogic (type 4 = bar fight, where the
client sorts/truncates the list itself and derives the player's own rank).

The only damage-bearing events the server actually receives in these scenes
are confirmed NPC kills (`single_copy_scene_npc_die`), so the board credits
a killer with the killed NPC's real NpcData HP; boss-scene participants are
seeded on entry (damage 0) and `all_damage` stays the summed participant
damage. This reproduces the transport faithfully and drives it with real
events; the per-kill scoring proxy is documented in research/server/README.md.
"""


class BattleBoard:
    """In-memory per-battle damage/score ledger (ephemeral like a live event)."""

    def __init__(self):
        self._boards = {}

    @staticmethod
    def _key(kind: str, battle_id) -> tuple:
        return (kind, str(battle_id))

    def enter(self, kind: str, battle_id, char_id: int, name: str,
              damage: int = 0, end_time: int = 0) -> dict:
        """Register a participant (kept at `damage` if already present)."""
        key = self._key(kind, battle_id)
        board = self._boards.setdefault(
            key, {"scores": {}, "last_kill": "", "end_time": 0})
        board["scores"].setdefault(char_id, [name, int(damage)])
        if end_time:
            board["end_time"] = int(end_time)
        return board

    def add_damage(self, kind: str, battle_id, char_id: int, name: str,
                   damage: int) -> dict:
        """Accumulate confirmed damage for a participant and return its board."""
        key = self._key(kind, battle_id)
        board = self._boards.setdefault(
            key, {"scores": {}, "last_kill": "", "end_time": 0})
        entry = board["scores"].setdefault(char_id, [name, 0])
        entry[0] = name
        entry[1] += int(damage)
        return board

    def set_last_kill(self, kind: str, battle_id, name: str) -> None:
        key = self._key(kind, battle_id)
        if key in self._boards:
            self._boards[key]["last_kill"] = name

    def set_end_time(self, kind: str, battle_id, end_time: int) -> None:
        key = self._key(kind, battle_id)
        if key in self._boards:
            self._boards[key]["end_time"] = int(end_time)

    def snapshot(self, kind: str, battle_id, char_id: int,
                 now: int = 0) -> dict or None:
        """battle_info body for `char_id`: damage_list (ranked desc, top 20),
        own rank/damage, summed all_damage, lastKill, remaining end_time."""
        board = self._boards.get(self._key(kind, battle_id))
        if not board:
            return None
        rows = sorted(board["scores"].items(),
                      key=lambda kv: kv[1][1], reverse=True)
        damage_rows = [(name, dmg, cid)
                       for cid, (name, dmg) in rows[:20]]
        my_rank = next((i + 1 for i, (cid, _) in enumerate(rows)
                        if cid == char_id), 0)
        my_damage = board["scores"].get(char_id, ["", 0])[1]
        all_damage = sum(d for _, d in board["scores"].values())
        remaining = max(0, board["end_time"] - (now or 0)) if board["end_time"] else 0
        return {"damage_rows": damage_rows, "my_rank": my_rank,
                "my_damage": my_damage, "all_damage": all_damage,
                "last_kill": board["last_kill"], "end_time": remaining}