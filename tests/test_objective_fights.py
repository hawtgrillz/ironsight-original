# SPDX-License-Identifier: AGPL-3.0-only
"""Bots fighting near the active point fight for it (Nov 5): within OBJECTIVE_FIGHT_REACH most fight moves go onto the point."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class FightForThePoint(unittest.TestCase):
    def setUp(self):
        self.saved_nav = dict(bots._NAV)
        self.saved = {k: bots._STATE.get(k) for k in ("objective", "objective_guard", "objective_fights")}
        # a straight corridor every 3 m, the point at its far end
        nodes = [[i * 300.0, 0.0, 0.0] for i in range(10)]
        edges = [[j for j in (i - 1, i + 1) if 0 <= j < 10] for i in range(10)]
        bots.set_nav({"nodes": nodes, "edges": edges})
        bots._STATE["objective"] = [2700.0, 0.0, 0.0]
        bots._STATE["objective_guard"] = None
        bots._STATE["objective_fights"] = True

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved_nav)
        for k, v in self.saved.items():
            bots._STATE[k] = v

    def test_onto_the_point(self):
        bot = {"pos": [900.0, 0.0, 0.0], "team": 1}
        with mock.patch("random.random", return_value=0.0):
            route = bots._fight_route(bot, [0.0, 0.0, 0.0])       # the enemy behind it
        self.assertTrue(route)
        end = bots._NAV["nodes"][route[-1]]
        self.assertLessEqual(abs(end[0] - 2700.0), bots.OBJECTIVE_RADIUS)   # a node on the point

    def test_far_from_the_point_as_before(self):
        bots._STATE["objective"] = [90000.0, 0.0, 0.0]
        bot = {"pos": [900.0, 0.0, 0.0], "team": 1}
        with mock.patch("random.random", return_value=0.0):
            route = bots._fight_route(bot, [0.0, 0.0, 0.0])
        self.assertTrue(all(bots._NAV["nodes"][i][0] <= 900.0 + bots.FIGHT_MOVE_RADIUS for i in route))

    def test_switch(self):
        bots._STATE["objective_fights"] = False
        bot = {"pos": [900.0, 0.0, 0.0], "team": 1}
        with mock.patch("random.random", return_value=0.0):
            route = bots._fight_route(bot, [0.0, 0.0, 0.0])
        self.assertNotIn(9, route)


if __name__ == "__main__":
    unittest.main()
