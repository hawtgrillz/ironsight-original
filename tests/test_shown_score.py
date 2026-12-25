# SPDX-License-Identifier: AGPL-3.0-only
"""The score the players' games show ends the match too (Oct 26: TDM went
past 100)."""
import struct
import unittest

from sightline_dev import bots, login_flow as lf, matchstate


def ae(killer, victim):
    return b"\xae\x00" + struct.pack("<IIHHIHIII", killer, victim, 1, 1, 0, 1, killer, 0, 0) + b"\x01\x00\x01\x00\x01"


class ShownScore(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(matchstate.MATCH.players), dict(lf._round_clock), set(lf._finished),
                      dict(bots._PLAYERS), dict(bots._STATE["bots"]), dict(bots._STATE.get("score", {})))
        matchstate.MATCH.players.clear()
        lf._SHOWN_SCORE.clear()
        self.mine = []
        sess = type("S", (), {"push": self.mine.append})()
        self.p = matchstate.Player(b"z" * 16, 9, "z", 0x4d1, 0, sess)
        self.p.team = 1
        matchstate.MATCH.players[self.p.launch_id] = self.p
        lf._round_clock[self.p.launch_id] = 1.0
        lf._finished.discard(self.p.launch_id)
        bots._PLAYERS[0x4d1] = {"team": 1}
        bots._STATE["bots"] = {0x3001: {"team": 0}}
        bots._STATE["score"] = {0: 0, 1: 0}

    def tearDown(self):
        matchstate.MATCH.players.clear(); matchstate.MATCH.players.update(self.saved[0])
        lf._round_clock.clear(); lf._round_clock.update(self.saved[1])
        lf._finished.clear(); lf._finished.update(self.saved[2])
        bots._PLAYERS.clear(); bots._PLAYERS.update(self.saved[3])
        bots._STATE["bots"] = self.saved[4]; bots._STATE["score"] = self.saved[5]
        lf._SHOWN_SCORE.clear()

    def test_counts_what_the_game_was_sent(self):
        lf._push_tcp(self.p, [b"\x3e" + struct.pack("<IIII", 0, 95, 3, 0) + bytes(8)])
        self.assertEqual(lf._SHOWN_SCORE[self.p.launch_id], {0: 95, 1: 3})
        lf._push_tcp(self.p, [ae(0x3001, 0x4d1)] * 4 + [ae(0x4d1, 0x3001), ae(0x4d1, 0x4d1)])
        self.assertEqual(lf._SHOWN_SCORE[self.p.launch_id], {0: 99, 1: 4})
        self.assertFalse(lf._score_reached(1))           # the server's own count is 0
        lf._push_tcp(self.p, [ae(0x3001, 0x4d1)])
        self.assertTrue(lf._score_reached(1))            # shown 100
        self.assertEqual(lf._team_scores(1), {0: 100, 1: 4})

    def test_finished_players_dont_count(self):
        lf._push_tcp(self.p, [b"\x3e" + struct.pack("<IIII", 0, 100, 3, 0) + bytes(8)])
        lf._finished.add(self.p.launch_id)
        self.assertFalse(lf._score_reached(1))


if __name__ == "__main__":
    unittest.main()
