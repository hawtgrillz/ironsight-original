# SPDX-License-Identifier: AGPL-3.0-only
"""A drone's or walker's own gun never lies on the ground as a pickup (Nov 19: the Takeover Metal Reaper's Microgun could be picked up but never
fired, and it gave the picker the Reaper's sprint): bots.weapon_drop with
"no_vehicle_gun_drops"."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

VICTIM = 0x2345


class VehicleGunDrops(unittest.TestCase):
    def setUp(self):
        keys = ("weapon_entry_hook", "drop_broadcast", "no_weapon_drops", "no_vehicle_gun_drops")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        self.addCleanup(setattr, bots, "WEAPON_DROPS", bots.WEAPON_DROPS)
        bots.WEAPON_DROPS = True
        timers = list(bots._STATE.get("timers", []))
        self.addCleanup(lambda: bots._STATE.__setitem__("timers", timers))
        self.addCleanup(bots._WEAPON_DROPS.clear)
        self.addCleanup(bots._DROP_POS.clear)
        self.addCleanup(bots._DROP_AMMO.clear)
        bots._STATE["drop_broadcast"] = None
        bots._STATE["no_weapon_drops"] = False
        self.gun = 9101
        bots._STATE["weapon_entry_hook"] = lambda v: struct.pack("<HHQ", self.gun, 0xFFFF, 0) + bytes(5)

    def drop(self):
        return bots.weapon_drop(VICTIM, pos=(100.0, 0.0, 100.0))

    def test_the_reaper_microgun_stays_off_the_ground(self):
        bots._STATE["no_vehicle_gun_drops"] = True
        self.assertEqual(self.drop(), [])

    def test_off_by_default(self):
        bots._STATE["no_vehicle_gun_drops"] = False
        self.assertEqual(len(self.drop()), 1)

    def test_a_soldiers_gun_still_drops(self):
        bots._STATE["no_vehicle_gun_drops"] = True
        self.gun = 5
        self.assertEqual(len(self.drop()), 1)


if __name__ == "__main__":
    unittest.main()
