# SPDX-License-Identifier: AGPL-3.0-only
"""Extended mags get a reserve of whole magazines (Dec 1).

The game's rule keeps the gun's max ammo (FAL 20 + 80 = 100), so +10 gave 30 + 70. Now 30 + 90.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

FAL, G3A3, AK12 = 19, 17, 1
EXT10, EXT5 = (2, 0, 0), (24, 0, 0)


class WholeReserve(unittest.TestCase):
    def setUp(self):
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        self.ms = {}
        lf.match_settings = lambda: self.ms


    def test_already_whole_unchanged(self):
        self.assertEqual(lf.gun_capacity(AK12, [EXT10]), (40, 120))     # 40 + 80, already whole
        self.assertEqual(lf.gun_capacity(AK12), (30, 120))              # no extended mag: the game's own

    def test_all_guns(self):                                            # the owner: all guns
        self.assertEqual(lf.gun_capacity(15, [(45, 0, 0)]), (39, 156))  # M16 +9: 39 + 117
        self.assertEqual(lf.gun_capacity(244, [(lf.PISTOL_EXT_MAG, 0, 0)]), (30, 90))   # 93R ext: 30 + 60
        self.assertEqual(lf.gun_capacity(187, [(lf.PISTOL_EXT_MAG, 0, 0)]), (20, 60))   # P30 ext 20 + 40 as before

    def test_setting(self):
        self.ms = {"ext_mag_whole_reserve": False}
        self.assertEqual(lf.gun_capacity(15, [(45, 0, 0)]), (39, 120))  # M16 +9, the game's rule: the max ammo stays
        self.ms = {"ext_mag_whole_reserve": []}
        self.assertEqual(lf.gun_capacity(15, [(45, 0, 0)]), (39, 120))
        self.ms = {"ext_mag_whole_reserve": [15]}                       # M16 +9: 39 + 81 -> 39 + 117
        self.assertEqual(lf.gun_capacity(15, [(45, 0, 0)]), (39, 156))


if __name__ == "__main__":
    unittest.main()
