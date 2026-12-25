# SPDX-License-Identifier: AGPL-3.0-only
"""A Takeover Metal Reaper takes no ladder and no jump (Nov 19): bots._route with a bot
that has "no_climb" leaves out bots._walker_links."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class WalkerRoutes(unittest.TestCase):
    def setUp(self):
        self.saved_nav = dict(bots._NAV)
        self.addCleanup(self.restore)
        # 0 -- 1 ladder up 300 cm -- 2 ; 0 -- 3 stairs (300 cm over 600) -- 4 -- 2 ; 5 a box 100 cm up next to 0
        bots._NAV.clear()
        bots._NAV["nodes"] = [[0, 0, 0], [100, 0, 0], [110, 300, 0], [0, 0, 300], [600, 300, 300], [0, 100, -30]]
        bots._NAV["edges"] = [[1, 3, 5], [0, 2], [1, 4], [0, 4], [2, 3], [0]]
        bots._WALKER_LINKS.clear()

    def restore(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved_nav)
        bots._WALKER_LINKS.clear()

    def test_a_soldier_takes_the_ladder(self):
        self.assertEqual(bots._route(0, 2), [0, 1, 2])
        self.assertEqual(bots._route(0, 2, {"no_climb": False}), [0, 1, 2])

    def test_a_walker_takes_the_stairs(self):
        self.assertEqual(bots._route(0, 2, {"no_climb": True}), [0, 3, 4, 2])

    def test_a_walker_never_jumps_onto_a_box(self):
        self.assertEqual(bots._route(0, 5, {"no_climb": True}), [])
        self.assertEqual(bots._route(0, 5), [0, 5])

    def test_the_links_are_worked_out_once_per_graph(self):
        a = bots._walker_links()
        self.assertIn((1, 2), a)
        self.assertIn((2, 1), a)
        self.assertNotIn((3, 4), a)
        self.assertIs(bots._walker_links(), a)


if __name__ == "__main__":
    unittest.main()
