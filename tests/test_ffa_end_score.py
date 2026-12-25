# SPDX-License-Identifier: AGPL-3.0-only
"""Free For All's end screen showed every kill of the match on one side (Nov 28: 61 / 84 for a 30-kill
goal): each player gets an UpdateTeamScore 3e before 3b 0e, their own kills (EDEN, where the game drew that
count) against the best of everyone else's (NAF). "ffa_end_score": false = none."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402


class P:
    def __init__(self, aid):
        self.account_id = aid


class FfaEndScore(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        kills = {11: 30, 12: 17, 900: 22}
        players = {b"a": P(11), b"b": P(12)}
        for pt in (mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings)),
                   mock.patch.object(login_flow.bots, "stats_for_pid", lambda pid: {"kills": kills.get(pid, 0)}),
                   mock.patch.object(login_flow, "_bot_names", lambda: [(900, "Bot")]),
                   mock.patch.object(matchstate.MATCH, "players", players)):
            pt.start()
            self.addCleanup(pt.stop)

    def test_mine_against_the_best_other(self):
        out = login_flow._ffa_end_score(P(11))
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0]), 13)                       # as the official 3e
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (22, 30))     # NAF: best other, EDEN: mine
        out = login_flow._ffa_end_score(P(12))
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (30, 17))

    def test_off(self):
        self.settings["ffa_end_score"] = False
        self.assertEqual(login_flow._ffa_end_score(P(11)), [])


if __name__ == "__main__":
    unittest.main()
