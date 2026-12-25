# SPDX-License-Identifier: AGPL-3.0-only
"""Battle pass boost steps (Nov 10): the steps the
pass screen shows a boost on pay that boost into Storage
(tools/patch_pass_boosts.py), and the ones reached before the fix are paid
once (progress.backpay_pass_boosts)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402

GP7, EXP7, GP1 = 94112001, 94142001, 94112002


class PassBoosts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.st = self.store.get(7)

    def test_the_steps_have_their_boosts(self):
        steps = pg.pass_steps(1)
        self.assertEqual(steps[7][1], GP7)          # step 8
        self.assertEqual(steps[9][1], EXP7)         # step 10
        self.assertEqual(steps[27][1], GP1)         # step 28
        boost = pg.data()["_boost_goods"]
        for op in range(1, 17):
            self.assertTrue(any(int(s[1]) in boost for s in pg.pass_steps(op)), op)

    def test_a_new_step_pays_its_boost(self):
        self.st.setdefault("bp", {})["boost_backpay"] = []          # an account after the fix
        pg._pass_row(self.st, 1)["points"] = 20000
        got = [e["goods"] for e in pg.pay_pass_steps(self.st, 1)]
        self.assertIn(GP7, got)
        self.assertIn(EXP7, got)
        e = next(e for e in self.st["storage"] if e["goods"] == GP7)
        out = pg.receive(self.st, e["suid"])
        self.assertEqual(out["boost"]["kind"], "gp")
        self.assertIn("gp", self.st["boosts"])

    def test_steps_reached_before_are_paid_once(self):
        row = pg._pass_row(self.st, 1)
        row["points"], row["got"] = 60000, list(range(1, 31))
        first = [e["goods"] for e in pg.pay_pass_steps(self.st, 1)]
        self.assertEqual(sorted(first), sorted([GP7, EXP7, GP1]))
        self.assertEqual(pg.pay_pass_steps(self.st, 1), [])
        self.assertEqual(self.st["bp"]["boost_backpay"], [])

    def test_storage_full_waits(self):
        row = pg._pass_row(self.st, 1)
        row["points"], row["got"] = 60000, list(range(1, 31))
        self.st["storage"] = [{"suid": i, "goods": 90014025, "source": 0, "t": 0} for i in range(pg.STORAGE_MAX)]
        self.assertEqual(pg.pay_pass_steps(self.st, 1), [])
        self.assertEqual(len(self.st["bp"]["boost_backpay"]), 3)
        del self.st["storage"][:5]
        self.assertEqual(len(pg.pay_pass_steps(self.st, 1)), 3)
        self.assertEqual(self.st["bp"]["boost_backpay"], [])


if __name__ == "__main__":
    unittest.main()
