# SPDX-License-Identifier: AGPL-3.0-only
"""A pass's completion emblem (Dec 18): operation_info.xml gives passes 5-16 a
complete_reward ("Dawn of the Desert Completed" ...), filed in Storage once every step is reached, once."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402

DAWN_DONE = 122420001          # pass 5 Dawn of the Desert: its emblem (item 12242)


class PassCompleteReward(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.st = self.store.get(7)
        self.st.setdefault("bp", {})["boost_backpay"] = []

    def _goods(self, entries):
        return [e["goods"] for e in entries]

    def test_passes_5_16_have_one(self):
        for op in range(5, 17):
            self.assertTrue(pg._operation(op).get("complete"), op)
        self.assertEqual(int(pg._operation(5)["complete"]), DAWN_DONE)

    def test_not_before_the_last_step(self):
        pg._pass_row(self.st, 5)["points"] = 198000
        self.assertNotIn(DAWN_DONE, self._goods(pg.pay_pass_steps(self.st, 5)))

    def test_paid_once_at_the_last_step(self):
        pg._pass_row(self.st, 5)["points"] = 200000
        self.assertIn(DAWN_DONE, self._goods(pg.pay_pass_steps(self.st, 5)))
        self.assertNotIn(DAWN_DONE, self._goods(pg.pay_pass_steps(self.st, 5)))
        e = next(e for e in self.st["storage"] if e["goods"] == DAWN_DONE)
        self.assertTrue(pg.receive(self.st, e["suid"])["ok"])
        self.assertIn(12242, self.st["owned"])

    def test_finished_before_gets_it_at_the_next_payout(self):
        row = pg._pass_row(self.st, 5)
        row["points"], row["got"] = 200000, list(range(1, 101))
        self.assertEqual(self._goods(pg.pay_pass_steps(self.st, 5)), [DAWN_DONE])

    def test_storage_full_waits(self):
        row = pg._pass_row(self.st, 5)
        row["points"], row["got"] = 200000, list(range(1, 101))
        self.st["storage"] = [{"suid": i, "goods": 90014025, "source": 0, "t": 0} for i in range(pg.STORAGE_MAX)]
        self.assertEqual(pg.pay_pass_steps(self.st, 5), [])
        del self.st["storage"][:1]
        self.assertEqual(self._goods(pg.pay_pass_steps(self.st, 5)), [DAWN_DONE])

    def test_switch_off(self):
        pg._pass_row(self.st, 5)["points"] = 200000
        real = pg.settings
        with mock.patch.object(pg, "settings", lambda ms=None: dict(real(ms), pass_complete_reward=0)):
            self.assertNotIn(DAWN_DONE, self._goods(pg.pay_pass_steps(self.st, 5)))


if __name__ == "__main__":
    unittest.main()
