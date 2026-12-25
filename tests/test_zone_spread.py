# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point (Nov 28): a 4th bot of a team holds the ground
around the zone instead of piling into it, and bots in the zone take spots apart from their teammates."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

OBJ = [0.0, 0.0, 0.0]


class ZoneSpread(unittest.TestCase):
    def setUp(self):
        saved_bots = bots._STATE.get("bots")
        saved_nodes = bots._NAV.get("nodes")
        self.addCleanup(lambda: (bots._STATE.__setitem__("bots", saved_bots), bots._NAV.__setitem__("nodes", saved_nodes)))
        # a grid of nodes every 100 cm, 20 m across
        self.nodes = [[float(x), 0.0, float(z)] for x in range(-1000, 1001, 100) for z in range(-1000, 1001, 100)]
        bots._NAV["nodes"] = self.nodes
        self.inside = [i for i, n in enumerate(self.nodes) if math.hypot(n[0], n[2]) <= bots.OBJECTIVE_RADIUS]

    def mates(self, spots):
        bots._STATE["bots"] = {0x900 + k: {"team": 1, "hp": 100, "pos": list(p), "path": []} for k, p in enumerate(spots)}
        me = {"team": 1, "hp": 100, "pos": [900.0, 0.0, 900.0], "path": []}
        return me

    def test_fourth_holds_the_ring(self):
        me = self.mates([[0, 0, 0], [100, 0, 0], [0, 0, 200]])
        got = bots._zone_spread(me, OBJ, self.inside, self.nodes)
        self.assertTrue(got)
        for i in got:
            d = math.hypot(self.nodes[i][0], self.nodes[i][2])
            self.assertTrue(bots.ZONE_RING_NEAR <= d <= bots.ZONE_RING_FAR, d)

    def test_inside_apart_from_mates(self):
        me = self.mates([[0, 0, 0]])
        got = bots._zone_spread(me, OBJ, self.inside, self.nodes)
        self.assertTrue(set(got) <= set(self.inside))
        for i in got:
            self.assertGreaterEqual(math.hypot(self.nodes[i][0], self.nodes[i][2]), bots.ZONE_APART)

    def test_enemies_dont_count(self):
        me = self.mates([[0, 0, 0], [100, 0, 0], [0, 0, 200]])
        for b in bots._STATE["bots"].values():
            b["team"] = 0
        self.assertEqual(bots._zone_spread(me, OBJ, self.inside, self.nodes), self.inside)


if __name__ == "__main__":
    unittest.main()
