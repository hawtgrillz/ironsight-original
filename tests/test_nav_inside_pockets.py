# SPDX-License-Identifier: AGPL-3.0-only
"""Path points inside a car go (Dec 4, a player Nov 28: a bot stood inside Rust's box truck and shot from in it).
A dead end blocked low whose points all stand inside something solid is pruned; "nav_inside_pockets": false keeps it."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, sight3d  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..", "sightline_dev")
TRUCK = [(3456, -2196), (3560, -2167)]          # x, z of the two points inside the wreck


def has(nav, x, z):
    return any(abs(n[0] - x) < 2 and abs(n[2] - z) < 2 for n in nav["nodes"])


class RustTruck(unittest.TestCase):
    def setUp(self):
        saved_nav, saved = dict(bots._NAV), dict(bots._STATE)
        saved_extras = dict(bots.EXTRAS)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved_nav), bots._STATE.clear(),
                                 bots._STATE.update(saved), bots.EXTRAS.clear(), bots.EXTRAS.update(saved_extras)))
        self.grid = sight3d.read(os.path.join(HERE, "map_sight", "rust.bin"))
        self.nav = json.load(open(os.path.join(HERE, "map_nav.json")))["rust"]
        bots._STATE["map_name"] = "rust"

    def prune(self, settings):
        bots.set_extras(settings)
        bots._NAV.clear()
        bots._NAV.update(json.loads(json.dumps(self.nav)))
        bots.prune_nav(self.grid)
        return bots._NAV

    def test_the_points_in_the_truck_go(self):
        nav = self.prune({})
        for x, z in TRUCK:
            self.assertFalse(has(nav, x, z))
        self.assertTrue(has(nav, 3763, -1653))           # the point beside the truck stays

    def test_setting_off_keeps_them(self):
        nav = self.prune({"nav_inside_pockets": False})
        for x, z in TRUCK:
            self.assertTrue(has(nav, x, z))

    def test_few_points_go(self):
        before = len(self.prune({"nav_inside_pockets": False})["nodes"])
        self.assertLessEqual(before - len(self.prune({})["nodes"]), 8)


if __name__ == "__main__":
    unittest.main()
