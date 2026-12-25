# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 16, a player (Tower): a report. Tower's gift box spot was on the turning
centre, whose floor goes down 221 cm with each press; it now lies on the main floor, off the centre
(hazards.CENTRES' sight grid covers |x|, |z| < 900). "snowball_gift_box_tower_centre" brings the old spot back."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sightline_dev import giftbox  # noqa: E402

TOWER = 1019


class TowerSpot(unittest.TestCase):
    def tearDown(self):
        giftbox.reset()

    def test_off_the_turning_centre(self):
        giftbox.reset(True, TOWER)
        x, _y, z = giftbox.spot(TOWER)
        self.assertFalse(abs(x) < 900 and abs(z) < 900)

    def test_the_setting_brings_the_centre_back(self):
        giftbox.reset(True, TOWER, tower_centre=True)
        self.assertEqual(giftbox.spot(TOWER), giftbox.TOWER_CENTRE_SPOT)

    def test_station_unchanged(self):
        giftbox.reset(True, 1024)
        self.assertEqual(giftbox.spot(1024), (250.0, 646.0, 90.0))


if __name__ == "__main__":
    unittest.main()
