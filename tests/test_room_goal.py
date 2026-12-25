# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's own goal (Nov 15)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

SND = lf.SND_MODES[0]


class RoomGoal(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(bots._STATE.__setitem__, "room_goal", bots._STATE.get("room_goal"))

    def test_what_a_room_asks(self):
        with mock.patch.object(lf, "score_limit", lambda mode: 5 if mode == SND else 100):
            self._asks()

    def _asks(self):
        self.assertIsNone(lf._room_goal_asked({"mode": 1, "score": 100}))     # the mode's own
        self.assertEqual(lf._room_goal_asked({"mode": SND, "score": 9}), 9)
        self.assertEqual(lf._room_goal_asked({"mode": 1, "score": 50}), 50)
        self.assertIsNone(lf._room_goal_asked({"mode": 1, "score": 0}))
        for mode in (lf.CTF_MODES[0], lf.SCP_MODES[0], lf.GUNGAME_MODES[0], lf.BR_MODE, lf.TAKEOVER_MODE):
            self.assertIsNone(lf._room_goal_asked({"mode": mode, "score": 9}), mode)
        self.settings["room_score_goal"] = False
        self.assertIsNone(lf._room_goal_asked({"mode": SND, "score": 9}))

    def test_the_match_plays_to_it(self):
        with mock.patch.object(lf, "score_limit", lambda mode: 5):
            bots._STATE["room_goal"] = None
            self.assertEqual(lf.match_goal(SND), 5)
            bots._STATE["room_goal"] = 9
            self.assertEqual(lf.match_goal(SND), 9)
            self.assertEqual(lf.match_goal(lf.CTF_MODES[0]), 5)       # its own fixed goal
            self.assertEqual(lf._team_goal(1), 9)


if __name__ == "__main__":
    unittest.main()
