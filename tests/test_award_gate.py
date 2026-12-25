# SPDX-License-Identifier: AGPL-3.0-only
"""match-end awards go to the main server a few at a time (award_parallel)."""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class AwardGate(unittest.TestCase):
    def run_many(self, settings, n=10):
        busy = {"now": 0, "most": 0}
        lock = threading.Lock()

        def call():
            with lf._award_gate():
                with lock:
                    busy["now"] += 1
                    busy["most"] = max(busy["most"], busy["now"])
                time.sleep(0.05)
                with lock:
                    busy["now"] -= 1
        with mock.patch.object(lf, "match_settings", lambda: settings), \
                mock.patch.dict(lf._AWARD_GATES, {}, clear=True):
            ts = [threading.Thread(target=call) for _ in range(n)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        return busy["most"]

    def test_four_at_a_time(self):
        self.assertEqual(self.run_many({}), 4)
        self.assertEqual(self.run_many({"award_parallel": 2}), 2)

    def test_zero_is_no_limit(self):
        self.assertGreater(self.run_many({"award_parallel": 0}), 4)


if __name__ == "__main__":
    unittest.main()
