# SPDX-License-Identifier: AGPL-3.0-only
"""Stamps move on with the server's own time (Nov 19, a player's Mart
replay: bots' states ten in a row 16-17 cm apart with stamps 1 ms apart):
with match setting "clock_slew" a player's stamp (login_flow._smooth_clock,
the bots' states and the "smooth" relay) moves on by 0.5-1.5 times the
server time since the last stamp sent to them, however the averaged clock
offset moves."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

L = b"\x07" * 16


class ClockSlew(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(lf._clock_ema), dict(lf._clock_last), dict(lf._clock_last_now))
        self.addCleanup(self.restore)
        for d in (lf._clock_ema, lf._clock_last, lf._clock_last_now):
            d.pop(L, None)

    def restore(self):
        for d, v in zip((lf._clock_ema, lf._clock_last, lf._clock_last_now), self.saved):
            d.clear(); d.update(v)

    def stamps(self, emas, step=33, slew=True):
        out = []
        with mock.patch.object(lf, "match_settings", return_value={"clock_slew": slew}):
            for k, ema in enumerate(emas):
                lf._clock_ema[L] = float(ema)
                out.append(lf._smooth_clock(L, None, 100000 + k * step))
        return [b - a for a, b in zip(out, out[1:])]

    def test_a_falling_average_no_longer_freezes_the_stamps(self):
        falling = [5000 - 33 * k for k in range(10)]           # the average drops as fast as time goes on
        self.assertEqual(self.stamps(falling, slew=False), [1] * 9)
        self.assertTrue(all(d >= 16 for d in self.stamps(falling)))

    def test_a_rising_average_no_more_than_half_again(self):
        rising = [5000 + 100 * k for k in range(10)]
        self.assertTrue(all(d <= 50 for d in self.stamps(rising)))

    def test_steady_time_goes_through(self):
        self.assertEqual(self.stamps([5000] * 10), [33] * 9)

    def test_after_a_long_pause_no_limit(self):
        with mock.patch.object(lf, "match_settings", return_value={"clock_slew": True}):
            lf._clock_ema[L] = 5000.0
            a = lf._smooth_clock(L, None, 100000)
            lf._clock_ema[L] = 4000.0
            b = lf._smooth_clock(L, None, 103000)                # 3 s later, the average 1 s lower
        self.assertEqual(b - a, 2000)


if __name__ == "__main__":
    unittest.main()
