# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 9, a player's report: the server ended a Team Deathmatch at 100:94 while one game's
own count stood at 94:89. Each player gets an UpdateTeamScore 3e with the final score just before 3b 0e (team
modes scored by kills); none in the modes with their own score; "team_end_score": false = none."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402


class P:
    def __init__(self, aid, launch):
        self.account_id = aid
        self.launch_id = launch


class TeamEndScore(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.logged = []
        players = {b"a": P(11, b"a"), b"b": P(12, b"b")}
        for pt in (mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings)),
                   mock.patch.object(matchstate.MATCH, "players", players),
                   mock.patch.dict(login_flow.bots._STATE, {"score": {0: 100, 1: 94}, "live_at": 123.0}),
                   mock.patch.dict(login_flow._SHOWN_SCORE, {b"a": {0: 100, 1: 94}, b"b": {0: 94, 1: 89}},
                                   clear=True),
                   mock.patch.dict(login_flow._TEAM_END_LOGGED, {}, clear=True),
                   mock.patch.object(login_flow, "_log_event", lambda ev, **f: self.logged.append((ev, f)))):
            pt.start()
            self.addCleanup(pt.stop)

    def test_final_score_before_the_end_screen(self):
        out = login_flow._team_end_score(P(12, b"b"), 1)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][:5], b"\x3e\x01\x00\x26\x00")
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (100, 94))
        self.assertEqual(len(out[0]), 25)                       # as Capture the Flag's / Cyborg's
        login_flow._team_end_score(P(11, b"a"), 1)
        ends = [f for ev, f in self.logged if ev == "end_scores"]
        self.assertEqual(len(ends), 1)                          # once a match
        self.assertEqual(ends[0]["shown"]["12"][:2], [94, 89])
        self.assertEqual(ends[0]["server"], [100, 94])

    def test_not_in_modes_with_their_own_score(self):
        for mode in (login_flow.FFA_MODES[0], login_flow.SND_MODES[0], login_flow.CTF_MODES[0],
                     login_flow.SCP_MODES[0], login_flow.DUEL, login_flow.GDM):
            self.assertEqual(login_flow._team_end_score(P(11, b"a"), mode), [], mode)

    def test_off(self):
        self.settings["team_end_score"] = False
        self.assertEqual(login_flow._team_end_score(P(11, b"a"), 1), [])


if __name__ == "__main__":
    unittest.main()
