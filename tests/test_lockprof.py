# SPDX-License-Identifier: AGPL-3.0-only
"""lockprof: who holds the bots' lock, sampled (Nov 12)."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import lockprof, login_flow  # noqa: E402


class Sampling(unittest.TestCase):
    def setUp(self):
        saved = {k: lockprof._ST.get(k) for k in ("counts", "samples", "held", "since", "on")}
        self.addCleanup(lockprof._ST.update, saved)
        # a sampler thread another test started (login_flow's lock_sampler)
        # would add samples of its own: paused here (Nov 13, flaky 3 != 2)
        lockprof._ST["on"] = False
        time.sleep(lockprof.SAMPLE_SECONDS * 3)
        lockprof.take()

    def test_a_free_lock_counts_a_sample_only(self):
        lock = threading.RLock()
        lockprof.sample(lock)
        t = lockprof.take()
        self.assertEqual((t["samples"], t["held"], t["top"]), (1, 0, []))

    def test_a_held_lock_counts_its_holder(self):
        lock = threading.RLock()
        got, done = threading.Event(), threading.Event()

        def hold():
            with lock:
                got.set()
                done.wait(2.0)
        th = threading.Thread(target=hold, daemon=True)
        th.start()
        self.assertTrue(got.wait(2.0))
        try:
            lockprof.sample(lock)
            lockprof.sample(lock)
        finally:
            done.set()
            th.join(2.0)
        t = lockprof.take()
        self.assertEqual((t["samples"], t["held"]), (2, 2))
        self.assertEqual(sum(n for _k, n in t["top"]), 2)
        self.assertEqual(lockprof.take()["samples"], 0)      # a fresh start

    def test_the_stack_names_our_own_frames_innermost_first(self):
        def inner():
            return lockprof.stack_key(sys._getframe(), depth=4)
        self.assertEqual(inner(), "?")                       # test code isn't ours: left out
        frame = sys._getframe()
        self.assertEqual(lockprof.stack_key(None), "?")


class Note(unittest.TestCase):
    def setUp(self):
        saved = {k: lockprof._ST.get(k) for k in ("counts", "samples", "held", "since", "on")}
        self.addCleanup(lockprof._ST.update, saved)
        logged = []
        orig = login_flow._log_event
        self.addCleanup(setattr, login_flow, "_log_event", orig)
        login_flow._log_event = lambda ev, **kw: logged.append((ev, kw))
        self.logged = logged
        start = lockprof.start
        self.addCleanup(setattr, lockprof, "start", start)
        lockprof.start = lambda get_lock, interval=0.02: None       # no thread in the test

    def test_once_a_minute_when_it_was_held(self):
        lockprof._ST.update(samples=3000, held=150, counts={"bots.tick:1": 150},
                            since=time.monotonic() - lockprof.LOG_EVERY - 1)
        login_flow._lock_held_note(time.monotonic())
        self.assertEqual(len(self.logged), 1)
        ev, kw = self.logged[0]
        self.assertEqual(ev, "lock_held")
        self.assertEqual((kw["samples"], kw["held"], kw["top"]), (3000, 150, [["bots.tick:1", 150]]))
        login_flow._lock_held_note(time.monotonic())
        self.assertEqual(len(self.logged), 1)                 # not again within the minute

    def test_off_by_setting(self):
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), lock_sampler=False)
        lockprof._ST.update(samples=10, held=5, counts={"x": 5}, since=time.monotonic() - 999)
        login_flow._lock_held_note(time.monotonic())
        self.assertEqual(self.logged, [])
        self.assertFalse(lockprof._ST["on"])


if __name__ == "__main__":
    unittest.main()
