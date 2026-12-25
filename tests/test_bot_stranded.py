# SPDX-License-Identifier: AGPL-3.0-only
"""A bot on a point whose links are all closed steps off it (Nov 1 review of
05db81a3: Dam's lift points with no floor under them, lowered while a bot
stood there, left the bot hanging in the air until the lift came back up)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Stranded(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        saved_hook = bots._STATE.get("link_blocked_hook")

        def restore():
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            bots._STATE["link_blocked_hook"] = saved_hook
        self.addCleanup(restore)
        # 0: the closed lift point (every link blocked); 1 and 2 on the floor
        self.nodes = [[0.0, 900.0, 0.0], [300.0, 0.0, 0.0], [2000.0, 0.0, 0.0]]
        bots._NAV.clear()
        bots._NAV.update(nodes=self.nodes, edges=[[1], [0, 2], [1]])
        self.blocked = {(0, 1), (1, 0)}
        bots._STATE["link_blocked_hook"] = lambda: self.blocked

    def test_steps_to_the_nearest_open_point_after_a_while(self):
        bot = {"pos": [0.0, 900.0, 0.0], "path": []}
        bots._unstrand(bot, 0, self.nodes)
        self.assertEqual(bot["pos"], [0.0, 900.0, 0.0])        # not at once
        bot["stranded_at"] -= bots.STRANDED_SECONDS + 0.1
        bots._unstrand(bot, 0, self.nodes)
        self.assertEqual(bot["pos"], [300.0, 0.0, 0.0])
        self.assertNotIn("stranded_at", bot)

    def test_a_bot_with_an_open_link_stays(self):
        self.blocked = set()
        bot = {"pos": [0.0, 900.0, 0.0], "path": [], "stranded_at": 0.0}
        bots._unstrand(bot, 0, self.nodes)
        self.assertEqual(bot["pos"], [0.0, 900.0, 0.0])
        self.assertNotIn("stranded_at", bot)


if __name__ == "__main__":
    unittest.main()
