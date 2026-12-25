# SPDX-License-Identifier: AGPL-3.0-only
"""Slow TCP frames are logged with the rule's opcode and main-server waits
(Nov 8: Europe's worker joins took 0.3-1.9 s)."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 42


class SlowFrame(unittest.TestCase):
    def setUp(self):
        self.got = []
        self.saved = lf._log_event
        lf._log_event = lambda ev, **kw: self.got.append((ev, kw))

    def tearDown(self):
        lf._log_event = self.saved

    def test_slow_is_logged(self):
        lf._main_calls_reset()
        lf._main_calls().ms, lf._main_calls().paths = 210.0, ["GET /progress/42"]
        lf._note_slow_frame(S(), b"\x77\x01\x02", time.perf_counter() - 0.4)
        self.assertEqual(len(self.got), 1)
        ev, kw = self.got[0]
        self.assertEqual(ev, "slow_frame")
        self.assertEqual(kw["op"], "7701")
        self.assertEqual(kw["account"], 42)
        self.assertEqual(kw["main_ms"], 210.0)
        self.assertGreaterEqual(kw["ms"], 400.0)

    def test_fast_is_not(self):
        lf._note_slow_frame(S(), b"\x77", time.perf_counter())
        self.assertEqual(self.got, [])


    def test_steps_ride_along_slowest_first(self):
        # Nov 19: where a slow lobby return spends its time
        lf._main_calls_reset()
        tl = lf._main_calls()
        tl.steps = [("lobby data", 12.0), ("items", 640.5), ("battle pass", 2.0), ("clan", 180.2)]
        lf._note_slow_frame(S(), b"\x6c\x67", time.perf_counter() - 1.1)
        ev, kw = self.got[0]
        self.assertEqual(kw["steps"], [["items", 640.5], ["clan", 180.2], ["lobby data", 12.0]])

    def test_no_steps_no_key(self):
        lf._main_calls_reset()
        lf._note_slow_frame(S(), b"\x77", time.perf_counter() - 0.4)
        self.assertNotIn("steps", self.got[0][1])

    def test_a_step_is_the_time_since_the_last(self):
        lf._main_calls_reset()
        tl = lf._main_calls()
        tl.step_t -= 0.05
        lf._lobby_step("one")
        lf._lobby_step("two")
        (n1, ms1), (n2, ms2) = tl.steps
        self.assertEqual((n1, n2), ("one", "two"))
        self.assertGreaterEqual(ms1, 50.0)
        self.assertLess(ms2, 50.0)
        self.assertEqual(lf._stepped("three", 7), 7)
        self.assertEqual(tl.steps[-1][0], "three")


    def test_steps_stay_small_on_a_thread_without_frames(self):
        lf._main_calls_reset()
        for i in range(200):
            lf._lobby_step("s%d" % i)
        self.assertLessEqual(len(lf._main_calls().steps), 64)
        self.assertEqual(lf._main_calls().steps[-1][0], "s199")

    def test_the_join_is_stepped(self):
        import inspect
        src = inspect.getsource(lf.join_match)
        for name in ("join: match slot", "join: match opening", "join: load wait"):
            self.assertIn(name, src)
        src = inspect.getsource(lf._match_opening)
        for name in ("opening: arm bots", "opening: player block", "opening: bots' frames"):
            self.assertIn(name, src)


if __name__ == "__main__":
    unittest.main()
