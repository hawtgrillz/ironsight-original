# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 15 (the bot check, 48 h of bot_air on every region): 41 of 45 bots in the air were on links to or between
points added from the players' tracks (map_nav_extra.json) where the players rode something that moves (Hide's
cable cars, Cloud 9's gondola, Island's lifts) or dropped off a ledge. _floating kept those points (a wall or the
track within 3 m); an added point with no floor within nav_extra_float_drop now goes, and so does a link to an added
point that crosses open air. The map's own points keep the old rule, and a column the grid has nothing in (a hole
in the grid, where players stood on something it lacks) isn't taken for air."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Floors:
    """A floor at height 0 everywhere, with a pit (x 1000..2000, floor at -1000) and a hole (x >= 5000, nothing)."""
    def floor_below(self, x, y, z, depth):
        if x >= 5000:
            return None
        f = -1000.0 if 1000 <= x <= 2000 else 0.0
        return f if f <= y and y - f <= depth else None


class ExtraFloat(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        had = "nav_extra_float_drop" in bots._STATE
        old = bots._STATE.get("nav_extra_float_drop")

        def restore():
            bots.set_nav(saved_nav or None)
            if had:
                bots._STATE["nav_extra_float_drop"] = old
            else:
                bots._STATE.pop("nav_extra_float_drop", None)
        self.addCleanup(restore)
        bots._STATE["nav_extra_float_drop"] = bots.EXTRA_FLOAT_DROP
        p = mock.patch.object(bots, "_floating", lambda grid, n: False)     # the old rule finds nothing here
        p.start()
        self.addCleanup(p.stop)

    def prune(self, nodes, edges, base, end=None):
        g = {"nodes": nodes, "edges": edges, "extra_base": base}
        if end is not None:
            g["extra_end"] = end
        bots.set_nav(g)
        return bots.prune_floating(Floors())

    def test_an_added_point_up_in_the_air_goes(self):
        # 0-1 the map's own, 2 added on the floor, 3 added 4 m up (a cable car), 4 added behind it
        nodes = [[0, 0, 0], [300, 0, 0], [600, 0, 0], [800, 400, 0], [900, 400, 0]]
        edges = [[1], [0, 2], [1, 3], [2, 4], [3]]
        self.assertEqual(self.prune(nodes, edges, 2), 2)
        self.assertEqual(bots._NAV["nodes"], nodes[:3])
        self.assertEqual(bots._NAV["extra_base"], 2)

    def test_the_maps_own_points_keep_the_old_rule(self):
        nodes = [[0, 0, 0], [300, 400, 0], [600, 0, 0]]
        edges = [[1], [0, 2], [1]]
        self.assertEqual(self.prune(nodes, edges, 3), 0)          # no added points: nothing changes
        self.assertEqual(len(bots._NAV["nodes"]), 3)

    def test_a_link_over_a_pit_is_cut(self):
        # added points on either side of the pit, both on the floor: the walk between them crosses 10 m of air
        nodes = [[0, 0, 0], [900, 0, 0], [2100, 0, 0], [2400, 0, 0]]
        edges = [[1], [0, 2], [1, 3], [2]]
        self.prune(nodes, edges, 1)
        self.assertEqual(bots._NAV["nodes"], nodes[:2])           # 2 and 3 only joined over the pit: cut off
        self.assertEqual(bots._NAV["edges"], [[1], [0]])

    def test_a_hole_in_the_grid_is_not_air(self):
        nodes = [[4800, 0, 0], [5200, 300, 0], [5400, 300, 0]]
        edges = [[1], [0, 2], [1]]
        self.assertEqual(self.prune(nodes, edges, 1), 0)
        self.assertEqual(len(bots._NAV["nodes"]), 3)

    def test_the_recorded_routes_points_are_left_alone(self):
        # 1 added (on the floor), 2 a recorded route's point 4 m up: past extra_end, kept
        nodes = [[0, 0, 0], [300, 0, 0], [500, 400, 0]]
        edges = [[1], [0, 2], [1]]
        self.assertEqual(self.prune(nodes, edges, 1, end=2), 0)

    def test_setting_zero_is_the_old_rule(self):
        bots._STATE["nav_extra_float_drop"] = 0.0
        nodes = [[0, 0, 0], [300, 0, 0], [600, 0, 0], [800, 400, 0]]
        edges = [[1], [0, 2], [1, 3], [2]]
        self.assertEqual(self.prune(nodes, edges, 2), 0)


if __name__ == "__main__":
    unittest.main()
