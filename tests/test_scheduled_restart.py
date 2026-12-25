# SPDX-License-Identifier: AGPL-3.0-only
"""the owner, Oct 30: the game servers restart at 09:00 UTC Oct 31,
once no match is on, so the connection-layer code goes live."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402


class FakeSession:
    push = staticmethod(lambda *_a: None)


class ScheduledRestart(unittest.TestCase):
    def setUp(self):
        saved = (lf._PROCESS_STARTED, dict(matchstate.MATCH.players), lf.match_settings)
        self.addCleanup(lambda: (setattr(lf, "_PROCESS_STARTED", saved[0]), matchstate.MATCH.players.clear(),
                                 matchstate.MATCH.players.update(saved[1]), setattr(lf, "match_settings", saved[2])))
        # the background thread checks too: never really stop the test run
        real_restart = lf._restart_now
        lf._restart_now = lambda: None
        self.addCleanup(setattr, lf, "_restart_now", real_restart)
        matchstate.MATCH.players.clear()
        lf._PROCESS_STARTED = lf.RESTART_AT - 3 * 86400       # running since Oct 28
        lf.match_settings = lambda: {}

    def test_after_the_hour_with_no_match(self):
        self.assertFalse(lf.restart_due(lf.RESTART_AT - 60))
        self.assertTrue(lf.restart_due(lf.RESTART_AT + 1))

    def test_waits_for_the_match(self):
        p = matchstate.Player(b"R" * 16, 7, "r", matchstate.FIRST_ENTITY, 0, FakeSession())
        matchstate.MATCH.players[p.launch_id] = p
        self.assertFalse(lf.restart_due(lf.RESTART_AT + 1))
        lf._finished.add(p.launch_id)                            # on the results screen
        self.addCleanup(lf._finished.discard, p.launch_id)
        self.assertTrue(lf.restart_due(lf.RESTART_AT + 1))

    def test_once_only_and_can_be_off(self):
        lf._PROCESS_STARTED = lf.RESTART_AT + 30                 # the new process
        self.assertFalse(lf.restart_due(lf.RESTART_AT + 60))
        lf._PROCESS_STARTED = lf.RESTART_AT - 100
        lf.match_settings = lambda: {"scheduled_restart": False}
        self.assertFalse(lf.restart_due(lf.RESTART_AT + 60))


if __name__ == "__main__":
    unittest.main()
