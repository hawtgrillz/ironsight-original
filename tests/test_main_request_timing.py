# SPDX-License-Identifier: AGPL-3.0-only
"""A regional server's requests to the main server are timed (Nov 6, the owner:
freezes and very late hits on one server; the server's slow hits came in ~250 ms steps)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class FakeMain:
    def request(self, method, path, doc=None):
        time.sleep(0.01)
        return 200, {"path": path}


class PooledMain:
    """MainServer's shape: request takes a connection from the pool."""
    POOL_MAX = 4
    REUSE_SECONDS = 20.0

    def __init__(self):
        self._idle = []

    def _take(self):
        if self._idle:
            return self._idle.pop(), True
        return object(), False

    def request(self, method, path, doc=None):
        conn, _reused = self._take()
        time.sleep(0.01)
        self._idle.append(conn)
        return 200, None


class FakeRemote:
    def __init__(self, main=None):
        self.main = main or FakeMain()


class MainRequestTiming(unittest.TestCase):
    def setUp(self):
        saved = (lf._KEEP.get("progress_remote"), lf.MAIN_SLOW_MS, lf._log_event)
        self.logged = []

        def restore():
            if saved[0] is None:
                lf._KEEP.pop("progress_remote", None)
            else:
                lf._KEEP["progress_remote"] = saved[0]
            lf.MAIN_SLOW_MS = saved[1]
            lf._log_event = saved[2]
        self.addCleanup(restore)
        lf._log_event = lambda ev, **f: self.logged.append((ev, f))
        lf._KEEP.pop("main_hist", None)            # a histogram from another test isn't flushed here
        lf._KEEP.pop("main_floor", None)           # (Nov 28) nor another test's link floor
        self.addCleanup(lf._KEEP.pop, "main_floor", None)

    def test_requests_are_timed_once_and_slow_ones_logged(self):
        remote = FakeRemote()
        lf._KEEP["progress_remote"] = remote
        lf._time_main_requests()
        lf._time_main_requests()                      # a second reload doesn't wrap it again
        lf.MAIN_SLOW_MS = 5.0
        lf._main_calls_reset()
        self.assertEqual(remote.main.request("GET", "/progress/123"), (200, {"path": "/progress/123"}))
        tl = lf._main_calls()
        self.assertGreater(tl.ms, 5.0)
        self.assertEqual(tl.paths, ["GET /progress/#"])
        self.assertEqual(self.logged[0][0], "main_request_slow")
        self.assertEqual(self.logged[0][1]["call"], "GET /progress/#")
        # a slow hit says how long it waited for the main server
        lf._note_slow("hit", time.perf_counter() - 1.0, b"\x90" + (4660).to_bytes(4, "little"))
        ev, f = self.logged[-1]
        self.assertEqual(ev, "slow_hit")
        self.assertGreater(f["main_ms"], 5.0)
        self.assertEqual(f["main"], ["GET /progress/#"])
        lf._main_calls_reset()
        lf._note_slow("hit", time.perf_counter() - 1.0, b"\x90" + (4660).to_bytes(4, "little"))
        self.assertNotIn("main_ms", self.logged[-1][1])


    def test_slow_calls_say_whether_they_opened_a_connection(self):
        """The server's slow calls took ~400 ms, a new TLS connection's worth."""
        remote = FakeRemote(PooledMain())
        lf._KEEP["progress_remote"] = remote
        lf._time_main_requests()
        lf._time_main_takes()
        lf._time_main_takes()                         # wrapped once
        lf.MAIN_SLOW_MS = 5.0
        remote.main.request("POST", "/progress/1")
        remote.main.request("POST", "/progress/1")
        first, second = [f for ev, f in self.logged if ev == "main_request_slow"]
        self.assertTrue(first["fresh"])
        self.assertFalse(second["fresh"])
        self.assertEqual(second["idle"], 1)

    def test_every_call_goes_into_a_histogram(self):
        """Nov 9: only the slow calls were logged."""
        remote = FakeRemote()
        lf._KEEP["progress_remote"] = remote
        saved = lf.MAIN_HIST_SECONDS
        self.addCleanup(setattr, lf, "MAIN_HIST_SECONDS", saved)
        lf._KEEP.pop("main_hist", None)
        lf.MAIN_HIST_SECONDS = 3600.0
        lf._time_main_requests()
        for _ in range(3):
            remote.main.request("GET", "/progress/7")
        remote.main.request("POST", "/shared", {"module": "friends", "fn": "collect"})
        self.assertFalse([f for ev, f in self.logged if ev == "main_call_hist"])
        lf.MAIN_HIST_SECONDS = 0.0
        remote.main.request("GET", "/progress/8")
        (hist,) = [f for ev, f in self.logged if ev == "main_call_hist"]
        self.assertEqual(hist["edges"], list(lf.MAIN_HIST_EDGES))
        self.assertEqual(hist["calls"]["GET /progress/#"]["n"], 4)
        self.assertEqual(sum(hist["calls"]["GET /progress/#"]["b"]), 4)
        self.assertEqual(hist["calls"]["POST /shared"]["n"], 1)      # shared calls by path
        self.assertGreater(hist["calls"]["GET /progress/#"]["ms"], 0)
        self.assertEqual(lf._KEEP["main_hist"]["calls"], {})         # started again

    def test_slow_calls_say_how_big_they_were(self):
        remote = FakeRemote()
        lf._KEEP["progress_remote"] = remote
        lf._time_main_requests()
        lf.MAIN_SLOW_MS = 5.0
        remote.main.request("POST", "/progress/1", {"state": "x" * 4096})
        (slow,) = [f for ev, f in self.logged if ev == "main_request_slow"]
        self.assertAlmostEqual(slow["req_kb"], 4.0, delta=0.2)
        self.assertLess(slow["reply_kb"], 0.1)

    def test_a_first_version_wrapper_is_replaced_not_wrapped_again(self):
        """A reload after the first version: each call timed once."""
        main = FakeMain()
        inner = main.request
        calls = []

        def make_v1(orig):                         # the first version: orig in its closure
            def timed(method, path, doc=None):
                calls.append("v1")
                return orig(method, path, doc)
            return timed
        main.request = make_v1(inner)
        main._timed_requests = True
        lf._KEEP["progress_remote"] = FakeRemote(main)
        lf._time_main_requests()
        self.assertEqual(main._timed_requests, lf.MAIN_TIMED_VERSION)
        lf.MAIN_SLOW_MS = 5.0
        self.assertEqual(main.request("GET", "/x"), (200, {"path": "/x"}))
        self.assertEqual(calls, [])                # the old wrapper is out of the path
        self.assertEqual(len([1 for ev, f in self.logged if ev == "main_request_slow"]), 1)
        lf._time_main_requests()                   # and a later reload leaves it be
        main.request("GET", "/x")
        self.assertEqual(len([1 for ev, f in self.logged if ev == "main_request_slow"]), 2)

    def test_the_pool_keeps_more_connections(self):
        remote = FakeRemote(PooledMain())
        lf._KEEP["progress_remote"] = remote
        self.assertEqual(lf._main_pool_size(), lf.MAIN_POOL_MAX_DEFAULT)
        self.assertEqual(remote.main.POOL_MAX, 12)
        self.assertEqual(remote.main.REUSE_SECONDS, lf.MAIN_REUSE_DEFAULT)    # was 20 s
        self.assertLess(lf.MAIN_REUSE_DEFAULT, lf.REGION_API_IDLE_DEFAULT)   # before the main server closes it
        lf._KEEP.pop("progress_remote", None)
        self.assertEqual(lf._main_pool_size(), 0)      # the main server has no pool


class SlowOverFloor(unittest.TestCase):
    """(Nov 28) a call is slow only when it is well over the link's own round trip."""
    def setUp(self):
        lf._KEEP.pop("main_floor", None)
        self.addCleanup(lf._KEEP.pop, "main_floor", None)
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        self.settings = {}
        lf.match_settings = lambda: self.settings

    def feed(self, values):
        return [lf._main_slow_limit(v) for v in values]

    def test_a_far_region_logs_only_the_really_slow(self):
        limits = self.feed([213.0] * 20)
        self.assertEqual(limits[0], lf.MAIN_SLOW_MS)          # too few calls yet: the plain line
        self.assertEqual(limits[-1], 313.0)                    # 213 + 100
        self.assertLess(220.0, lf._main_slow_limit(220.0))     # a normal Pacific call: not slow
        self.assertGreaterEqual(900.0, lf._main_slow_limit(900.0))

    def test_a_near_region_keeps_the_plain_line(self):
        self.feed([20.0] * 20)
        self.assertEqual(lf._main_slow_limit(160.0), lf.MAIN_SLOW_MS)

    def test_off(self):
        self.settings = {"main_slow_over_floor_ms": 0}
        self.feed([213.0] * 20)
        self.assertEqual(lf._main_slow_limit(213.0), lf.MAIN_SLOW_MS)


if __name__ == "__main__":
    unittest.main()
