# SPDX-License-Identifier: AGPL-3.0-only
"""A player's loot on the test server (Dec 16): loot_gun_pool, loot_mag_items, cyborg_loot_scale /
brm_loot_scale and loot_box_full_ammo. Unset, everything is as before."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import brm, cyborg  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class LootSettings(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        saved = lf.match_settings, lf._ammo_state, lf._ammo_tracking
        self.addCleanup(lambda: (setattr(lf, "match_settings", saved[0]), setattr(lf, "_ammo_state", saved[1]),
                                 setattr(lf, "_ammo_tracking", saved[2])))
        lf.match_settings = lambda: self.settings

    def test_unset_is_as_before(self):
        self.assertEqual(lf._loot_gun_pool(), list(brm.LOOT_GUNS) + list(cyborg.LOOT_EXTRA_GUNS))
        self.assertEqual(lf._loot_mags(), tuple(cyborg.LOOT_MAG_ITEMS))
        self.assertEqual(lf._loot_counts(4, lf._loot_scale("brm_loot_scale")),
                         (max(cyborg.LOOT_MIN_GUNS, 12), max(cyborg.LOOT_MIN_MAGS, 16), max(cyborg.LOOT_MIN_NADES, 12),
                          max(cyborg.LOOT_MIN_SIGHTS, 2)))

    def test_his_pool_keeps_only_guns_with_a_plain_item(self):
        self.settings["loot_gun_pool"] = [1, 16, 189, 242, 99999, "x", 16]
        pool = lf._loot_gun_pool()
        self.assertIn(16, pool)
        self.assertIn(189, pool)
        self.assertNotIn(99999, pool)                     # no such gun
        self.assertEqual(len(pool), len(set(pool)))       # once each
        for g in pool:
            self.assertIsNotNone(lf._loot_item(g), g)     # a loot gun without one closed the game on a swap

    def test_magazines_and_scale(self):
        self.settings.update(loot_mag_items=[7016, 7017, 7000], brm_loot_scale=5)
        self.assertEqual(lf._loot_mags(), (7016, 7017))
        g, m, n, s = lf._loot_counts(4, lf._loot_scale("brm_loot_scale"))
        self.assertEqual((g, m, n), (60, 80, 60))         # 5 x (12 guns, 16 magazines, 12 grenades) for 4 people
        self.assertEqual(lf._loot_pick_kind(7017), lf._loot_pick_kind(7016))   # a magazine's pick kind

    def test_the_big_box_fills_the_reserve(self):
        gun = 16
        state = {0: [gun, 0, 30, 10, 30, 120]}             # 30 in the magazine, 10 of 90 in reserve
        lf._ammo_state = lambda e: state
        lf._ammo_tracking = lambda: True
        lf.ammo_refill(7, full=False)
        self.assertEqual(state[0][3], 40)                 # one magazine more
        lf.ammo_refill(7, full=True)
        self.assertEqual(state[0][3], 90)                 # all the way up


if __name__ == "__main__":
    unittest.main()
