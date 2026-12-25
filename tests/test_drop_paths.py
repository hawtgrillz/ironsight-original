# SPDX-License-Identifier: AGPL-3.0-only
"""bots.drop_paths_through: a bot whose path takes a closed link chooses
again, its first step from its nearest node included (Nov 13: that
nearest-node scan now runs only when the first step could be closed)."""
import unittest
from unittest import mock

from sightline_dev import bots


class DropPaths(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        nav = {"nodes": [[0, 0, 0], [100, 0, 0], [200, 0, 0], [300, 0, 0]]}
        saved_nav = dict(bots._NAV)
        self.addCleanup(bots.set_nav, saved_nav or None)
        bots.set_nav(nav)
        bots._STATE["bots"] = {1: {"pos": [5, 0, 0], "path": [1, 2, 3]},
                               2: {"pos": [205, 0, 0], "path": [3]}}

    def test_on_the_path_and_from_where_it_stands(self):
        self.assertEqual(bots.drop_paths_through({(2, 3)}), 2)       # bot 1 in its path, bot 2 from node 2
        self.assertEqual(bots._STATE["bots"][1]["path"], [])

    def test_first_step(self):
        self.assertEqual(bots.drop_paths_through({(0, 1)}), 1)
        self.assertEqual(bots._STATE["bots"][2]["path"], [3])

    def test_no_scan_when_it_cant_matter(self):
        with mock.patch.object(bots, "_nearest", side_effect=AssertionError("scanned")):
            self.assertEqual(bots.drop_paths_through({(3, 0)}), 0)
            self.assertEqual(bots.drop_paths_through(set()), 0)


if __name__ == "__main__":
    unittest.main()
