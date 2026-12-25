# SPDX-License-Identifier: AGPL-3.0-only
"""Hide's (Discovery's) cable cars against their official riders (Dec 18; 13.rep and 44.rep,
the only two Hide recordings, 29 car runs; tools/cable_check.py). Riders who stayed on all run fit a straight line at
even speed from the run's mov_obj event (median -110 to +72 cm along over 1-27 s; flag 0 A to B, 1 B to A, as on Cloud
9). Bots ride from stops at the car's floor and walk on and off where players did:
- cable_a's riders stood at y 750 (A) and 890 (B), 42-45 cm over its F boxes' bottoms: its stops are there;
- three whole B to A rides on cable_b ended at its A station around (-2016, 801, 3493-3593): our way out there is
  within 1.5 m of each;
- riders walked into cable_b at its B station from the south-west, past (-2177, 549, -5881), (-2111, 549, -5936) and
  (-1938, 555, -5784): our way in there is within 1.2 m of that path."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import hazards, sight3d  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

RIDER_Y = {"cable_a": (750.0, 890.0), "cable_b": (802.0, 572.0)}      # boarding heights at A and B
CABLE_B_A_OFF = [(-2016, 801, 3493), (-2011, 802, 3593), (-2016, 801, 3585)]
CABLE_B_B_WALK_IN = [(-2177, 549, -5881), (-2111, 549, -5936), (-1938, 555, -5784)]


class HideRiders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("hide")
        grid = sight3d.grid_for("hide")
        if grid is None:
            raise unittest.SkipTest("no Hide sight grid here")
        hazards._car_cache.clear()
        cls.cfgs = {c["name"]: c for c in hazards.car_elevators(1016, [list(n) for n in g["nodes"]], grid)}

    def test_stops_at_the_riders_floor(self):
        for car in hazards.CARS["1016"]:
            for stop, y in zip(car["stops"], RIDER_Y[car["name"]]):
                self.assertLessEqual(abs(stop[1] - y), 15.0, car["name"])

    def test_bots_get_off_and_on_where_players_did(self):
        b = self.cfgs["cable_b"]
        for p in CABLE_B_A_OFF:
            self.assertLessEqual(math.dist(b["bottom_exit"], p), 150.0, p)
        self.assertLessEqual(min(math.dist(b["top_exit"], p) for p in CABLE_B_B_WALK_IN), 120.0)


if __name__ == "__main__":
    unittest.main()
