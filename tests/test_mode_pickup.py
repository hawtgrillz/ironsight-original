# SPDX-License-Identifier: AGPL-3.0-only
"""Team Sniper / Shotgun / Pistol TDM: a dropped gun of another kind can't be picked up
(login_flow._mode_pickup_refused; Dec 16, a player: an HK416 in Team Sniper)."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class ModePickup(unittest.TestCase):
    def setUp(self):
        saved = (lf.match_settings, bots._STATE.get("role_mode"), dict(bots._WEAPON_DROPS))
        self.addCleanup(self.restore, saved)
        base = dict(saved[0]())
        base["pickup_mode_kit_only"] = True
        lf.match_settings = lambda: base
        self.base = base

    def restore(self, saved):
        lf.match_settings = saved[0]
        bots._STATE["role_mode"] = saved[1]
        bots._WEAPON_DROPS.clear()
        bots._WEAPON_DROPS.update(saved[2])

    def drop(self, obj, gun):
        bots._WEAPON_DROPS[obj] = struct.pack("<HHQ", gun, 0, 0)
        return b"\xb3" + struct.pack("<I", obj)

    def test_team_sniper_refuses_a_rifle(self):
        bots._STATE["role_mode"] = 61
        self.assertTrue(lf._mode_pickup_refused(self.drop(990001, 16)))      # HK416

    def test_team_sniper_takes_a_bolt_rifle(self):
        bots._STATE["role_mode"] = 61
        self.assertFalse(lf._mode_pickup_refused(self.drop(990002, 112)))    # DSR-1

    def test_other_modes_take_anything(self):
        bots._STATE["role_mode"] = 1
        self.assertFalse(lf._mode_pickup_refused(self.drop(990003, 16)))

    def test_switch_off(self):
        bots._STATE["role_mode"] = 61
        self.base["pickup_mode_kit_only"] = False
        self.assertFalse(lf._mode_pickup_refused(self.drop(990004, 16)))

    def test_not_a_gun_drop(self):
        bots._STATE["role_mode"] = 61
        self.assertFalse(lf._mode_pickup_refused(b"\xb3" + struct.pack("<I", 990099)))


if __name__ == "__main__":
    unittest.main()
