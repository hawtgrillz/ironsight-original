# SPDX-License-Identifier: AGPL-3.0-only
"""A car's blast comes from the car (Nov 21): a shot car went off at the last bullet's
point on the shooter's side, and the wall check from there ran through the car
itself to everyone behind it. match_settings "car_blast_from_car"."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

CARS = json.load(open(lf.MAP_CARS_PATH))["maps"]
MP, KHEX = next((mp, k) for mp, keys in sorted(CARS.items()) for k in sorted(keys) if len(keys[k]) == 1)
X0, X1, Y0, Y1, Z0, Z1 = CARS[MP][KHEX][0]
CX, CZ = (X0 + X1) / 2.0, (Z0 + Z1) / 2.0


class CarBlastOrigin(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        for name, value in (("current_map", lambda: int(MP)), ("match_settings", lambda: dict(self.settings))):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.saved_bots = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(self.saved_bots)))
        bots._STATE["bots"].clear()
        # an enemy bot 1.5 m past the car's far side (the shooter is on the near side)
        self.bot = {"hp": 100.0, "team": 0, "pos": [CX, float(Y0), Z1 + 150.0], "id": b"\x01\x02\x03\x04"}
        bots._STATE["bots"][0x7777] = self.bot
        self.starts = []

        def los(a, b, rise_a=0.0, rise_b=()):
            self.starts.append(tuple(a))
            return a[1] > Y1            # the car's body blocks anything starting at or under its top
        patcher = mock.patch.object(bots, "line_of_sight", los)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hit_point = (CX, (Y0 + Y1) / 2.0, Z0)   # the shooter's side

    def blow(self):
        return lf.barrel_blast(0x401, self.hit_point, 21, key=bytes.fromhex(KHEX))

    def test_as_before_the_far_side_is_spared(self):
        self.blow()
        self.assertEqual(self.bot["hp"], 100.0)

    def test_from_the_car_the_far_side_is_hit(self):
        self.settings["car_blast_from_car"] = True
        out = self.blow()
        self.assertLess(self.bot["hp"], 100.0)
        self.assertTrue(any(m[:1] == b"\xbf" for m in out))

    def test_the_shape(self):
        car = lf._car_shape(bytes.fromhex(KHEX))
        self.assertEqual(car["centre"], (CX, float(Y0), CZ))
        self.assertEqual(car["los"][1], float(Y1) + lf.CAR_LOS_RISE)
        self.assertIsNone(lf._car_shape(bytes(8)))


if __name__ == "__main__":
    unittest.main()
