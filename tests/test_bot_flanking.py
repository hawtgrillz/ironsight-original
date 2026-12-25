# SPDX-License-Identifier: AGPL-3.0-only
"""Bots spread out and flank (Nov 26, Mart TDM: bots took the same route after respawning, all
stopped at the same enemy, no flanking). bots._flank_goal picks a spot to one side of the enemy, away from the
teammates' side and spots."""
import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Flank(unittest.TestCase):
    def setUp(self):
        saved_nav, saved_bots = dict(bots._NAV), dict(bots._STATE["bots"])
        had = "bot_flanking" in bots._STATE
        old = bots._STATE.get("bot_flanking")

        def restore():
            bots._NAV.clear(); bots._NAV.update(saved_nav)
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_bots)
            if had:
                bots._STATE["bot_flanking"] = old
            else:
                bots._STATE.pop("bot_flanking", None)
        self.addCleanup(restore)
        # a 41 x 41 grid of nav points 100 cm apart, around (0, 0)
        nodes = [[x * 100.0, 0.0, z * 100.0] for x in range(-20, 21) for z in range(-20, 21)]
        bots.set_nav({"nodes": nodes, "edges": [[] for _ in nodes]})
        bots._STATE["bots"].clear()
        self.enemy = [0.0, 0.0, 0.0]

    def bot(self, ent, team, pos, **kw):
        b = {"team": team, "hp": 100, "pos": list(pos), "path": []}
        b.update(kw)
        bots._STATE["bots"][ent] = b
        return b

    def test_a_spot_off_the_teammates_side(self):
        # two teammates come at the enemy from the east (+x)
        self.bot(1, 0, (1200.0, 0.0, 0.0), target=99)
        self.bot(2, 0, (1200.0, 0.0, 300.0), target=99)
        me = self.bot(3, 0, (1500.0, 0.0, 0.0))
        i = bots._flank_goal(me, self.enemy, random=random.Random(1))
        n = bots._NAV["nodes"][i]
        d = math.hypot(n[0], n[2])
        self.assertTrue(bots.FLANK_RANGE[0] <= d <= bots.FLANK_RANGE[1])
        base = math.atan2(150.0, 1200.0)                                 # the teammates' side, from the enemy
        ang = abs(math.degrees((math.atan2(n[2], n[0]) - base + math.pi) % (2 * math.pi) - math.pi))
        self.assertGreaterEqual(ang, bots.FLANK_ANGLE)                    # not from their side
        for m in (bots._STATE["bots"][1], bots._STATE["bots"][2]):
            self.assertGreaterEqual(math.hypot(n[0] - m["pos"][0], n[2] - m["pos"][2]), bots.FLANK_APART)

    def test_the_enemy_team_isnt_counted(self):
        self.bot(1, 1, (1200.0, 0.0, 0.0))
        me = self.bot(3, 0, (1500.0, 0.0, 0.0))
        self.assertEqual(bots._mates(me), [])

    def test_nothing_fits(self):
        bots.set_nav({"nodes": [[0.0, 0.0, 0.0]], "edges": [[]]})
        me = self.bot(3, 0, (1500.0, 0.0, 0.0))
        self.assertIsNone(bots._flank_goal(me, self.enemy))

    def test_setting(self):
        bots.set_extras({"bot_flanking": False})
        self.assertFalse(bots._flank_on())
        bots.set_extras({})
        self.assertTrue(bots._flank_on())


if __name__ == "__main__":
    unittest.main()
