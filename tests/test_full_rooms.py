# SPDX-License-Identifier: AGPL-3.0-only
"""Rooms filled with bots (Oct 27, the owner): six a side in team modes, the
mode's player_max (8) in Free For All, a joining player taking a bot's
place."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, matchstate  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAY = _REPLAY_17


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class FullRooms(unittest.TestCase):
    def setUp(self):
        self.saved_replay = lf.REPLAY_PATH
        lf.REPLAY_PATH = REPLAY
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["finished"] = False
        bots._STATE["score"] = {0: 0, 1: 0}
        self.settings = dict(lf.match_settings(), bots_per_team=6, team_cap=6, pvp_teams=True)
        self.patches = [mock.patch.object(lf, "match_settings", lambda: self.settings),
                        mock.patch.object(bots, "BOTS_ENABLED", True)]
        for p in self.patches:
            p.start()
        self.handler = lf.make_login_handler(None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        lf.REPLAY_PATH = self.saved_replay
        bots.TEAM_BOTS = None
        bots.set_weapon_profile(None)
        matchstate.MATCH.players.clear()
        bots._STATE["bots"] = {}

    def join(self, mode, lid, aid):
        from ironsight_retail.protocol import Frame

        class Sess:
            def __init__(self):
                self.launch_id, self.account_id, self.pushed = lid, aid, []
                self.push = self.pushed.append
        s = Sess()
        lf._match_mode[s.launch_id] = mode
        return list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))

    def sides(self):
        out = {0: 0, 1: 0}
        for b in bots._STATE["bots"].values():
            out[b["team"]] = out.get(b["team"], 0) + 1
        for p in matchstate.MATCH.players.values():
            t = lf.player_team(p)
            out[t] = out.get(t, 0) + 1
        return out

    def test_team_match_is_six_a_side(self):
        self.join(1, b"A" * 16, 7)
        self.assertEqual(self.sides(), {0: 6, 1: 6})           # 11 bots and the player
        self.join(1, b"B" * 16, 8)                              # a second player takes a bot's place
        self.assertEqual(self.sides(), {0: 6, 1: 6})
        self.assertEqual(len(bots._STATE["bots"]), 10)

    def test_back_into_the_same_match_keeps_the_side(self):
        """Oct 27, a player: two players who saw each other as enemies could not
        hurt each other. A player queueing again into the match they were in
        got a new side on the server; the others' games kept the first one."""
        import time as _t
        a, b = b"A" * 16, b"B" * 16
        self.join(1, a, 7)
        self.join(1, b, 8)
        first = lf.player_team(matchstate.MATCH.by_launch(a))
        self.assertNotEqual(first, lf.player_team(matchstate.MATCH.by_launch(b)))
        lf._round_clock[b] = _t.monotonic()                 # b still playing
        lf._finished.discard(b)
        self.addCleanup(lf._round_clock.pop, b, None)
        saved = lf._team_scores
        self.addCleanup(setattr, lf, "_team_scores", saved)
        # the balance alone would now put a on the other side (a tie, a's
        # side far ahead)
        lf._team_scores = lambda mode: {first: 90, 1 - first: 10}
        lf._finished.add(a)
        self.join(1, a, 7)
        self.assertEqual(lf.player_team(matchstate.MATCH.by_launch(a)), first)
        # a match with the others not playing any more: balanced again (b's
        # side has one real player, so a goes to the other one)
        lf._round_clock.pop(b, None)
        lf._team_scores = lambda mode: {first: 10, 1 - first: 90}
        matchstate.MATCH.by_launch(a).team = 1 - first      # as if a had been put on b's side
        self.join(1, a, 7)
        self.assertEqual(lf.player_team(matchstate.MATCH.by_launch(a)), first)

    def test_free_for_all_fills_to_eight(self):
        self.join(2, b"C" * 16, 9)
        self.assertEqual(len(bots._STATE["bots"]) + len(matchstate.MATCH.players), 8)


if __name__ == "__main__":
    unittest.main()
