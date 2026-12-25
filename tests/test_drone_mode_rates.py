# SPDX-License-Identifier: AGPL-3.0-only
"""A mode's own drone charging (Nov 15): gamemode_cyb.lua charges a point every 150 ms, ours used
gamemode_common's 600 / 420. login_flow._drone_mode_rates, drones.MS_MODE."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import drones, login_flow as lf  # noqa: E402


class ModeRates(unittest.TestCase):
    def setUp(self):
        self.addCleanup(drones.MS_MODE.clear)

    def test_cyborg_charges_at_its_scripts_rate(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            lf._drone_mode_rates(54)
            self.assertEqual(drones.MS_MODE, {1: 150.0, 0: 150.0})
            lf._drone_mode_rates(1)                                  # Team Deathmatch: common's
            self.assertEqual(drones.MS_MODE, {})
        with mock.patch.object(lf, "match_settings", lambda: {"drone_mode_rates": False}):
            lf._drone_mode_rates(54)
            self.assertEqual(drones.MS_MODE, {})

    def test_points_come_faster(self):
        ent = 0x6E01
        self.addCleanup(drones._P.pop, ent, None)
        drones.join(ent, [(17, 0xFFFF, 0), None, None], now=100.0)
        slow = drones.points(ent, 0, now=130.0)[0]
        drones.MS_MODE.update({0: 150.0, 1: 150.0})
        fast = drones.points(ent, 0, now=130.0)[0]
        self.assertGreater(fast, slow)


if __name__ == "__main__":
    unittest.main()
