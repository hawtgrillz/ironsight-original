# SPDX-License-Identifier: AGPL-3.0-only
"""Cars start at 1000 HP (900 for the small ones), as on the official servers
(Oct 23); glass and the rest at 100."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow  # noqa: E402

AK = 5          # gun_damage: 30 a hit


def hit(key: bytes, weapon: int = AK) -> bytes:
    return b"\x9d" + struct.pack("<I", 0x4B1) + key + struct.pack("<H", weapon) + bytes(28)


class CarHP(unittest.TestCase):
    def setUp(self):
        login_flow._MAP_OVERRIDE["map"] = 1016
        login_flow._STATIC.clear()

    def tearDown(self):
        login_flow._MAP_OVERRIDE.pop("map", None)
        login_flow._STATIC.clear()

    def hp_after(self, key: bytes, n: int) -> float:
        out = []
        for _ in range(n):
            out += login_flow.static_hit(hit(key))
        return struct.unpack_from("<f", out[-1], 9)[0] if out else None

    def test_a_car_takes_many_bullets(self):
        car = bytes.fromhex("000000df3649c460")           # Iron Works / map 1016 car (official: 992 after a hit)
        self.assertEqual(login_flow.static_start_hp(car), 1000.0)
        self.assertGreater(self.hp_after(car, 4), 0.0)
        self.assertEqual(self.hp_after(car, 30), 0.0)      # 34 hits of 30 in all

    def test_other_objects_stay_at_100(self):
        glass = bytes.fromhex("0000001234567851")
        self.assertEqual(login_flow.static_start_hp(glass), 100.0)
        self.assertEqual(self.hp_after(glass, 4), 0.0)

    def test_a_grenade_takes_a_car_at_once(self):
        # Nov 13, a player's report. Official: every
        # explosive 9d left the object at 0 HP (21 cars among 40)
        car = bytes.fromhex("000000df3649c460")
        out = login_flow.static_hit(hit(car, 220))                  # FRAG_GRENADE
        self.assertEqual(struct.unpack_from("<f", out[0], 9)[0], 0.0)
        login_flow._STATIC.clear()
        out = login_flow.static_hit(hit(car, 9114))                 # Striker missile
        self.assertEqual(struct.unpack_from("<f", out[0], 9)[0], 0.0)

    def test_a_carried_flag_is_no_explosive(self):
        car = bytes.fromhex("000000df3649c460")
        out = login_flow.static_hit(hit(car, 211))
        self.assertGreater(struct.unpack_from("<f", out[0], 9)[0], 0.0)

    def test_the_table_is_per_map(self):
        login_flow._MAP_OVERRIDE["map"] = 1001
        self.assertEqual(login_flow.static_start_hp(bytes.fromhex("000000df3649c460")), 71.0)   # a window (kind 0x60) there


class DowntownCars(unittest.TestCase):
    """Downtown (Front Line) has no official recordings, so no car had an HP
    on file: every one started at 100, a Butterfly stab destroyed it, and it
    never blew up (Nov 5). Its cars get their models' HP
    (tools/static_hp_cars.py: topcar 1000, car_v04 900)."""

    def setUp(self):
        login_flow._MAP_OVERRIDE["map"] = 1021
        login_flow._STATIC.clear()

    def tearDown(self):
        login_flow._MAP_OVERRIDE.pop("map", None)
        login_flow._STATIC.clear()

    def test_the_stabbed_cars_are_cars(self):
        for key in ("0000745a3749c470", "00007c5b3749c470", "00007cdc3649c470", "000088dc3649c470"):
            car = bytes.fromhex(key)
            self.assertEqual(login_flow.static_start_hp(car), 1000.0)
            self.assertTrue(login_flow.explodes(car))
        self.assertEqual(login_flow.static_start_hp(bytes.fromhex("000078e23649c470")), 900.0)   # car_v04

    def test_a_knife_stab_does_not_destroy_one(self):
        car = bytes.fromhex("0000745a3749c470")
        out = login_flow.static_hit(hit(car, 208))                 # ButterflyKnife
        self.assertEqual(struct.unpack_from("<f", out[0], 9)[0], 900.0)
        self.assertEqual(len(out), 1)                              # no blast yet


if __name__ == "__main__":
    unittest.main()
