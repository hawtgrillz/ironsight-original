# SPDX-License-Identifier: AGPL-3.0-only
"""The end of a match shows the winners on the podium (Oct 23, the owner: EDEN won
Team Deathmatch and the podium showed NAF).

Official FinishGame 51 carries the recipient's view: their team's score,
the other team's, their team, and a result 0 won / 1 lost / 2 draw. In 41
TDM matches (teams told apart by who killed whom) every one fits, on both
teams: e.g. 30.rep, team 1, 100-80, result 0; 32.rep, team 1, 91-100,
result 1; a player 15 62, team 0, 100-68, result 0.
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def parse(m):
    return struct.unpack("<IIBIB", m[1:])


class Finish(unittest.TestCase):
    def test_winner_sees_own_score_first_and_a_win(self):
        self.assertEqual(parse(lf.team_finish(1, {0: 80, 1: 100})), (100, 80, 1, 0, 0))

    def test_loser_on_team_0(self):
        self.assertEqual(parse(lf.team_finish(0, {0: 80, 1: 100})), (80, 100, 0, 0, 1))

    def test_both_teams_agree_on_who_won(self):
        for scores in ({0: 100, 1: 43}, {0: 72, 1: 100}):
            a, b = parse(lf.team_finish(0, scores)), parse(lf.team_finish(1, scores))
            self.assertEqual((a[0], a[1]), (b[1], b[0]))
            self.assertEqual({a[4], b[4]}, {0, 1})

    def test_draw(self):
        self.assertEqual(parse(lf.team_finish(1, {0: 4, 1: 4}))[4], 2)


if __name__ == "__main__":
    unittest.main()
