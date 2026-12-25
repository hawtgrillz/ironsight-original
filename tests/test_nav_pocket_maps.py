# SPDX-License-Identifier: AGPL-3.0-only
"""A bigger pocket behind a wall goes on the maps named (Nov 23, Rust). "nav_pocket_max_maps": {"rust": 8}."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, sight3d  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..", "sightline_dev")


def wall_room_cut(nav):
    """is Rust's corner room (points round (4000, 1205, -4000)) still on the graph?"""
    return any(abs(n[0] - 4104) < 2 and abs(n[2] + 4207) < 2 for n in nav["nodes"])


class RustPocket(unittest.TestCase):
    def setUp(self):
        saved_nav, saved = dict(bots._NAV), dict(bots._STATE)
        saved_extras = dict(bots.EXTRAS)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved_nav), bots._STATE.clear(),
                                 bots._STATE.update(saved), bots.EXTRAS.clear(), bots.EXTRAS.update(saved_extras)))
        self.grid = sight3d.read(os.path.join(HERE, "map_sight", "rust.bin"))
        self.nav = json.load(open(os.path.join(HERE, "map_nav.json")))["rust"]
        bots._STATE["map_name"] = "rust"

    def prune(self, setting):
        bots.set_extras({"nav_pocket_max_maps": setting} if setting is not None else {})
        bots._NAV.clear()
        bots._NAV.update(json.loads(json.dumps(self.nav)))
        bots.prune_nav(self.grid)
        return bots._NAV

    def test_the_room_goes(self):
        self.assertFalse(wall_room_cut(self.prune({"rust": 8})))

    def test_kept_by_default(self):
        self.assertTrue(wall_room_cut(self.prune(None)))

    def test_other_maps_untouched(self):
        self.assertTrue(wall_room_cut(self.prune({"island": 8})))


if __name__ == "__main__":
    unittest.main()
