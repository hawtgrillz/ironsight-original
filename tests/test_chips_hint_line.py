# SPDX-License-Identifier: AGPL-3.0-only
"""chips_hint_line (menus Dec 18): the !chips hint as a Server line."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import login_flow as lf  # noqa: E402

class S:
    account_id = 77

class T(unittest.TestCase):
    def setUp(self):
        self.ms = {}
        self._ms, self._ps = lf.match_settings, lf.progress.settings
        lf.match_settings = lambda: self.ms
        self.rate = 2000
        lf.progress.settings = lambda: {"gp_per_chip": self.rate}
        lf._CHIPS_HINT_DAY.clear()
    def tearDown(self):
        lf.match_settings, lf.progress.settings = self._ms, self._ps
    def text(self, msgs):
        return b"".join(msgs).decode("utf-16-le", "ignore") + b"".join(msgs).decode("latin-1")
    def test_off_by_default(self):
        self.assertEqual(lf.chips_hint_lines(1), [])
    def test_on(self):
        self.ms["chips_hint_line"] = True
        out = lf.chips_hint_lines(1)
        self.assertEqual(len(out), 1)
        self.assertIn("!chips", self.text(out))
    def test_no_trade_no_hint(self):
        self.ms["chips_hint_line"] = True
        self.rate = 0
        self.assertEqual(lf.chips_hint_lines(1), [])
    def test_once_a_day(self):
        self.ms["chips_hint_line"] = True
        self.assertEqual(len(lf.chips_hint_lines(5, once_a_day=True)), 1)
        self.assertEqual(lf.chips_hint_lines(5, once_a_day=True), [])
        self.assertEqual(len(lf.chips_hint_lines(6, once_a_day=True)), 1)
        self.assertEqual(len(lf.chips_hint_lines(5)), 1)        # a refusal always gets it
    def test_daily_store_open(self):
        self.ms["chips_hint_line"] = True
        old = (lf._daily_store_on, lf.progress_change, lf.daily_store_msg)
        try:
            lf._daily_store_on = lambda aid: True
            lf.progress_change = lambda aid, op, args: {"result": {"store": {"x": 1}}}
            lf.daily_store_msg = lambda store: b"\\x70\\x0f"
            first = lf.daily_store_list(S(), b"\\x70\\x0f")
            second = lf.daily_store_list(S(), b"\\x70\\x0f")
            self.assertEqual(len(first), 2)
            self.assertEqual(len(second), 1)
        finally:
            lf._daily_store_on, lf.progress_change, lf.daily_store_msg = old

if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
