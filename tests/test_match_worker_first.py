# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 16) A new match goes to a free match worker
first, so it gets a core of its own instead of sharing the lobby process's
(login_flow._match_on_worker_first)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import lanes  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class FakeRouter:
    def __init__(self, ready):
        self._ready = ready

    def ready(self):
        return list(self._ready)


class WorkerFirst(unittest.TestCase):
    def setUp(self):
        saved = (lanes.ROUTER, lf._p0_match, lf._match_full, lf.match_settings, dict(lf._WORKER_RESERVED))
        lf._WORKER_RESERVED.clear()

        def restore():
            lanes.ROUTER, lf._p0_match, lf._match_full, lf.match_settings = saved[:4]
            lf._WORKER_RESERVED.clear()
            lf._WORKER_RESERVED.update(saved[4])
        self.addCleanup(restore)
        lf._match_full = lambda launch, aid=None: 0
        self.base = dict(saved[3]())

    def where(self, settings, here, ready, mode=2):
        conf = dict(self.base)
        conf.update(settings)
        lf.match_settings = lambda: conf
        lf._p0_match = lambda launch, aid: here
        lanes.ROUTER = FakeRouter(ready)
        return lf._worker_for(b"L" * 16, 9, mode)

    def test_sea_starts_on_the_free_worker(self):
        self.assertEqual(self.where({"home_region": "sea"}, (False, None), [(1, {"active": 0})]), (1, None))

    def test_other_regions_still_play_here(self):
        self.assertIsNone(self.where({"home_region": "eu"}, (False, None), [(1, {"active": 0})]))

    def test_no_free_worker_plays_here(self):
        busy = {"active": 1, "mode": 5, "map": 1009}
        self.assertIsNone(self.where({"home_region": "sea"}, (False, None), [(1, busy)]))

    def test_joins_the_workers_match_of_that_mode(self):
        on = {"active": 1, "mode": 2, "map": 1009}
        self.assertEqual(self.where({"home_region": "sea"}, (False, None), [(1, on)]), (1, 1009))

    def test_switch(self):
        self.assertIsNone(self.where({"home_region": "sea", "match_on_worker_first": False},
                                     (False, None), [(1, {"active": 0})]))
        self.assertEqual(self.where({"home_region": "eu", "match_on_worker_first": True},
                                    (False, None), [(1, {"active": 0})]), (1, None))


class CpuSampler(unittest.TestCase):
    def test_take_reports_kinds(self):
        from sightline_dev import cpuprof
        cpuprof.sample()
        x = 0
        for i in range(200000):
            x += i
        t = cpuprof.take()
        self.assertGreaterEqual(t["samples"], 1)
        self.assertIn("kind_pct", t)
        self.assertIsInstance(t["top"], list)


class HitParts(unittest.TestCase):
    def test_parts_logged_on_a_slow_hit(self):
        import time
        seen = []
        saved = lf._log_event
        lf._log_event = lambda ev, **kw: seen.append((ev, kw))
        try:
            t0 = time.perf_counter() - 0.2
            lf._hit_parts_reset(t0)
            lf._hit_part("checks")
            lf._note_slow("hit", t0, b"\x00" * 8)
        finally:
            lf._log_event = saved
        ev, kw = seen[-1]
        self.assertEqual(ev, "slow_hit")
        self.assertEqual(kw["parts"][0][0], "checks")
        self.assertGreaterEqual(kw["parts"][0][1], 190)


if __name__ == "__main__":
    unittest.main()
