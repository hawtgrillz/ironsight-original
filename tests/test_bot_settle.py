# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 11, a player (Dam, Gun Game): bots that stopped to fight on a
leg running from a ledge down to the floor hung in the air. A stopped bot
over a drop comes down to the floor, unless a path point holds it up."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Floor:
    """A sight grid whose floor is at 0 everywhere."""
    def floor_below(self, x, y, z, depth):
        return 0.0 if y >= 0 else None


class Settle(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(bots._STATE, {"sight3d": Floor(), "settle": True})
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.dict(bots._NAV, {"nodes": [[0.0, 0.0, 0.0], [1000.0, 300.0, 0.0]]})
        q.start()
        self.addCleanup(q.stop)

    def test_a_bot_in_the_air_falls_to_the_floor(self):
        bot = {"pos": [500.0, 150.0, 0.0]}             # half way down the leg, 1.5 m up
        t = 10.0
        self.assertTrue(bots._settle(bot, t))
        self.assertLess(bot["pos"][1], 150.0)
        for _ in range(20):
            t += 0.1
            bots._settle(bot, t)
        self.assertEqual(bot["pos"][1], 0.0)
        self.assertNotIn("fall_t", bot)

    def test_on_the_floor_or_on_a_path_point_it_stays(self):
        bot = {"pos": [500.0, 30.0, 0.0]}              # within SETTLE_FLOAT: standing
        self.assertFalse(bots._settle(bot, 1.0))
        self.assertEqual(bot["pos"][1], 30.0)
        bot = {"pos": [980.0, 300.0, 10.0]}            # on the ledge's path point (a floor the grid lacks)
        self.assertFalse(bots._settle(bot, 1.0))
        self.assertEqual(bot["pos"][1], 300.0)

    def test_a_lift_point_that_is_away_holds_nobody(self):
        """Dam's lifts: a point whose links are all closed (the lift is
        down) doesn't hold the bot up."""
        with mock.patch.dict(bots._NAV, {"edges": [[1], [0]]}), \
                mock.patch.object(bots, "_blocked_links", lambda: {(1, 0), (0, 1)}):
            bot = {"pos": [980.0, 300.0, 10.0]}
            self.assertTrue(bots._settle(bot, 1.0))
        with mock.patch.dict(bots._NAV, {"edges": [[1], [0]]}), \
                mock.patch.object(bots, "_blocked_links", lambda: set()):
            bot = {"pos": [980.0, 300.0, 10.0]}
            self.assertFalse(bots._settle(bot, 1.0))

    def test_a_level_link_holds_but_a_leg_down_does_not(self):
        nodes = [[0.0, 300.0, 0.0], [1000.0, 300.0, 0.0], [1500.0, 0.0, 0.0]]
        with mock.patch.dict(bots._NAV, {"nodes": nodes, "edges": [[1], [0, 2], [1]]}), \
                mock.patch.object(bots, "_blocked_links", lambda: set()):
            bot = {"pos": [500.0, 300.0, 20.0]}          # on the catwalk between two points (no grid floor)
            self.assertFalse(bots._settle(bot, 1.0))
            bot = {"pos": [1250.0, 150.0, 0.0]}          # half way down the leg to the floor point
            self.assertTrue(bots._settle(bot, 1.0))

    def test_ladders_and_the_setting(self):
        bot = {"pos": [500.0, 150.0, 0.0], "climb": True}
        self.assertFalse(bots._settle(bot, 1.0))
        with mock.patch.dict(bots._STATE, {"settle": False}):
            bot = {"pos": [500.0, 150.0, 0.0]}
            self.assertFalse(bots._settle(bot, 1.0))
            self.assertEqual(bot["pos"][1], 150.0)


if __name__ == "__main__":
    unittest.main()
