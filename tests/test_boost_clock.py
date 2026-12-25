# SPDX-License-Identifier: AGPL-3.0-only
"""Boost clocks paused for matches that give no XP or GP (Nov 10): the time such a match took goes
back to every boost that ran during it, on the main server (boostclock.py,
a shared call from a regional or the test server)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import boostclock, login_flow as lf, progress as pg, shared  # noqa: E402


class GiveBack(unittest.TestCase):
    NOW = 1_800_000_000

    def test_a_boost_running_through_the_match_gets_all_of_it_back(self):
        st = {"boosts": {"exp": self.NOW + 7200, "gp": self.NOW + 60}}
        added = pg.give_back_boosts(st, 600, now=self.NOW)
        self.assertEqual(added, {"exp": 600, "gp": 600})
        self.assertEqual(st["boosts"], {"exp": self.NOW + 7800, "gp": self.NOW + 660})

    def test_one_that_ran_out_during_it_runs_again_for_the_part_it_ran(self):
        st = {"boosts": {"bp": self.NOW - 100}}             # out 100 s before a 600 s match ended
        self.assertEqual(pg.give_back_boosts(st, 600, now=self.NOW), {"bp": 500})
        self.assertEqual(st["boosts"]["bp"], self.NOW + 500)

    def test_one_over_before_the_match_stays_over(self):
        st = {"boosts": {"exp": self.NOW - 700}}
        self.assertEqual(pg.give_back_boosts(st, 600, now=self.NOW), {})
        self.assertEqual(st["boosts"]["exp"], self.NOW - 700)


class JsonRemote:
    """The main server in the same process, every call through JSON."""

    def __init__(self):
        self.calls = []

    def __call__(self, module, fn, args, kwargs):
        self.calls.append((module, fn))
        req = json.loads(json.dumps({"module": module, "fn": fn, "args": args, "kwargs": kwargs}))
        out = shared.serve("bug", req["module"], req["fn"], req["args"], req["kwargs"])
        return json.loads(json.dumps({"result": out}))["result"]


class Pause(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        saved = pg.settings
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[7])
        self.addCleanup(setattr, pg, "settings", saved)
        p = mock.patch.object(pg, "STORE", pg.Store(os.path.join(self.tmp, "progress.json")))
        p.start()
        self.addCleanup(p.stop)

    def boosts(self, aid):
        return pg.peek(aid).get("boosts") or {}

    def test_a_bug_hunters_match_gives_the_main_server_s_boost_its_time_back(self):
        until = int(time.time()) + 86400
        pg.update(7, lambda st: st.setdefault("boosts", {}).update(exp=until))
        remote = JsonRemote()
        shared.set_remote(remote)                              # a test server (regional) server
        self.addCleanup(shared.set_remote, None)
        added = boostclock.pause(7, 900)
        self.assertEqual(remote.calls, [("boosts", "pause")])
        self.assertEqual(added, {"exp": 900})
        self.assertAlmostEqual(self.boosts(7)["exp"], until + 900, delta=2)

    def test_short_stays_and_accounts_without_boosts_write_nothing(self):
        self.assertEqual(boostclock.pause(7, 10), {})
        rev = pg.peek(7).get("rev", 0)
        self.assertEqual(boostclock.pause(7, 900), {})          # no boost ran
        self.assertEqual(pg.peek(7).get("rev", 0), rev)

    def test_the_time_is_capped_at_a_match_s_longest(self):
        until = int(time.time()) + 30 * 86400
        pg.update(7, lambda st: st.setdefault("boosts", {}).update(gp=until))
        added = boostclock.pause(7, 10 ** 9)
        self.assertEqual(added, {"gp": pg.MAX_MATCH_SECONDS})


class Hooks(unittest.TestCase):
    def setUp(self):
        self.calls, self.done = [], threading.Event()

        def fake(aid, seconds):
            self.calls.append((aid, seconds))
            self.done.set()
            return {}
        p = mock.patch.object(lf.boostclock, "pause", fake)
        p.start()
        self.addCleanup(p.stop)
        lf._BOOST_CLOCK.clear()
        self.addCleanup(lf._BOOST_CLOCK.clear)
        lf._CUSTOM_MATCH.discard(55)
        self.addCleanup(lf._CUSTOM_MATCH.discard, 55)

    def settings(self, **kw):
        p = mock.patch.object(lf, "match_settings", lambda: dict(kw))
        p.start()
        self.addCleanup(p.stop)

    def test_which_matches_pause_the_clock(self):
        self.settings()
        self.assertFalse(lf._boost_clock_pauses(55))           # Quick Play
        lf._CUSTOM_MATCH.add(55)
        self.assertTrue(lf._boost_clock_pauses(55))            # a custom room's match
        self.settings(custom_match_progress=True)
        self.assertFalse(lf._boost_clock_pauses(55))           # custom matches count again: no pause
        lf._CUSTOM_MATCH.discard(55)
        self.settings(sandbox=True)
        self.assertTrue(lf._boost_clock_pauses(55))            # the test server: every match
        self.settings(sandbox=True, boost_pause_sandbox=False)
        self.assertFalse(lf._boost_clock_pauses(55))

    def test_the_end_gives_the_match_time_back_once(self):
        lf._BOOST_CLOCK[55] = 1000.0
        lf._boost_clock_stop(55, now=1600.0)
        self.assertTrue(self.done.wait(2))
        self.assertEqual(self.calls, [(55, 600)])
        lf._boost_clock_stop(55, now=1700.0)                   # leaving after it: nothing more
        time.sleep(0.05)
        self.assertEqual(self.calls, [(55, 600)])

    def test_a_short_stay_is_not_sent(self):
        lf._BOOST_CLOCK[55] = 1000.0
        lf._boost_clock_stop(55, now=1010.0)
        time.sleep(0.05)
        self.assertEqual(self.calls, [])
        self.assertNotIn(55, lf._BOOST_CLOCK)


if __name__ == "__main__":
    unittest.main()
