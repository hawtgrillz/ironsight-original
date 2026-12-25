# SPDX-License-Identifier: AGPL-3.0-only
"""A spectator's game sends the watched character's state too; it must not
reach anyone (Oct 31: others saw them float through walls
in Search and Destroy)."""
import unittest

from sightline_dev import bots, login_flow as lf, matchstate


class DropForeign(unittest.TestCase):
    def setUp(self):
        self.saved_players = dict(matchstate.MATCH.players)
        self.saved_bots = dict(bots._STATE["bots"])
        matchstate.MATCH.players.clear()
        bots._STATE["bots"].clear()
        self.saved_settings = lf.match_settings
        lf.match_settings = lambda: {}
        self.me = matchstate.Player(b"A" * 16, 101, "me", 0x41ac, 0, None)
        self.mate = matchstate.Player(b"B" * 16, 102, "mate", 0x511, 1, None)
        for p in (self.me, self.mate):
            matchstate.MATCH.players[p.launch_id] = p
        bots._STATE["bots"][0x41b0] = {"id": b"\x01\x00\x7f\x00", "team": 0}

    def tearDown(self):
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved_players)
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved_bots)
        lf.match_settings = self.saved_settings
        lf._foreign_dropped.pop(self.me.launch_id, None)

    def test_watched_teammate_left_out(self):
        chars = [(0x41ac, b"own"), (0x511, b"watched")]
        self.assertEqual(lf._drop_foreign(chars, self.me), [(0x41ac, b"own")])

    def test_bot_left_out(self):
        self.assertEqual(lf._drop_foreign([(0x41b0, b"x")], self.me), [])

    def test_own_and_unknown_kept(self):
        chars = [(0x41ac, b"own"), (0x9999, b"something of mine")]
        self.assertIs(lf._drop_foreign(chars, self.me), chars)

    def test_a_teammates_old_id_left_out(self):
        bots._RENAMED[0x4170] = 0x511
        self.addCleanup(bots._RENAMED.pop, 0x4170, None)
        self.assertEqual(lf._drop_foreign([(0x4170, b"old")], self.me), [])

    def test_setting(self):
        lf.match_settings = lambda: {"drop_foreign_states": False}
        chars = [(0x41ac, b"own"), (0x511, b"watched")]
        self.assertIs(lf._drop_foreign(chars, self.me), chars)


if __name__ == "__main__":
    unittest.main()
