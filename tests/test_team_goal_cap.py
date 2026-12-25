# SPDX-License-Identifier: AGPL-3.0-only
"""A team's score stops at the goal (Nov 15: Cruise Team
Deathmatch ended EDEN 101 / 100): a kill landing after the 100th, before
the round thread ended the match, still counted, on the server and in the
games (KillPlayer's team point)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402


def team_point(msg):
    return struct.unpack_from("<H", msg, 12)[0]


class TeamGoal(unittest.TestCase):
    def setUp(self):
        for key in ("team_goal", "score", "finished", "team_point_hook"):
            self.addCleanup(bots._STATE.__setitem__, key, bots._STATE.get(key))
        bots._STATE["finished"] = False
        bots._STATE["team_point_hook"] = None
        bots._STATE["score"] = {0: 98, 1: 99}
        bots._STATE["team_goal"] = 100

    def test_the_hundredth_counts_the_next_does_not(self):
        self.assertEqual(bots._team_point(), 1)
        bots._add_team_point(1)                                   # EDEN's 100th
        self.assertEqual(bots._STATE["score"], {0: 98, 1: 100})
        self.assertEqual(bots._team_point(), 0)                   # the next kill message: no point
        bots._add_team_point(1)
        bots._add_team_point(0)
        self.assertEqual(bots._STATE["score"], {0: 98, 1: 100})

    def test_no_goal_no_cap(self):
        bots._STATE["team_goal"] = None
        bots._STATE["score"] = {0: 0, 1: 100}
        bots._add_team_point(1)
        self.assertEqual(bots._STATE["score"][1], 101)
        self.assertEqual(bots._team_point(), 1)

    def test_which_modes_have_a_goal(self):
        settings = {}
        with mock.patch.object(lf, "match_settings", lambda: dict(settings)), \
                mock.patch.object(lf, "score_limit", lambda mode: 100):
            self.assertEqual(lf._team_goal(1), 100)                # Team Deathmatch
            for mode in (2, lf.GUNGAME_MODES[0], lf.CTF_MODES[0], lf.SCP_MODES[0], lf.SND_MODES[0],
                         lf.BR_MODE, lf.TAKEOVER_MODE, None):
                self.assertIsNone(lf._team_goal(mode), mode)
            settings["team_score_cap"] = False
            self.assertIsNone(lf._team_goal(1))


if __name__ == "__main__":
    unittest.main()
