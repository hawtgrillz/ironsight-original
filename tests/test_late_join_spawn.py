# SPDX-License-Identifier: AGPL-3.0-only
"""A late joiner's first spawn is picked away from the enemy, as a respawn
is (Nov 6)."""
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots

SPAWNS = {
    "team_a": [[0, 0, 0], [300, 0, 0], [600, 0, 0]],
    "team_b": [[20000, 0, 0], [20300, 0, 0]],
    "all": [[0, 0, 0], [300, 0, 0], [600, 0, 0], [10000, 0, 9000], [20000, 0, 0], [20300, 0, 0]],
}


class LateJoinSpawn(unittest.TestCase):
    def setUp(self):
        saved = (dict(bots._STATE.get("bots", {})), dict(bots._PLAYERS), dict(bots._RESERVED), bots._STATE.get("ffa"),
                 bots.line_of_sight)

        def restore():
            bots._STATE["bots"] = saved[0]
            bots._PLAYERS.clear()
            bots._PLAYERS.update(saved[1])
            bots._RESERVED.clear()
            bots._RESERVED.update(saved[2])
            bots._STATE["ffa"] = saved[3]
            bots.line_of_sight = saved[4]
        self.addCleanup(restore)
        bots._PLAYERS.clear()
        bots._RESERVED.clear()
        bots._STATE["ffa"] = False
        bots.line_of_sight = lambda a, b: False
        # NAF (team 0) bots fighting right on EDEN's start points
        bots._STATE["bots"] = {0x5000 + i: {"team": 0, "hp": 100, "pos": [x, 0, 100]}
                               for i, x in enumerate((0, 300, 600))}

    def test_the_match_start_uses_the_teams_own_points(self):
        self.assertEqual(lf._join_spawn(SPAWNS, 1, 1, 0x7010, late=False), [300, 0, 0])

    def test_a_late_joiner_starts_away_from_the_enemy(self):
        pos = lf._join_spawn(SPAWNS, 1, 0, 0x7010, late=True)
        nearest = min(math.hypot(pos[0] - b["pos"][0], pos[2] - b["pos"][2]) for b in bots._STATE["bots"].values())
        self.assertGreaterEqual(nearest, bots.SPAWN_SAFE_DISTANCE)
        # ...and the others are told the same point in their AddPlayer
        self.assertEqual(lf._join_spawn(SPAWNS, 1, 0, 0x7010, late=False), pos)

    def test_without_spawn_points_for_the_whole_map_the_side_is_used(self):
        side_only = {"team_a": SPAWNS["team_a"], "team_b": SPAWNS["team_b"]}
        pos = lf._join_spawn(side_only, 0, 0, 0x7020, late=True)
        self.assertIn(pos, SPAWNS["team_b"])


if __name__ == "__main__":
    unittest.main()
