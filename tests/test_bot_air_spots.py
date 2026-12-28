# SPDX-License-Identifier: AGPL-3.0-only
"""A bot that stops in the air off Dam's roof comes down ("bot_air_spots_fall", off unless set; Dec 27)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

SPOT = [680.0, 859.0, 968.0]


class Grid:
    def __init__(self, y):
        self.y = y

    def floor_below(self, x, y, z, depth):
        return self.y if y - depth <= self.y <= y else None


class AirSpots(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bots._STATE, {"air_spots_fall": True, "map_name": "dam", "sight3d": Grid(412.0), "settle": True,
                                                "elevators": None}),
                  mock.patch.dict(bots._NAV, {"nodes": [list(SPOT)], "edges": [[]]}),
                  mock.patch.object(bots, "_movers", lambda: []),
                  mock.patch.object(bots, "_on_walked_floor", lambda pos: True)):
            p.start()
            self.addCleanup(p.stop)

    def ends_at(self, pos):
        b = {"pos": list(pos), "path": [0], "hp": 100.0}
        for i in range(1, 30):
            bots._settle(b, i * 0.1)
        return b["pos"][1], b["path"]

    def test_it_comes_down_and_plans_anew(self):
        self.assertEqual(self.ends_at(SPOT), (412.0, []))

    def test_off_as_before(self):
        bots._STATE["air_spots_fall"] = False
        self.assertEqual(self.ends_at(SPOT), (859.0, [0]))

    def test_nowhere_else(self):
        self.assertEqual(self.ends_at([-650.0, 859.0, -600.0]), (859.0, [0]))      # another place on Dam
        bots._STATE["map_name"] = "mart"
        self.assertEqual(self.ends_at(SPOT), (859.0, [0]))

    def test_a_floor_near_enough_holds(self):
        bots._STATE["sight3d"] = Grid(700.0)
        self.assertEqual(self.ends_at(SPOT), (859.0, [0]))


if __name__ == "__main__":
    unittest.main()
