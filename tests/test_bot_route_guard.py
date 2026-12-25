# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 27 (bot_pump IndexError 552 times): a route asked with a node index the current paths don't have."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sightline_dev import bots  # noqa: E402


class RouteGuard(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))
        bots._NAV.clear()
        bots._NAV.update({"edges": [[1], [0, 2], [1]]})

    def test_known_nodes_route(self):
        self.assertEqual(bots._route(0, 2), [0, 1, 2])

    def test_unknown_nodes_no_route(self):
        self.assertEqual(bots._route(7, 1), [])
        self.assertEqual(bots._route(0, 99), [])
        self.assertEqual(bots._route(-1, 1), [])


if __name__ == "__main__":
    unittest.main()
