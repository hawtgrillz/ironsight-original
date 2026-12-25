# SPDX-License-Identifier: AGPL-3.0-only
"""A new account's 7-day starter goods (Dec 18): default_item.xml gives a new
account six goods for 7 days. With "timed_items" on (the original copy) the four grenades are rentals for their week;
the two bullets stay for good (FREE_BULLETS) unless "bullets_free" is 0 (the original copy, Dec 23: test_bullets_rented).
Without it (main) the starter is as before."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402

NOW = int(time.time())
WEEK = 7 * 86400
STICKY, CLAYMORE, SHOCK, DECOY = 5002, 5005, 5007, 5014
AP, SOFT_POINT = 3102, 3103


class StarterTimed(unittest.TestCase):
    def _settings(self, **extra):
        real = pg.settings
        return mock.patch.object(pg, "settings", lambda ms=None: dict(real(ms), **extra))

    def test_main_keeps_the_starter_for_good(self):
        with self._settings(timed_items=0):
            st = pg.new_state(now=NOW)
            self.assertTrue({STICKY, CLAYMORE, SHOCK, DECOY} <= set(st["owned"]))
            self.assertFalse(st.get("timed"))

    def test_original_copy_rents_the_grenades_for_a_week(self):
        with self._settings(timed_items=1):
            st = pg.new_state(now=NOW)
            for item in (STICKY, CLAYMORE, SHOCK, DECOY):
                self.assertNotIn(item, st["owned"])
                self.assertEqual(int(st["timed"][str(item)]), NOW + WEEK)
            self.assertTrue({STICKY, DECOY} <= pg.owned_items(st))
            with mock.patch.object(pg.time, "time", lambda: NOW + WEEK + 1):
                self.assertFalse({STICKY, CLAYMORE, SHOCK, DECOY} & pg.timed_active(st, NOW + WEEK + 1))
            # the two bullets are everyone's for good
            self.assertTrue({AP, SOFT_POINT} <= pg.owned_items(st))
            self.assertNotIn(str(AP), st["timed"])

    def test_the_goods_are_the_games_7_day_ones(self):
        for goods in pg.STARTER_TIMED_GOODS:
            self.assertEqual(pg.data()["timed_goods"][str(goods)][1], WEEK, goods)


if __name__ == "__main__":
    unittest.main()
