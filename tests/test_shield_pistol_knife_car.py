# SPDX-License-Identifier: AGPL-3.0-only
"""the owner, Nov 22: the Ballistic Shield's handgun as a Desert Eagle
("shield_pistol_deagle"), and the explosive knife harder on cars
("car_blast_weapon_damage")."""
import json
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402


class ShieldPistol(unittest.TestCase):
    def setUp(self):
        saved = bots._STATE.get("shield_pistol_deagle")
        self.addCleanup(bots._STATE.__setitem__, "shield_pistol_deagle", saved)

    def test_off_is_the_tac_ops_copy(self):
        bots._STATE["shield_pistol_deagle"] = False
        self.assertEqual(bots.gun_damage(210, 2, 100.0), 40.0)
        self.assertEqual(bots.gun_damage(210, 2, 5000.0), 25.0)

    def test_on_hits_as_the_desert_eagle(self):
        bots._STATE["shield_pistol_deagle"] = True
        for part, dist in ((0, 100.0), (2, 800.0), (5, 1200.0), (2, 5000.0)):
            self.assertEqual(bots.gun_damage(210, part, dist), bots.gun_damage(185, part, dist))
        self.assertEqual(bots.GUNS[210]["damage"], 40.0)      # the table itself untouched


class KnifeOnCars(unittest.TestCase):
    def setUp(self):
        for name in ("current_map", "barrel_blast", "match_settings"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        lf.barrel_blast = lambda shooter, at, gun=None, key=None: [b"BOOM"]
        self.settings = {}
        saved_ms = lf.match_settings
        lf.match_settings = lambda: dict(saved_ms(), **self.settings)
        cars = json.load(open(lf.MAP_CARS_PATH))["maps"]
        mults = json.load(open(lf.CAR_BLAST_PATH))
        for mp, keys in sorted(mults["maps"].items()):
            for k, m in sorted(keys.items()):
                if m == 1 and k in cars.get(mp, {}):
                    self.mp, self.k, box = mp, k, cars[mp][k][0]
                    break
            else:
                continue
            break
        x0, x1, y0, y1, z0, z1 = box
        self.at = ((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0)
        lf.current_map = lambda: int(self.mp)

    def hp(self, out):
        key = bytes.fromhex(self.k)
        for m in out:
            for j in range(1, len(m) - 15, 16):
                if m[:1] == b"\x9d" and m[j:j + 8] == key:
                    return struct.unpack_from("<f", m, j + 8)[0]

    def test_raised(self):
        start = lf.static_start_hp(bytes.fromhex(self.k))
        self.assertEqual(self.hp(lf.blast_cars(1, self.at, {"weapon": 254}, None)), start - 125)
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        self.settings["car_blast_weapon_damage"] = {"254": 200}
        self.assertEqual(self.hp(lf.blast_cars(1, self.at, {"weapon": 254}, None)), start - 200)


if __name__ == "__main__":
    unittest.main()
