# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: the special bullets are rented in the original copy (progression "bullets_free" 0), as in the game: a new
account has two of them for a week, the store lists all four for a day or 30, the choice boxes give them for their time.
Our own servers keep giving all four to everyone for good."""
import unittest
from unittest import mock

from tests.test_original_boxes import AID, DAY, Base, S, lf, pg, records

AP, SOFT, EMP, MAGNUM = 3102, 3103, 3105, 3106
CHOICE_7D, CHOICE_7D_B, CHOICE_1D = 93963001, 95153001, 95443001
EMP_7D, EMP_1D, AP_1D, AP_7D = 31052002, 31052001, 31022001, 31022002


class Rented(Base):
    def test_a_new_account_has_two_for_a_week(self):
        st = self.st()
        have = pg.owned_items(st)
        self.assertEqual({AP, SOFT, EMP, MAGNUM} & have, {AP, SOFT})
        self.assertAlmostEqual(st["timed"][str(AP)] - self.now, 7 * DAY, delta=5)
        self.now += 7 * DAY + 5
        self.assertFalse({AP, SOFT, EMP, MAGNUM} & pg.owned_items(self.st()))
        self.assertFalse({AP, SOFT, EMP, MAGNUM} & pg.attachment_items(self.st()))      # a gun's level 1 doesn't give them

    def test_the_choice_boxes_give_them(self):
        self.inventory()
        for n, (box, goods, days) in enumerate(((CHOICE_7D, EMP_7D, 7), (CHOICE_7D_B, EMP_7D, 14), (CHOICE_1D, EMP_1D, 15))):
            rec = records(self.receive(box, goods))[self.uid(EMP)]
            self.assertEqual((rec["goods"], rec["state"]), (goods, 3), n)
            self.assertAlmostEqual(rec["left"], days * DAY, delta=5)
        self.assertIn(EMP, pg.owned_items(self.st()))

    def test_the_stores_day_of_them(self):
        self.change(lambda st: st.update(gp=5000))
        out = lf.progress_change(AID, "buy", {"goods": EMP_1D})["result"]
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.st()["gp"], 5000 - 1100)
        self.assertAlmostEqual(self.st()["timed"][str(EMP)] - self.now, DAY, delta=5)

    def test_one_that_ran_out_leaves_the_gun(self):
        gun = lf.PROGRESSION_DEFAULT_WEAPONS[0]
        on = lf._attach_reply(gun, 4, self.uid(AP))
        self.assertEqual(lf._equip_filter(AID, [on]), [on])
        self.now += 8 * DAY
        self.assertEqual(lf._equip_filter(AID, [on]), [])

    def test_an_account_from_before(self):
        """its starter list has the two for good: the next sign-in makes them the week"""
        self.change(lambda st: (st["owned"].extend([AP, SOFT]), st["timed"].pop(str(AP)), st["timed"].pop(str(SOFT))))
        self.assertFalse({AP, SOFT} & pg.owned_items(self.st()))
        self.change(lambda st: pg.login_day(st, self.now))
        self.assertAlmostEqual(self.st()["timed"][str(AP)] - self.now, 7 * DAY, delta=5)
        self.assertNotIn(AP, self.st()["owned"])
        self.now += DAY
        self.change(lambda st: pg.login_day(st, self.now))                                # once
        self.assertAlmostEqual(self.st()["timed"][str(AP)] - self.now, 6 * DAY, delta=5)
        self.assertIn(self.uid(AP), records(lf.items_for(AID, S.launch_id)))

    def test_ours_keep_them(self):
        self.doc["progression"].update(bullets_free=1)
        self.assertLessEqual({AP, SOFT, EMP, MAGNUM}, pg.owned_items(self.st()))
        self.doc["progression"].update(bullets_free=0, timed_items=0)                    # no rentals: nobody could have one
        with mock.patch.object(pg, "_SETTINGS_KEPT", [None, None, None]):
            self.assertLessEqual({AP, SOFT, EMP, MAGNUM}, pg.owned_items(self.st()))


if __name__ == "__main__":
    unittest.main()
