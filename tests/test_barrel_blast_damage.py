# SPDX-License-Identifier: AGPL-3.0-only
"""Blasts set off the drums around them (Nov 22: explosive knives
"don't explode barrels"). Official: a drum lost the blast's own damage x 1
(damage within range_min, damage_sub out to max_range), from the server,
with no 9d from the game; ours never took any. "barrel_blast_damage"
(default off) turns it on."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

FRAG, KNIFE = 220, 254


def a_barrel():
    for mp, row in sorted(lf.BARREL_POS.items()):
        for k, pos in sorted(row.items()):
            return mp, k, pos
    raise AssertionError("no barrel positions")


class BarrelBlastDamage(unittest.TestCase):
    def setUp(self):
        for name in ("current_map", "barrel_blast", "match_settings", "_barrel_down"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        self.booms, self.downs = [], []
        lf.barrel_blast = lambda shooter, at, gun=None, key=None: (self.booms.append((key, gun, at)), [b"BOOM"])[1]
        lf._barrel_down = lambda key: self.downs.append(key)
        self.settings = {"barrel_blast_damage": True}
        saved_ms = lf.match_settings
        lf.match_settings = lambda: dict(saved_ms(), **self.settings)
        self.mp, self.key, self.pos = a_barrel()
        lf.current_map = lambda: int(self.mp)

    def hp_of(self, out):
        for m in out:
            if m[:1] != b"\x9d":
                continue
            for j in range(1, len(m) - 15, 16):
                if m[j:j + 8] == self.key:
                    return struct.unpack_from("<f", m, j + 8)[0]
        return None

    def test_a_knife_beside_it_sets_it_off(self):
        at = (self.pos[0] + 40.0, self.pos[1] + 50.0, self.pos[2])
        out = lf.blast_cars(7, at, {"weapon": KNIFE, "thrower": 0x4B1}, None)
        self.assertEqual(self.hp_of(out), 0.0)
        self.assertIn(b"BOOM", out)
        self.assertEqual(self.booms[0][:2], (self.key, KNIFE))
        self.assertEqual(self.downs, [self.key])
        # gone: a second blast leaves it alone
        self.booms.clear()
        out = lf.blast_cars(8, at, {"weapon": FRAG}, None)
        self.assertIsNone(self.hp_of(out))
        self.assertEqual(self.booms, [])

    def test_further_off_takes_damage_sub(self):
        at = (self.pos[0] + 500.0, self.pos[1], self.pos[2])
        out = lf.blast_cars(1, at, {"weapon": FRAG}, None)
        start = lf.static_start_hp(self.key)
        self.assertEqual(self.hp_of(out), start - 33.0)
        self.assertEqual(self.booms, [])
        far = (self.pos[0] + 900.0, self.pos[1], self.pos[2])
        self.assertIsNone(self.hp_of(lf.blast_cars(2, far, {"weapon": FRAG}, None)))

    def test_off_by_default(self):
        at =(self.pos[0] + 40.0, self.pos[1], self.pos[2])
        saved = lf.match_settings
        lf.match_settings = lambda: {k: v for k, v in saved().items() if k != "barrel_blast_damage"}
        self.assertIsNone(self.hp_of(lf.blast_cars(1, at, {"weapon": FRAG}, None)))
        self.assertEqual(self.booms, [])


if __name__ == "__main__":
    unittest.main()
