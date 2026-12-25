# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 15, a player: a report (login_flow._side_respawns, "tdm_side_respawns"), and never on somebody else's spot
(bots._free_spots, "spawn_not_on_others")."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf  # noqa: E402

A = [[-5000.0, 0.0, 0.0], [-5000.0, 0.0, 400.0], [-4600.0, 0.0, 0.0]]
B = [[5000.0, 0.0, 0.0], [5000.0, 0.0, 400.0], [4600.0, 0.0, 0.0]]
ALL = [[-3000.0, 0.0, z] for z in (0.0, 800.0, 1600.0)] + [[3000.0, 0.0, z] for z in (0.0, 800.0, 1600.0)] \
    + [[-200.0, 0.0, 0.0]]


class Sides(unittest.TestCase):
    def test_each_team_its_own_half(self):
        out = lf._side_respawns({"team_a": A, "team_b": B, "all": ALL})
        self.assertNotIn("all", out)
        self.assertTrue(all(p[0] < 0 for p in out["re_a"]))
        self.assertTrue(all(p[0] > 0 for p in out["re_b"]))
        self.assertEqual(len(out["re_a"]) + len(out["re_b"]), len(ALL))
        self.assertEqual(bots.respawn_points(out, 1), out["re_a"])
        self.assertEqual(bots.respawn_points(out, 0), out["re_b"])

    def test_too_few_on_a_side_keeps_the_map(self):
        pool = {"team_a": A, "team_b": B, "all": ALL[:3] + [[3000.0, 0.0, 0.0]]}
        self.assertIs(lf._side_respawns(pool), pool)

    def test_only_with_the_setting_and_in_tdm(self):
        saved = lf.match_settings, lf._map_spawns
        self.addCleanup(lambda: (setattr(lf, "match_settings", saved[0]), setattr(lf, "_map_spawns", saved[1])))
        lf._map_spawns = lambda m, mode: {"team_a": A, "team_b": B, "all": ALL}
        lf.match_settings = lambda: {}
        self.assertIn("all", lf.map_spawns(1009, mode=1))
        lf.match_settings = lambda: {"tdm_side_respawns": True}
        self.assertNotIn("all", lf.map_spawns(1009, mode=1))
        self.assertIn("all", lf.map_spawns(1009, mode=2))           # Free For All: everywhere


class NotOnOthers(unittest.TestCase):
    def setUp(self):
        for t in (bots._PLAYERS, bots._RESERVED, bots._STATE["bots"]):
            saved = dict(t)
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
            t.clear()

    def test_a_point_someone_stands_on_is_left_out(self):
        pts = [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0]]
        bots._PLAYERS[11] = {"pos": [50.0, 0.0, 30.0], "dead": False, "team": 1}
        self.assertEqual(bots._free_spots(pts, me=12), [[1000.0, 0.0, 0.0]])
        self.assertEqual(bots._free_spots(pts, me=11), pts)               # not oneself

    def test_a_bot_and_a_point_just_handed_out_count(self):
        pts = [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0], [2000.0, 0.0, 0.0]]
        bots._STATE["bots"][21] = {"hp": 100.0, "pos": [0.0, 0.0, 0.0], "team": 0}
        bots.reserve_spawn(22, [1000.0, 0.0, 0.0], 1)
        self.assertEqual(bots._free_spots(pts, me=23), [[2000.0, 0.0, 0.0]])

    def test_another_floor_is_free(self):
        pts = [[0.0, 400.0, 0.0]]
        bots._PLAYERS[11] = {"pos": [0.0, 0.0, 0.0], "dead": False, "team": 1}
        self.assertEqual(bots._free_spots(pts, me=12), pts)

    def test_every_point_taken_keeps_them_all(self):
        pts = [[0.0, 0.0, 0.0]]
        bots._PLAYERS[11] = {"pos": [0.0, 0.0, 0.0], "dead": False, "team": 1}
        self.assertEqual(bots._free_spots(pts, me=12), pts)

    def test_pick_spawn_avoids_a_teammate(self):
        pts = [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0]]
        bots._PLAYERS[11] = {"pos": [0.0, 0.0, 0.0], "dead": False, "team": 1, "t": time.monotonic()}
        for _ in range(10):
            self.assertEqual(bots.pick_spawn(1, pts, me=12), [1000.0, 0.0, 0.0])
            bots._RESERVED.pop(12, None)

    def test_setting_off(self):
        bots._STATE["spawn_not_on_others"] = False
        self.addCleanup(bots._STATE.__setitem__, "spawn_not_on_others", True)
        pts = [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0]]
        bots._PLAYERS[11] = {"pos": [0.0, 0.0, 0.0], "dead": False, "team": 1}
        self.assertEqual(bots._free_spots(pts, me=12), pts)


if __name__ == "__main__":
    unittest.main()
