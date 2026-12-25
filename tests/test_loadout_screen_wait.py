# SPDX-License-Identifier: AGPL-3.0-only
"""The round waits for everyone who was given the loadout screen (Dec 22, our own test, Sniper Match: the player without a
skin was in at once and played round 1 alone; the skin owner, 14 s later from the screen, came into a live round and sat
it out). By the game's own word (its EnterGame, then its 0x48), not a fixed time; "loadout_screen_wait"."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_load_wait import Base, REPLAY, login_flow, states  # noqa: E402

START = [b"\x94\x04", b"\x3b\x09"]


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class ScreenWait(Base):
    LAUNCHES = (b"screen-wait-lna", b"screen-wait-lnb")
    ACCOUNTS = (9161, 9162)

    def setUp(self):
        super().setUp()
        self.settings.update(load_wait_max=0.3)
        for t in (login_flow._SCREEN_COMING, login_flow._COMING):
            saved = dict(t)
            t.clear()
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        p = mock.patch.object(login_flow, "LOADOUT_SCREEN_SECONDS", 1.0)
        p.start()
        self.addCleanup(p.stop)

    def enter(self, s):
        login_flow._load_wait_join(s, False)
        out = login_flow.round_start_when_loaded(s)
        self.loaded(s)
        return out

    def test_the_round_waits_for_the_one_on_the_screen(self):
        login_flow.note_screen_coming(self.b.account_id)
        self.assertEqual(self.enter(self.a), [])
        time.sleep(0.6)                                  # past the usual limit
        self.assertEqual(self.a.pushed, [])
        self.assertTrue(login_flow._load_waiting_view(self.a.launch_id))        # the usual waiting picture
        self.enter(self.b)                               # picked: in, loaded, and both start at once
        for s in (self.a, self.b):
            self.assertEqual(states(s.pushed)[:2], START)
        self.assertFalse(login_flow._SCREEN_COMING)

    def test_in_but_still_loading(self):
        login_flow.note_screen_coming(self.b.account_id)
        self.enter(self.a)
        time.sleep(0.5)
        login_flow._load_wait_join(self.b, False)        # the same start, not a new one of its own
        self.assertEqual(login_flow.round_start_when_loaded(self.b), [])
        time.sleep(0.2)
        self.assertEqual(self.a.pushed, [])
        self.loaded(self.b)
        self.assertEqual(states(self.a.pushed)[:2], START)
        self.assertEqual(states(self.b.pushed)[:2], START)

    def test_the_longer_wait_has_an_end(self):
        login_flow.note_screen_coming(self.b.account_id)
        self.enter(self.a)
        time.sleep(1.6)
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_who_leaves_from_the_screen_is_not_waited_for(self):
        login_flow.note_screen_coming(self.b.account_id)
        self.enter(self.a)
        self.assertEqual(self.a.pushed, [])
        login_flow.screen_gone(self.b.account_id)
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_nobody_with_a_screen_or_the_setting_off(self):
        self.enter(self.a)
        self.assertEqual(states(self.a.pushed)[:2], START)
        login_flow._LOAD_WAIT.clear()
        self.settings["loadout_screen_wait"] = False
        login_flow.note_screen_coming(self.a.account_id)
        self.enter(self.b)
        self.assertEqual(states(self.b.pushed)[:2], START)

    def test_a_late_joiner_with_the_screen_starts_at_once(self):
        login_flow.note_screen_coming(self.b.account_id)
        login_flow._load_wait_join(self.b, True)
        self.assertFalse(login_flow._SCREEN_COMING)
        self.assertIn(b"\x94\x04", states(login_flow.round_start_when_loaded(self.b)))

    def test_a_match_worker_is_told(self):
        launch = b"screen-wait-lnw"
        ctx = {"a": 9163, "mode": 7, "region": None, "handle": "p", "screen": 1}
        self.addCleanup(login_flow._match_mode.pop, launch, None)
        self.addCleanup(lambda: login_flow._live_sessions.pop(id(login_flow._WORKER_LOBBY.pop(launch, None)), None))
        login_flow._worker_ctx(launch, ctx)
        self.assertIn(9163, login_flow._screens_coming())
        login_flow._worker_ctx(launch, dict(ctx, screen=None))
        self.assertNotIn(9163, login_flow._screens_coming())


if __name__ == "__main__":
    unittest.main()
