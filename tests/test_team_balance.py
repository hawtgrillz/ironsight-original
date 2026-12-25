# SPDX-License-Identifier: AGPL-3.0-only
"""Team balance (Oct 27): a real player joining a team match goes to the
team with fewer real players, and on a tie to the one behind."""
import unittest

from sightline_dev import login_flow as lf
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401


class P:
    def __init__(self, aid, team):
        self.account_id, self.team = aid, team


class TeamBalance(unittest.TestCase):
    def setUp(self):
        self.kills = {}
        self.scores = {0: 0, 1: 0}
        saved_stats, saved_scores = lf.bots.stats_for_pid, lf._team_scores
        lf.bots.stats_for_pid = lambda aid: {"kills": self.kills.get(aid, 0)}
        lf._team_scores = lambda mode: dict(self.scores)
        self.addCleanup(setattr, lf.bots, "stats_for_pid", saved_stats)
        self.addCleanup(setattr, lf, "_team_scores", saved_scores)

    def test_the_smaller_team_first(self):
        self.assertEqual(lf.balanced_team(1, []), 1)
        # Front Line: the first one attacks (NAF), as only NAF can capture
        # (Nov 5: three Front Line games, always defending)
        self.assertEqual(lf.balanced_team(lf.FRN_MODE, []), 0)
        self.assertEqual(lf.balanced_team(lf.FRN_MODE, [P(1, 0)]), 1)     # then balanced
        self.assertEqual(lf.balanced_team(1, [P(1, 1)]), 0)
        self.scores = {0: 0, 1: 40}                     # even the team far ahead, when it has fewer
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0), P(3, 0)]), 1)

    def test_a_tie_goes_to_the_team_behind(self):
        self.scores = {0: 3, 1: 25}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)]), 0)
        self.scores = {0: 25, 1: 3}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)]), 1)

    def test_then_the_team_with_fewer_kills(self):
        self.kills = {1: 2, 2: 9}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)]), 1)
        self.kills = {1: 9, 2: 2}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)]), 0)

    def test_rounds_in_search_and_destroy(self):
        saved = dict(lf.snd.S)
        self.addCleanup(lambda: (lf.snd.S.clear(), lf.snd.S.update(saved)))
        lf.snd.S["score"] = {0: 4, 1: 1}
        self.scores = {0: 0, 1: 50}                     # kills don't decide a round mode
        self.assertEqual(lf.balanced_team(lf.RECORDED_MODE, [P(1, 1), P(2, 0)]), 1)


if __name__ == "__main__":
    unittest.main()
