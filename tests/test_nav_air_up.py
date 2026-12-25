# SPDX-License-Identifier: AGPL-3.0-only
"""No walking up into the air (Dec 13, Dam's jump arcs off the roof): a link up to a point high over the grid's floor
is a climb, kept only where players climbed it. match_settings "nav_air_up_maps"."""
import unittest

from sightline_dev import bots


class FlatFloor:
    """A grid whose floor is y = 0 everywhere."""

    def floor_below(self, x, y, z, depth):
        return 0.0 if y >= 0.0 and y - depth <= 0.0 else None


class NavAirUp(unittest.TestCase):
    def setUp(self):
        keys = ("nav_air_up_maps", "map_name", "sight3d", "climbs", "ramp_floor_check")
        saved_state = {k: bots._STATE.get(k) for k in keys}
        saved_nav = dict(bots._NAV)

        def restore():
            bots._STATE.update(saved_state)
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
        self.addCleanup(restore)
        bots._STATE["map_name"] = "dam"
        bots._STATE["sight3d"] = FlatFloor()
        bots._STATE["ramp_floor_check"] = False
        # floor 0 -> 1 -> a gentle "ramp" up into the air: 2 (100 up), 3 (300 up), 4 (500 up); 5 on the floor
        self.nodes = [[0.0, 0.0, 0.0], [200.0, 0.0, 0.0], [400.0, 100.0, 0.0], [600.0, 300.0, 0.0],
                      [800.0, 500.0, 0.0], [1000.0, 0.0, 0.0]]
        self.edges = [[1], [0, 2, 5], [1, 3], [2, 4], [3], [1]]

    def run_it(self, maps, climbs=None):
        bots._STATE["nav_air_up_maps"] = maps
        bots._STATE["climbs"] = climbs
        bots._NAV.clear()
        bots._NAV.update(nodes=[list(n) for n in self.nodes], edges=[list(e) for e in self.edges])
        bots.one_way_drops()
        return bots._NAV["edges"]

    def test_off_keeps_the_ramp(self):
        edges = self.run_it([])
        self.assertIn(3, edges[2])
        self.assertIn(4, edges[3])

    def test_on_no_way_up_into_the_air(self):
        edges = self.run_it(["dam"])
        self.assertIn(2, edges[1])              # 100 cm up: not in the air
        self.assertNotIn(3, edges[2])           # 300 cm over the floor
        self.assertNotIn(4, edges[3])
        self.assertIn(2, edges[3])              # down stays
        self.assertIn(3, edges[4])

    def test_other_map_untouched(self):
        bots._STATE["map_name"] = "mart"
        edges = self.run_it(["dam"])
        self.assertIn(3, edges[2])

    def test_climbed_by_players_stays(self):
        climbs = {(bots.nav_cell(self.nodes[2]), bots.nav_cell(self.nodes[3])),
                  (bots.nav_cell(self.nodes[3]), bots.nav_cell(self.nodes[4]))}
        edges = self.run_it(["dam"], climbs=climbs)
        self.assertEqual(len(bots._NAV["nodes"]), 6)
        self.assertIn(3, edges[2])
        self.assertIn(4, edges[3])

    def test_in_air(self):
        g = FlatFloor()
        self.assertFalse(bots._in_air(g, [0.0, 150.0, 0.0]))
        self.assertTrue(bots._in_air(g, [0.0, 250.0, 0.0]))
        self.assertFalse(bots._in_air(None, [0.0, 900.0, 0.0]))

    def test_setting(self):
        saved = dict(bots._STATE)
        try:
            bots.set_extras({"nav_air_up_maps": ["dam", 5]})
            self.assertEqual(bots._STATE["nav_air_up_maps"], ["dam"])
            bots.set_extras({})
            self.assertEqual(bots._STATE["nav_air_up_maps"], [])
        finally:
            bots._STATE.update(saved)


if __name__ == "__main__":
    unittest.main()
