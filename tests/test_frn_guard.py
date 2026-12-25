# SPDX-License-Identifier: AGPL-3.0-only
"""Front Line: EDEN's bots hold around the point, one of them on it (Nov 5)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, frn  # noqa: E402

OBJ = [0.0, 0.0, 0.0]
# nav nodes every 2 m on a line out from the point
NODES = [[200.0 * k, 0.0, 0.0] for k in range(0, 15)]


class GuardRing(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("bots", "objective_guard")}
        self.addCleanup(lambda: bots._STATE.update(self.saved))
        bots._STATE["bots"] = {0x2001: {"team": 1, "hp": 100}, 0x2002: {"team": 1, "hp": 100},
                               0x2003: {"team": 0, "hp": 100}}
        bots._STATE["objective_guard"] = dict(frn.GUARD, at=OBJ)

    def ring(self, ent):
        return bots._guard_ring(bots._STATE["bots"][ent], OBJ, NODES)

    def test_one_defender_on_the_point_the_others_around_it(self):
        self.assertEqual(self.ring(0x2001), [])                     # the first: onto the point
        ring = self.ring(0x2002)
        self.assertTrue(ring)
        for i in ring:
            self.assertTrue(frn.GUARD["near"] <= math.hypot(NODES[i][0], NODES[i][2]) <= frn.GUARD["far"])
        self.assertEqual(self.ring(0x2003), [])                     # attackers go for the point

    def test_a_dead_holder_hands_over(self):
        bots._STATE["bots"][0x2001]["hp"] = 0
        self.assertEqual(self.ring(0x2002), [])

    def test_another_objective_ignores_the_guard(self):
        self.assertEqual(bots._guard_ring(bots._STATE["bots"][0x2002], [500.0, 0.0, 0.0], NODES), [])

    def test_front_line_sets_and_clears_it(self):
        saved = dict(frn.S)
        self.addCleanup(lambda: (frn.S.clear(), frn.S.update(saved)))
        frn.S.clear()
        frn.S.update(map=1021)
        frn._objective("a")
        g = bots._STATE["objective_guard"]
        self.assertEqual((g["team"], g["inside"], g["at"]), (frn.DEFENCE, 1, frn.zone_centre("a")))
        frn._objective(None)
        self.assertIsNone(bots._STATE["objective_guard"])


if __name__ == "__main__":
    unittest.main()
