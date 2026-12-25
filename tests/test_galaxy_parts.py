# SPDX-License-Identifier: AGPL-3.0-only
"""The Galaxy skins' attachments come with the skins (Nov 15, the owner): the Galaxy Silencer .338 with a Galaxy
sniper skin, the Galaxy pistol Silencer and Tactical Laser with a Galaxy
pistol skin. They were only in the Galaxy coupon packages before.
progress.galaxy_parts / owned_items."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as p  # noqa: E402


class GalaxyParts(unittest.TestCase):
    def fresh(self):
        st = p.new_state()
        st["chips"] = 5000
        return st

    def test_nobody_has_them_without_a_galaxy_skin(self):
        have = p.owned_items(self.fresh())
        self.assertFalse(have & (p.GALAXY_SR_PARTS | p.GALAXY_PISTOL_PARTS))

    def test_a_galaxy_sniper_skin_brings_the_338_silencer(self):
        st = self.fresh()
        self.assertEqual(p.buy(st, 328121001)[:2], (True, ""))         # Galaxy DSR-1, Chip Shop
        have = p.owned_items(st)
        self.assertIn(32812, have)
        self.assertIn(32822, have)
        self.assertFalse(have & p.GALAXY_PISTOL_PARTS)

    def test_a_galaxy_pistol_skin_brings_its_silencer_and_laser(self):
        st = self.fresh()
        self.assertEqual(p.buy(st, 329471001)[:2], (True, ""))         # Galaxy Glock 18C
        have = p.owned_items(st)
        self.assertTrue({32947, 32952, 32953} <= have)
        self.assertNotIn(32822, have)

    def test_earlier_buyers_have_them_too(self):
        st = self.fresh()
        st["owned"].append(33095)                                       # Galaxy M24, bought before
        st.setdefault("bought", []).append(33095)
        self.assertIn(32822, p.owned_items(st))

    def test_the_skins_themselves_are_on_sale(self):
        for goods in (328121001, 329421001, 332140001, 330950001, 317221001):
            self.assertEqual(p.buy(self.fresh(), goods)[:2], (True, ""), goods)
        self.assertEqual(p.chip_price_of_goods(328121001), 375)


if __name__ == "__main__":
    unittest.main()
