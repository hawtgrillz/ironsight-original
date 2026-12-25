# SPDX-License-Identifier: AGPL-3.0-only
"""Explosions damage the cars around them on the server (Nov 14): the official server took damage x M (within the
weapon's range_min) or damage_sub x M (out to max_range) off each car ~30 ms
after the blast, M 5 or 1 per car (car_blast.json); the game never reports
a blast on a car itself."""
import json
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

FRAG, FLASH = 220, 228
CARS = json.load(open(lf.MAP_CARS_PATH))["maps"]
MULTS = json.load(open(lf.CAR_BLAST_PATH))


def pick(mult):
    for mp, keys in sorted(MULTS["maps"].items()):
        for k, m in sorted(keys.items()):
            if m == mult and k in CARS.get(mp, {}):
                return mp, k, CARS[mp][k][0]
    raise AssertionError("no car with x%s" % mult)


def centre(box):
    x0, x1, y0, y1, z0, z1 = box
    return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0)


class CarBlast(unittest.TestCase):
    def setUp(self):
        for name in ("current_map", "barrel_blast", "match_settings"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        self.booms = []
        lf.barrel_blast = lambda shooter, at, gun=None, key=None: (self.booms.append((key, gun)), [b"BOOM"])[1]
        self.settings = {}
        saved_ms = lf.match_settings
        lf.match_settings = lambda: dict(saved_ms(), **self.settings)

    def on(self, mp):
        lf.current_map = lambda: int(mp)

    def hp_of(self, out, khex):
        key = bytes.fromhex(khex)
        for m in out:
            if m[:1] != b"\x9d":
                continue
            for j in range(1, len(m) - 15, 16):
                if m[j:j + 8] == key:
                    return struct.unpack_from("<f", m, j + 8)[0]
        return None

    def test_a_frag_on_a_car(self):
        mp, k, box = pick(5)
        self.on(mp)
        start = lf.static_start_hp(bytes.fromhex(k))
        out = lf.blast_cars(1, centre(box), {"weapon": FRAG, "thrower": 0x4B1}, None)
        self.assertEqual(self.hp_of(out, k), max(0.0, start - 750))
        # a second one, further off (past range_min, within max_range): damage_sub x 5
        x0, x1, y0, y1, z0, z1 = box
        out = lf.blast_cars(2, (x1 + 400.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0), {"weapon": FRAG}, None)
        hp = self.hp_of(out, k)
        if start - 750 > 0:
            self.assertEqual(hp, max(0.0, start - 750 - 165))

    def test_cars_that_take_one_x(self):
        mp, k, box = pick(1)
        self.on(mp)
        start = lf.static_start_hp(bytes.fromhex(k))
        out = lf.blast_cars(1, centre(box), {"weapon": FRAG}, None)
        self.assertEqual(self.hp_of(out, k), start - 150)

    def test_out_of_range_flash_and_off(self):
        mp, k, box = pick(5)
        self.on(mp)
        x0, x1, y0, y1, z0, z1 = box
        far = (x1 + 2000.0, y0, z0)
        self.assertIsNone(self.hp_of(lf.blast_cars(1, far, {"weapon": FRAG}, None), k))
        self.assertEqual(lf.blast_cars(1, centre(box), {"weapon": FLASH}, None), [])
        self.settings["car_blast_damage"] = False
        self.assertEqual(lf.blast_cars(1, centre(box), {"weapon": FRAG}, None), [])

    def test_a_car_at_zero_blows_up(self):
        mp, k, box = pick(5)
        self.on(mp)
        lf._STATIC[bytes.fromhex(k)] = 500.0
        out = lf.blast_cars(1, centre(box), {"weapon": FRAG, "thrower": 0x4B1}, None)
        self.assertEqual(self.hp_of(out, k), 0.0)
        if lf.explodes(bytes.fromhex(k)):
            self.assertEqual(self.booms, [(bytes.fromhex(k), FRAG)])
            self.assertIn(b"BOOM", out)
        # gone: the next blast leaves it alone
        self.assertIsNone(self.hp_of(lf.blast_cars(2, centre(box), {"weapon": FRAG}, None), k))

    def test_explode_at_calls_it(self):
        self.assertIs(bots._STATE.get("blast_hook"), lf._blast_hook)


if __name__ == "__main__":
    unittest.main()
