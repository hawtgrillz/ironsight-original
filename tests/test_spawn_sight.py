# SPDX-License-Identifier: AGPL-3.0-only
"""Respawns out of an enemy's sight where the map allows (Oct 28)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class SpawnSight(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._PLAYERS), dict(bots._STATE.get("bots", {})), bots._STATE.get("ffa"),
                      bots.line_of_sight, dict(bots._RESERVED))
        bots._PLAYERS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["ffa"] = False
        bots._RESERVED.clear()

    def tearDown(self):
        bots._PLAYERS.clear(); bots._PLAYERS.update(self.saved[0])
        bots._STATE["bots"] = self.saved[1]
        bots._STATE["ffa"] = self.saved[2]
        bots.line_of_sight = self.saved[3]
        bots._RESERVED.clear(); bots._RESERVED.update(self.saved[4])

    def test_a_point_in_sight_loses_to_one_out_of_sight(self):
        bots._STATE["bots"][0x900] = {"hp": 100, "team": 0, "pos": [0, 0, 0]}
        seen = [[3000 + i * 10, 0, 0] for i in range(4)]       # far, but in the enemy's view
        hidden = [[2000, 0, 2000 + i * 10] for i in range(2)]  # a bit closer, behind a wall
        bots.line_of_sight = lambda a, b, *k: b[2] < 1000
        for _ in range(20):
            pos = bots.pick_spawn(1, seen + hidden, me=0x555)
            self.assertIn(pos, hidden)
            bots._RESERVED.clear()

    def test_all_in_sight_still_the_furthest(self):
        bots._STATE["bots"][0x900] = {"hp": 100, "team": 0, "pos": [0, 0, 0]}
        pts = [[500, 0, 0], [6000, 0, 0], [6100, 0, 0], [6200, 0, 0]]
        bots.line_of_sight = lambda a, b, *k: True
        for _ in range(20):
            self.assertNotEqual(bots.pick_spawn(1, pts, me=0x555), [500, 0, 0])
            bots._RESERVED.clear()

    def test_far_enemies_dont_watch(self):
        self.assertFalse(bots._spawn_seen([0, 0, 0], [[bots.SPAWN_SIGHT_RANGE + 100, 0, 0]]))


if __name__ == "__main__":
    unittest.main()


class CampedSet(SpawnSight):
    """Nov 7, a player's report. A team whose respawns are one fixed set (Front Line
    on Downtown: 16 points 10 m across) respawns on its fallback points
    while an enemy is camping the whole set, and on its set otherwise."""

    POOL = {"team_a": [[0, 0, i * 50] for i in range(16)],
            "team_b": [[20000, 0, i * 50] for i in range(16)],
            "fb_a": [[-6000, 0, 0], [-6000, 0, 3000]], "fb_b": [[26000, 0, 0]]}

    def test_set_when_nobody_camps(self):
        bots._STATE["bots"][0x900] = {"hp": 100, "team": 0, "pos": [10000, 0, 0]}
        bots.line_of_sight = lambda a, b, *k: False
        for _ in range(10):
            self.assertIn(bots.pick_respawn(1, self.POOL, me=0x555), self.POOL["team_a"])
            bots._RESERVED.clear()

    def test_fallback_while_camped(self):
        bots._STATE["bots"][0x900] = {"hp": 100, "team": 0, "pos": [300, 0, 400]}
        bots.line_of_sight = lambda a, b, *k: False
        for _ in range(10):
            self.assertIn(bots.pick_respawn(1, self.POOL, me=0x555), self.POOL["fb_a"])
            bots._RESERVED.clear()
        # the other team's set isn't camped
        self.assertIn(bots.pick_respawn(0, self.POOL, me=0x556), self.POOL["team_b"])

    def test_never_into_the_enemy_base(self):
        # Nov 13, a player (Mart CTF): their base under attack, they respawned
        # at the enemy's flag four times; a camped set with no fallback of its
        # own stays on its own side
        pool = {"team_a": self.POOL["team_a"], "team_b": self.POOL["team_b"]}
        bots._STATE["bots"][0x900] = {"hp": 100, "team": 0, "pos": [300, 0, 400]}
        bots.line_of_sight = lambda a, b, *k: False
        self.assertTrue(bots._camped(1, pool["team_a"], 0x555))
        for _ in range(10):
            self.assertIn(bots.pick_respawn(1, pool, me=0x555), pool["team_a"])
            bots._RESERVED.clear()

    def test_front_line_sets_have_fallbacks(self):
        from sightline_dev import frn
        sp = frn.team_spawns(1021)
        for key in ("fb_a", "fb_b"):
            self.assertGreaterEqual(len(sp[key]), 4)


class DronesAtSpawn(SpawnSight):
    """Nov 11, a player's report"""

    POOL = {"re_a": [[0, 0, i * 50] for i in range(6)],
            "re_b": [[20000, 0, i * 50] for i in range(6)],
            "team_a": [[-8000, 0, 0]], "team_b": [[26000, 0, 0]]}

    def setUp(self):
        super().setUp()
        from unittest import mock
        from sightline_dev import drones
        self.reaper = [(0x9300, 0x901, 14, (100.0, 0.0, 120.0))]          # an enemy pilot's Reaper
        p = mock.patch.object(drones, "blast_candidates", lambda: list(self.reaper))
        p.start()
        self.addCleanup(p.stop)
        bots._STATE["bots"][0x901] = {"hp": 100, "team": 0, "pos": [30000, 0, 9000]}   # its pilot, far off
        bots.line_of_sight = lambda a, b, *k: False

    def test_a_reaper_on_the_set_moves_the_spawn(self):
        self.assertIn([100.0, 0.0, 120.0], bots._spawn_enemies(1, 0x555))
        for _ in range(10):
            pos = bots.pick_respawn(1, self.POOL, me=0x555)
            self.assertNotIn(pos, self.POOL["re_a"])                     # every point there is camped
            bots._RESERVED.clear()

    def test_own_drone_or_setting_off(self):
        self.reaper = [(0x9301, 0x555, 14, (100.0, 0.0, 120.0))]          # my own
        self.assertNotIn([100.0, 0.0, 120.0], bots._spawn_enemies(1, 0x555))
        self.reaper = [(0x9300, 0x901, 14, (100.0, 0.0, 120.0))]
        bots._STATE["spawn_avoid_drones"] = False
        self.addCleanup(bots._STATE.pop, "spawn_avoid_drones", None)
        self.assertIn(bots.pick_respawn(1, self.POOL, me=0x555), self.POOL["re_a"])
