# SPDX-License-Identifier: AGPL-3.0-only
"""Attachments the store lists at 0 GP but doesn't sell (shop_info is_show
true, is_sell false; Oct 28, a player):
the refusal says how each one is unlocked instead."""
import unittest

from sightline_dev import login_flow as lf
from sightline_dev import progress as pg

TACTICAL_LASER = 328490001            # item 32849: weapon level 15
WOODLAND_LASER = 328850001            # item 32885: challenge 9111
ROSE_GOLD_LASER = 328880001           # item 32888: 38 chips (sold)


class Unsold(unittest.TestCase):
    def test_how_each_is_unlocked(self):
        self.assertEqual(pg.unlock_of_goods(TACTICAL_LASER), ("level", [15]))
        self.assertEqual(pg.unlock_of_goods(WOODLAND_LASER), ("challenge", None))
        self.assertIsNone(pg.unlock_of_goods(ROSE_GOLD_LASER))
        self.assertIsNone(pg.unlock_of_goods(1011001))          # a gun

    def test_the_refusal_line(self):
        self.assertIn("weapon level 15", lf._unsold_line(TACTICAL_LASER))
        self.assertIn("challenge", lf._unsold_line(WOODLAND_LASER))
        self.assertIsNone(lf._unsold_line(ROSE_GOLD_LASER))


if __name__ == "__main__":
    unittest.main()
