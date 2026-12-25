# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 15, a player: no unreleased guns or green magazine
crates in the loot, no magazine for someone already full, and more Takeover bombers."""

import os
import random
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, brm, cyborg, login_flow as lf, takeover as tk  # noqa: E402


class Player:
    entity = 0x7E31
    account_id = 9


class Loot(unittest.TestCase):
    def test_no_unreleased_guns_nor_green_crates(self):
        self.assertNotIn(14, brm.LOOT_GUNS)          # Mk18: no item
        self.assertNotIn(74, brm.LOOT_GUNS)          # K1A: no item
        self.assertEqual(cyborg.LOOT_MAG_ITEMS, (7016,))

    def test_placed_items_are_known(self):
        msg = bots.place_item(7016, (0.0, 0.0, 0.0))
        obj = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.assertEqual(bots.drop_item_of(obj), 7016)
        bots.pickup_drop(1, b"\xb3" + struct.pack("<I", obj))
        self.assertIsNone(bots.drop_item_of(obj))


class FullAmmo(unittest.TestCase):
    def setUp(self):
        saved = lf.match_settings, lf._ammo_state, lf._ammo_tracking
        self.addCleanup(lambda: (setattr(lf, "match_settings", saved[0]), setattr(lf, "_ammo_state", saved[1]),
                                 setattr(lf, "_ammo_tracking", saved[2])))
        lf._ammo_tracking = lambda: True
        msg = bots.place_item(7016, (0.0, 0.0, 0.0))
        self.obj = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.addCleanup(lambda: bots.pickup_drop(1, b"\xb3" + struct.pack("<I", self.obj)))
        self.pay = b"\xb3" + struct.pack("<I", self.obj)

    def test_refused_only_when_full_and_on(self):
        gun = next(g for g in (1, 5, 18) if lf._gun_ammo_info(g)[4] in lf.REFILL_MAG_TYPES)
        lf._ammo_state = lambda e: {0: [gun, 0, 30, 90, 30, 120]}          # 30 + 90 of 120: full
        base = lf.match_settings
        lf.match_settings = lambda: dict(base(), magazine_when_full=False)
        self.assertTrue(lf._magazine_refused(Player(), self.pay))
        lf._ammo_state = lambda e: {0: [gun, 0, 30, 60, 30, 120]}          # room for one more
        self.assertFalse(lf._magazine_refused(Player(), self.pay))
        lf._ammo_state = lambda e: {0: [gun, 0, 30, 90, 30, 120]}
        lf.match_settings = lambda: dict(base(), magazine_when_full=True)   # the default: as before
        self.assertFalse(lf._magazine_refused(Player(), self.pay))


class Bombers(unittest.TestCase):
    def test_half_again_as_many(self):
        group = next(g for g in tk.DATA["groups"] if any(s["prop"] == tk.BOMBER for s in g["spawns"]))
        rows = sum(s["count"] for s in group["spawns"] if s["prop"] == tk.BOMBER)

        class R:
            def __init__(self, v):
                self.v = v

            def random(self):
                return self.v
        many = sum(n["bomber"] for n in tk.spawns(group, bombers=True, rng=R(0.0)))
        few = sum(n["bomber"] for n in tk.spawns(group, bombers=True, rng=R(0.99)))
        self.assertEqual(few, int(rows * 1.5))
        self.assertEqual(many, int(rows * 1.5) + (1 if rows * 1.5 % 1 else 0))
        self.assertEqual(sum(n["bomber"] for n in tk.spawns(group, bombers=True, bomber_rate=1.0)), rows)
        random.seed(5)
        total = sum(sum(n["bomber"] for n in tk.spawns(g, bombers=True)) for g in tk.DATA["groups"])
        base = sum(s["count"] for g in tk.DATA["groups"] for s in g["spawns"] if s["prop"] == tk.BOMBER)
        self.assertTrue(base * 1.2 <= total <= base * 1.8, (base, total))


if __name__ == "__main__":
    unittest.main()
