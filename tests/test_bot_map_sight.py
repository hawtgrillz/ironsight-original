# SPDX-License-Identifier: AGPL-3.0-only
"""Bots see as far as the official players' kills on that map (Nov 26, a report: 8-27 % of official TDM kills were past 25 m, our bots' 1.5 %). With bot_map_sight, _combat_diff's sight
is the map's MAP_SIGHT_M (capped), its aim still falls off from the bot's own range ("falloff")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

KEYS = ("bot_map_sight", "map_name", "modifier")


class MapSight(unittest.TestCase):
    def setUp(self):
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in KEYS}

        def restore():
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        bots._STATE.pop("modifier", None)
        self.rifle = bots.WEAPON_PROFILES["rifle"]
        self.base = bots.DIFFICULTY[None]["sight"]

    def test_off_keeps_the_old_sight(self):
        bots._STATE["bot_map_sight"] = False
        bots._STATE["map_name"] = "rust"
        d = bots._combat_diff(self.rifle)
        self.assertEqual(d["sight"], self.base)
        self.assertEqual(d["falloff"], self.base)

    def test_rust_sees_further_capped(self):
        bots._STATE["bot_map_sight"] = True
        bots._STATE["map_name"] = "rust"
        d = bots._combat_diff(self.rifle)
        self.assertEqual(d["sight"], bots.MAP_SIGHT_CAP)
        self.assertEqual(d["falloff"], self.base)

    def test_a_short_map_never_shortens_it(self):
        bots._STATE["bot_map_sight"] = True
        bots._STATE["map_name"] = "tower"            # 21.8 m < the bots' 25 m
        self.assertEqual(bots._combat_diff(self.rifle)["sight"], self.base)
        bots._STATE["map_name"] = "hide"
        self.assertAlmostEqual(bots._combat_diff(self.rifle)["sight"], 3330.0)
        bots._STATE["map_name"] = "no_such_map"
        self.assertEqual(bots._combat_diff(self.rifle)["sight"], self.base)

    def test_capped_guns_keep_their_cap(self):
        bots._STATE["bot_map_sight"] = True
        bots._STATE["map_name"] = "rust"
        sg = bots.WEAPON_PROFILES["shotgun"]
        self.assertEqual(bots._combat_diff(sg)["sight"], sg["sight_cap"])
        self.assertEqual(bots._combat_diff(bots.WEAPON_PROFILES["melee"])["sight"], self.base)

    def test_aim_falls_off_past_its_own_range(self):
        f = bots.range_factor
        self.assertAlmostEqual(f(2500.0, 2500.0), 0.4)
        self.assertAlmostEqual(f(5000.0, 2500.0), 0.2)
        self.assertLess(f(4000.0, 2500.0), f(3000.0, 2500.0))
        self.assertAlmostEqual(f(1000.0, 2500.0), 1.0)     # inside its range: as before


if __name__ == "__main__":
    unittest.main()
