# SPDX-License-Identifier: AGPL-3.0-only
"""A round goes live once (Dec 23, the public version's dress rehearsal: 45 + 3b 0a came again with everybody's first
sub-action after the countdown; no recording has either). match_settings "round_live_once" (off unless set)."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf, matchstate  # noqa: E402
from test_load_wait import REPLAY, Base, states  # noqa: E402

LIVE = b"\x3b\x0a"


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LiveOnce(Base):
    LAUNCHES = (b"round-live-once1", b"round-live-once2")
    ACCOUNTS = (9071, 9072)

    def setUp(self):
        super().setUp()
        self.settings.update(countdown_live_wait=True, load_wait=False, round_live_once=True)
        p = mock.patch.object(lf, "COUNTDOWN_LIVE_SECONDS", 0.05)
        p.start()
        self.addCleanup(p.stop)
        for s in (self.a, self.b):
            for t in (lf._live_pending, lf._live_end):
                self.addCleanup(t.pop, s.launch_id, None)
            lf._live_told.discard(s.launch_id)
            self.addCleanup(lf._live_told.discard, s.launch_id)

    def test_nothing_with_the_first_shot(self):
        self.assertNotIn(LIVE, lf.round_start(self.a))
        time.sleep(0.4)
        self.assertEqual(self.a.pushed.count(LIVE), 1)
        self.assertEqual(lf.need_no_players(self.a), [])
        self.assertEqual(lf.need_no_players(self.a), [])

    def test_after_the_wait_for_everyone(self):
        self.settings["load_wait"] = True
        lf._load_wait_join(self.a, False)
        self.assertEqual(lf.round_start_when_loaded(self.a), [])
        self.loaded(self.a)
        self.assertEqual(states(self.a.pushed)[:2], [b"\x94\x04", b"\x3b\x09"])
        time.sleep(0.4)
        self.assertEqual(self.a.pushed.count(LIVE), 1)
        self.assertEqual(lf.need_no_players(self.a), [])

    def test_without_a_countdown_the_start_itself_says_it(self):
        self.settings["countdown_live_wait"] = False
        self.assertEqual(lf.round_start(self.a).count(LIVE), 1)
        self.assertEqual(lf.need_no_players(self.a), [])

    def test_a_round_mode_says_it_to_everyone(self):
        with mock.patch.object(lf, "_push_tcp"):
            lf._broadcast([LIVE])
        for s in (self.a, self.b):
            self.assertEqual(lf.need_no_players(s), [])

    def test_somebody_who_was_not_told_still_is(self):
        self.assertIn(LIVE, lf.need_no_players(self.a))

    def test_a_new_match_starts_afresh(self):
        lf._live_told.add(self.a.launch_id)
        try:
            lf.join_match(self.a, "a")
        except Exception:
            pass                                  # (the join's later parts need a whole server)
        self.assertNotIn(self.a.launch_id, lf._live_told)

    def test_off_as_before(self):
        self.settings["round_live_once"] = False
        lf.round_start(self.a)
        time.sleep(0.4)
        self.assertEqual(lf.need_no_players(self.a)[-1], LIVE)
        self.assertEqual(matchstate.MATCH.by_launch(self.a.launch_id).session, self.a)


if __name__ == "__main__":
    unittest.main()
