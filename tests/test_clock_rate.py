# SPDX-License-Identifier: AGPL-3.0-only
"""A player's game clock rate logged once a minute ("clock_rate")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Rate(unittest.TestCase):
    def setUp(self):
        self.ev = []
        saved = lf._log_event
        self.addCleanup(setattr, lf, "_log_event", saved)
        lf._log_event = lambda name, **k: self.ev.append((name, k))
        self.addCleanup(lf._clock_rate.pop, b"R" * 16, None)

    def test_a_slow_clock_shows(self):
        L = b"R" * 16
        lf._note_clock_rate(L, 100000, 1000.0)
        lf._note_clock_rate(L, 130000, 1030.0)
        self.assertEqual(self.ev, [])
        lf._note_clock_rate(L, 157000, 1060.0)          # 57 s of game clock in 60 s
        self.assertEqual(self.ev[0][0], "clock_rate")
        self.assertAlmostEqual(self.ev[0][1]["rate"], 0.95, places=3)

    def test_a_restart_starts_over(self):
        L = b"R" * 16
        lf._note_clock_rate(L, 500000, 1000.0)
        lf._note_clock_rate(L, 1000, 1070.0)             # a new match's clock: back to a start
        self.assertEqual(self.ev, [])


if __name__ == "__main__":
    unittest.main()
