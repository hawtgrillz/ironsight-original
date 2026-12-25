# SPDX-License-Identifier: AGPL-3.0-only
"""Once a minute the server logs what it costs (Oct 27, the owner: how much
server power several matches at once would need)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class ProcStats(unittest.TestCase):
    def test_a_row_a_minute(self):
        saved = dict(lf._PROC)
        self.addCleanup(lambda: (lf._PROC.clear(), lf._PROC.update(saved)))
        lf._PROC.clear()
        self.assertIsNone(lf._proc_stats(1000.0))          # the first sample only primes
        self.assertIsNone(lf._proc_stats(1030.0))          # within the minute: nothing
        row = lf._proc_stats(1061.0)
        self.assertIsNotNone(row)
        self.assertGreaterEqual(row["cpu_pct"], 0.0)
        self.assertGreater(row["rss_mb"], 0)
        self.assertIn("players", row)
        self.assertIn("rss_anon_mb", row)
        self.assertIn("swap_mb", row)

    def test_thread_kinds_without_numbers(self):
        import threading
        ev = threading.Event()
        ts = [threading.Thread(target=ev.wait, name="send-lane-%d" % i, daemon=True) for i in (12, 345)]
        for t in ts:
            t.start()
        self.addCleanup(lambda: (ev.set(), [t.join() for t in ts]))
        kinds = dict(lf._thread_kinds(50))
        self.assertGreaterEqual(kinds.get("send-lane", 0), 2)
        self.assertFalse(any(ch.isdigit() for k in kinds for ch in k))


if __name__ == "__main__":
    unittest.main()
