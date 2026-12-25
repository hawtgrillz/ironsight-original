# SPDX-License-Identifier: AGPL-3.0-only
"""Magazine and item counts the server tracks (login_flow.gun_capacity)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

FRAG, FLASH, SYRINGE, VSS, K2C = 220, 228, 235, 123, 5


class GearPouch(unittest.TestCase):
    """Official 9c with Gear Pouch: throwables 2/0, a syringe 2/1 (400 replays)."""

    def test_one_more_of_each_throwable(self):
        self.assertEqual(lf.gun_capacity(FRAG), (1, 1))
        self.assertEqual(lf.gun_capacity(FRAG, pouch=True), (2, 2))
        self.assertEqual(lf.gun_capacity(FLASH, pouch=True), (2, 2))
        self.assertEqual(lf.gun_capacity(SYRINGE, pouch=True), (2, 3))

    def test_guns_are_left_alone(self):
        self.assertEqual(lf.gun_capacity(K2C, pouch=True), lf.gun_capacity(K2C))


class MagazineAttachments(unittest.TestCase):
    def test_one_magazine_attachment_counts(self):
        # Oct 25, a player: a VSS with two extended mags had 50 rounds
        ext10, ext9 = (2, 0, 0), (45, 0, 0)
        self.assertEqual(lf.gun_capacity(VSS, [ext10])[0], 20)
        self.assertEqual(lf.gun_capacity(VSS, [ext10, ext10])[0], 20)
        self.assertEqual(lf.gun_capacity(VSS, [ext10, ext9])[0], 20)


class MaxAmmoExtra(unittest.TestCase):
    """Nov 19, a player: +30 EMP MSGL ammo (match_settings "max_ammo_extra")."""
    EMP_MSGL = 205

    def test_extra_adds_to_max_ammo_only(self):
        from unittest import mock
        base = lf.gun_capacity(self.EMP_MSGL)
        with mock.patch.object(lf, "match_settings", return_value={"max_ammo_extra": {"205": 30}}):
            self.assertEqual(lf.gun_capacity(self.EMP_MSGL), (base[0], base[1] + 30))
            self.assertEqual(lf.gun_capacity(K2C), lf._gun_capacity_base(K2C))

    def test_off_by_default_and_bad_values_ignored(self):
        from unittest import mock
        with mock.patch.object(lf, "match_settings", return_value={}):
            self.assertEqual(lf.gun_capacity(self.EMP_MSGL), lf._gun_capacity_base(self.EMP_MSGL))
        with mock.patch.object(lf, "match_settings", return_value={"max_ammo_extra": {"205": "x"}}):
            self.assertEqual(lf.gun_capacity(self.EMP_MSGL), lf._gun_capacity_base(self.EMP_MSGL))


class Rewards(unittest.TestCase):
    def test_assist_and_drone_popups_are_official_reward_infos(self):
        from sightline_dev import bots
        a = bots.reward_msg(bots.REWARD_ASSIST, 50)
        self.assertEqual(a.hex(), "cd0b000000200000003200000000000000" + "00" * 20)
        self.assertEqual(len(a), 37)
        d = bots.reward_msg(bots.REWARD_DRONE_DOWN, 100)
        self.assertEqual(d[:13].hex(), "cd190000002300000064000000")


if __name__ == "__main__":
    unittest.main()
