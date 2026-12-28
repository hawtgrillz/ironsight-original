# SPDX-License-Identifier: AGPL-3.0-only
"""A bot doesn't stand on the floor above from one moment to the next ("bot_no_up_jumps", off unless set; Dec 27)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class Grid:
    """Floors as (x0, x1, y); a point sees the highest one under it."""

    def __init__(self, *floors):
        self.floors = floors

    def floor_below(self, x, y, z, depth):
        found = [f for x0, x1, f in self.floors if x0 <= x <= x1 and y - depth <= f <= y]
        return max(found) if found else None


class NoUpJumps(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bots._STATE, {"no_up_jumps": True, "fall_time": False, "ladders": False, "elevators": None,
                                                "point_hold": False, "finished": False, "paused": False, "ladder_cols": None,
                                                "walk_clear_start": True, "settle": True, "sight3d": None}),
                  mock.patch.object(bots, "is_live", lambda *a: True),
                  mock.patch.object(bots, "_walk_clear", lambda a, b: False),
                  mock.patch.object(bots, "_danger_ahead", lambda *a: False)):
            p.start()
            self.addCleanup(p.stop)

    def nav(self, *nodes):
        p = mock.patch.dict(bots._NAV, {"nodes": [list(map(float, n)) for n in nodes], "edges": [[] for _ in nodes]})
        p.start()
        self.addCleanup(p.stop)

    # a route's start
    def test_it_starts_on_its_own_floor(self):
        bots._STATE["sight3d"] = Grid()
        self.nav((0, 390, 0), (900, 0, 0), (2000, 0, 0))              # right overhead; along the floor
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 1)
        bots._STATE["no_up_jumps"] = False
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 0)       # as before

    def test_a_step_up_a_ladder_and_a_lift_stay(self):
        bots._STATE["sight3d"] = Grid()
        self.nav((0, 140, 0), (900, 0, 0))
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 0)
        self.nav((0, 390, 0), (900, 0, 0))
        bots._STATE["ladder_cols"] = [(0.0, 0.0, 0.0, 390.0)]
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 0)
        bots._STATE["ladder_cols"] = None
        bots._STATE["elevators"] = [{"b": 1, "t": 0}]
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 0)

    def test_nowhere_else_to_start(self):
        bots._STATE["sight3d"] = Grid()
        self.nav((0, 390, 0), (900, 420, 0))
        self.assertEqual(bots._start_node([20.0, 0.0, 0.0]), 0)

    # on the way down under a floor
    def under_the_floor(self):
        self.nav((0, 351, 0), (600, 21, 0))
        bots._STATE["sight3d"] = Grid((-100, 700, 21.0), (150, 260, 351.0))
        b = {"pos": [140.0, 38.0, 0.0], "seg_y": 351.0, "path": [1], "last": 0.0, "yaw": 0, "team": 0, "hp": 100.0}
        bots._advance(b, 0.1)
        return b["pos"][1]

    def test_going_down_it_stays_down(self):
        self.assertLessEqual(self.under_the_floor(), 38.0)
        bots._STATE["no_up_jumps"] = False
        self.assertEqual(self.under_the_floor(), 351.0)               # as before

    def test_going_down_steps_still_follows_the_floor(self):
        self.nav((0, 300, 0), (600, 0, 0))
        bots._STATE["sight3d"] = Grid((-100, 300, 300.0), (300, 700, 0.0))
        b = {"pos": [0.0, 300.0, 0.0], "seg_y": 300.0, "path": [1], "last": 0.0, "yaw": 0, "team": 0, "hp": 100.0}
        seen = []
        for i in range(1, 40):
            bots._advance(b, i * 0.05)
            seen.append((b["pos"][0], b["pos"][1]))
            if not b["path"]:
                break
        self.assertTrue(all(y == 300.0 for x, y in seen if x < 290))
        self.assertTrue(all(y == 0.0 for x, y in seen if x > 310))

    # in a lift's car
    def test_a_rider_stays_in_the_car(self):
        bots._STATE.update(sight3d=Grid((-100, 100, 0.0)), elevators=[{"b": 0, "t": 1}])
        self.nav((0, 0, 0), (0, 700, 0))
        rider = lambda: {"pos": [0.0, 400.0, 0.0], "elev": {"to": 1, "way": "up", "t0": 0.0}}  # noqa: E731
        with mock.patch.object(bots, "_on_walked_floor", lambda *a: False):
            b = rider()
            self.assertFalse(bots._settle(b, 1.0))
            self.assertEqual(b["pos"][1], 400.0)
            b.pop("elev")                                               # out of it, over the drop: it comes down
            self.assertTrue(bots._settle(b, 1.2))
            bots._STATE["no_up_jumps"] = False
            b = rider()
            bots._settle(b, 1.0)
            self.assertLess(b["pos"][1], 400.0)                         # as before


if __name__ == "__main__":
    unittest.main()
