# SPDX-License-Identifier: AGPL-3.0-only
"""Bots take a cable car or gondola only from the station it stands at, and wait 10 s at most (Dec 21;
"bot_car_ride_near", with bot_car_ride)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import hazards, login_flow as lf, map_triggers as mt, sight3d  # noqa: E402


class CarNear(unittest.TestCase):
    CFG = {"car": True, "b": 10, "t": 11, "object": b"x" * 8, "up_ride": (0.0, 15.0), "down_ride": (0.0, 15.0),
           "up_open": 15.3, "down_open": 15.3}

    def links(self, move, now, **kw):
        with mock.patch.object(mt, "object_move", lambda m, o: move):
            return hazards.car_ride_links(1005, [self.CFG], now, **kw)

    def test_only_from_the_station_the_car_stands_at(self):
        self.assertEqual(self.links((0, None), 50.0, far_end=True), {(11, 10)})          # at A: B's side can't take it
        self.assertEqual(self.links((1, 100.0), 120.0, far_end=True), {(10, 11)})        # at B: A's side can't
        self.assertEqual(self.links((1, 100.0), 105.0, far_end=True), {(10, 11), (11, 10)})   # moving: nobody
        self.assertEqual(self.links((1, 100.0), 120.0), set())                           # off: as before

    def test_the_wait_is_short(self):
        g = lf.map_nav("skypark")
        grid = sight3d.grid_for("skypark")
        if grid is None:
            self.skipTest("no sight grid here")
        nodes = [list(n) for n in g["nodes"]]
        hazards._car_cache.clear()
        self.assertGreater(hazards.car_elevators(1005, nodes, grid)[0]["wait"], 30.0)
        self.assertEqual(hazards.car_elevators(1005, nodes, grid, near=True)[0]["wait"], hazards.CAR_NEAR_WAIT_S)


if __name__ == "__main__":
    unittest.main()
