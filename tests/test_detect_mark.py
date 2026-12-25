# SPDX-License-Identifier: AGPL-3.0-only
"""The detect_mark log line (Dec 18): one line per new drone mark while "detect_rewards"
is on or "log", so a test server export can count the kills made with a detection drone up (the Spotted / Tagged
rate's denominator). A live mark's refresh (the UAV's every second) logs nothing; off = no line."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import test_detect_rewards as tdr  # noqa: E402

lf = tdr.lf


class DetectMark(unittest.TestCase):
    setUp = tdr.DetectRewards.setUp          # a marker M, its killer K (team 0), victim V and E (team 1); logs kept
    mark = tdr.DetectRewards.mark

    def marks(self):
        return [kw for ev, kw in self.logged if ev == "detect_mark"]

    def test_off_logs_nothing(self):
        self.mark(self.me, tdr.V)
        self.assertEqual(self.marks(), [])

    def test_log_mode_one_line_per_new_mark(self):
        self.settings["detect_rewards"] = "log"
        self.mark(self.me, tdr.V)                      # a UAV sighting (kind 3, 1 s)
        self.mark(self.me, tdr.V)                      # its refresh while live: no new line
        rows = self.marks()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["kind"], rows[0]["owner"], rows[0]["target"], rows[0]["ms"]), (3, 7, tdr.V, 1000))
        self.assertIn("map", rows[0])
        self.assertIn("mode", rows[0])

    def test_an_observer_tag_is_its_own_line(self):
        self.settings["detect_rewards"] = True
        self.mark(self.me, tdr.V)
        self.mark(self.me, tdr.V, kind=lf.OBSERVER_MARK, ms=20000)
        self.assertEqual([r["kind"] for r in self.marks()], [3, lf.OBSERVER_MARK])

    def test_a_mark_after_the_last_ran_out_is_new(self):
        self.settings["detect_rewards"] = "log"
        self.mark(self.me, tdr.V)
        later = time.monotonic() + 5.0                 # past the 1 s mark and its 1 s grace
        with mock.patch.object(lf.time, "monotonic", lambda: later):
            self.mark(self.me, tdr.V)
        self.assertEqual(len(self.marks()), 2)


if __name__ == "__main__":
    unittest.main()
