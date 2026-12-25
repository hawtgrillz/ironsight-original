# SPDX-License-Identifier: AGPL-3.0-only
"""A knife chase's last bit off the paths (Dec 18; bots._knife_swing / _knife_leg_step, match
setting "bot_knife_last_leg", off by default). Island Melee and Airport Boxing: knife bots stood a minute on the path
point nearest the player they chased, 2.5-2.9 m from them, never closing the rest; Gas Station Boxing 4.0 m."""
from pathlib import Path
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class FlatGrid:
    """A sight grid stub: a floor at y 0 everywhere but where `holes` say, a wall across x == wall_x (if any)."""
    def __init__(self, wall_x=None, holes=()):
        self.wall_x, self.holes = wall_x, holes

    def clear(self, a, b, skip_a=30.0, skip_b=30.0):
        if self.wall_x is None:
            return True
        return not (min(a[0], b[0]) < self.wall_x < max(a[0], b[0]))

    def floor_below(self, x, y, z, depth):
        if any(x0 <= x <= x1 for x0, x1 in self.holes):
            return None
        return 0.0 if y >= 0.0 and y - depth <= 0.0 else None


NODES = [[0.0, 0.0, 0.0], [500.0, 0.0, 0.0]]


class KnifeLastLeg(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("sight3d", "knife_last_leg")}
        self.nav = dict(bots._NAV)
        bots._NAV["nodes"] = [list(n) for n in NODES]
        bots._NAV["edges"] = [[1], [0]]

    def tearDown(self):
        bots._STATE.update(self.saved)
        bots._NAV.clear()
        bots._NAV.update(self.nav)

    def test_route_end(self):
        bot = {"pos": [10.0, 0.0, 0.0]}
        self.assertTrue(bots._at_route_end(bot, []))
        self.assertTrue(bots._at_route_end(bot, [0]))           # its one point is where it stands
        self.assertFalse(bots._at_route_end(bot, [1]))          # a point still to walk to
        self.assertFalse(bots._at_route_end(bot, [0, 1]))

    def test_leg_ok(self):
        bots._STATE["sight3d"] = FlatGrid()
        self.assertTrue(bots._knife_leg_ok([0.0, 0.0, 0.0], [290.0, 0.0, 0.0]))
        self.assertTrue(bots._knife_leg_ok([0.0, 0.0, 0.0], [400.0, 10.0, 50.0]))      # Gas Station: 4.0 m
        self.assertFalse(bots._knife_leg_ok([0.0, 0.0, 0.0], [700.0, 0.0, 0.0]))       # past KNIFE_LEG_MAX_CM
        self.assertFalse(bots._knife_leg_ok([0.0, 0.0, 0.0], [200.0, 150.0, 0.0]))     # up a floor
        bots._STATE["sight3d"] = FlatGrid(wall_x=100.0)
        self.assertFalse(bots._knife_leg_ok([0.0, 0.0, 0.0], [290.0, 0.0, 0.0]))       # a wall between
        bots._STATE["sight3d"] = FlatGrid(holes=((120.0, 180.0),))
        self.assertFalse(bots._knife_leg_ok([0.0, 0.0, 0.0], [290.0, 0.0, 0.0]))       # a gap in the floor
        bots._STATE["sight3d"] = None
        self.assertFalse(bots._knife_leg_ok([0.0, 0.0, 0.0], [290.0, 0.0, 0.0]))

    def test_leg_measured_over_the_floor(self):
        # (Hideout: the player's reported spot 54 cm under the floor there) clear() is asked over each end's floor
        asked = []

        class G(FlatGrid):
            def clear(self, a, b, skip_a=30.0, skip_b=30.0):
                asked.append((a[1], b[1]))
                return True
        bots._STATE["sight3d"] = G()
        self.assertTrue(bots._knife_leg_ok([0.0, 0.0, 0.0], [250.0, -54.0, 0.0]))
        self.assertEqual(asked, [(60.0, 60.0), (120.0, 120.0)])

    def test_leg_step_walks_and_stops_in_reach(self):
        bots._STATE["sight3d"] = FlatGrid()
        bot = {"pos": [0.0, 0.0, 0.0]}
        bots._knife_leg_step(bot, [290.0, 0.0, 0.0], 0.2)
        self.assertAlmostEqual(bot["pos"][0], bots.BOT_RUN_SPEED * 0.2, delta=0.5)
        self.assertTrue(bot["moving"])
        for _ in range(20):
            bots._knife_leg_step(bot, [290.0, 0.0, 0.0], 0.2)
        self.assertAlmostEqual(290.0 - bot["pos"][0], bots.KNIFE_REACH * 0.6, delta=0.5)
        self.assertLess(290.0 - bot["pos"][0], bots.KNIFE_REACH)
        self.assertFalse(bot["moving"])

    def _swing(self, on):
        bots._STATE["sight3d"] = FlatGrid()
        bots._STATE["knife_last_leg"] = on
        bot = {"pos": [0.0, 0.0, 0.0], "melee_on": 9, "melee_since": 0.0, "path": []}
        with mock.patch.object(bots, "_melee_only", return_value=True), \
                mock.patch.object(bots, "_melee_route", return_value=[0]), \
                mock.patch.object(bots, "_trigger"), \
                mock.patch.object(bots, "_STATE", dict(bots._STATE, knife=True)):
            bots._STATE["knife_last_leg"] = on
            bots._knife_swing(1, bot, "player", 9, [290.0, 0.0, 0.0], 100.0, [])
        return bot

    def test_swing_sets_the_leg_only_with_the_setting(self):
        on = self._swing(True)
        self.assertEqual(on["path"], [])
        self.assertEqual(on["knife_leg"][0], [290.0, 0.0, 0.0])
        off = self._swing(False)
        self.assertEqual(off["path"], [0])
        self.assertNotIn("knife_leg", off)

    def test_it_walks_all_the_way(self):
        # (Dec 23, Cyborg on Station) 60 cm along the way it turned back to its path point, to and fro, never in reach
        bots._STATE["sight3d"] = FlatGrid()
        bot = {"pos": [0.0, 0.0, 0.0], "melee_on": 9, "melee_since": 0.0, "path": []}
        tpos, now = [290.0, 0.0, 0.0], 100.0
        with mock.patch.object(bots, "_melee_only", return_value=True), mock.patch.object(bots, "_trigger"), \
                mock.patch.object(bots, "_melee_route", return_value=[0]), \
                mock.patch.object(bots, "_STATE", dict(bots._STATE, knife=True, knife_last_leg=True)):
            for _ in range(60):
                now += 1 / 30
                bots._knife_swing(1, bot, "player", 9, tpos, now, [])
                if bot.get("knife_leg"):
                    bots._knife_leg_step(bot, tpos, 1 / 30)
                else:
                    break
            self.assertLess(290.0 - bot["pos"][0], bots.KNIFE_REACH)
            # a leg left long ago is not taken up again away from the path
            bot = {"pos": [100.0, 0.0, 0.0], "melee_on": 9, "melee_since": 0.0, "path": [], "knife_leg": (tpos, now - 5)}
            bots._knife_swing(1, bot, "player", 9, tpos, now, [])
            self.assertEqual(bot["path"], [0])

    def test_it_keeps_its_route_half_way_along_a_leg(self):
        # (Dec 23, Cloud 9) from half way the nearest point was another one, whose route started back the way it came
        bots._NAV["nodes"] = [[0.0, 0.0, 0.0], [600.0, 0.0, 0.0], [300.0, 0.0, 200.0], [900.0, 0.0, 0.0]]
        bots._NAV["edges"] = [[1, 2], [0, 3], [0], [1]]
        t, clock = [900.0, 0.0, 0.0], [100.0]
        with mock.patch.object(bots, "_STATE", dict(bots._STATE, sight3d=None, melee_keep_route=False)), \
                mock.patch.object(bots.time, "monotonic", lambda: clock[0]):
            bot = {"pos": [290.0, 0.0, 60.0], "path": [1, 3]}
            self.assertEqual(bots._melee_route(bot, t)[0], 0)               # as before: back to the start
            bots._STATE["melee_keep_route"] = True
            self.assertEqual(bots._melee_route(bot, t), [1, 3])
            for x in (330.0, 380.0, 430.0):
                clock[0] += 0.9
                bot["pos"] = [x, 0.0, 50.0]
                self.assertEqual(bots._melee_route(bot, t), [1, 3])
            clock[0] += 1.1                                                  # no nearer for a second: worked out again
            self.assertNotEqual(bots._melee_route(dict(bot, pos=[290.0, 0.0, 60.0]), t), [1, 3])
            bot["path"] = [1]                                                # the enemy is near another point now
            self.assertNotEqual(bots._melee_route(bot, t), [1])

    def test_setting_default_off(self):
        saved = bots._STATE.get("knife_last_leg")
        try:
            bots.set_extras({})
            self.assertFalse(bots._STATE["knife_last_leg"])
            bots.set_extras({"bot_knife_last_leg": True})
            self.assertTrue(bots._STATE["knife_last_leg"])
        finally:
            bots.set_extras({})
            bots._STATE["knife_last_leg"] = saved


if __name__ == "__main__":
    unittest.main()
