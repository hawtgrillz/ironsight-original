# SPDX-License-Identifier: AGPL-3.0-only
"""Six a side (Oct 26): a real player joining a full team takes a
bot's place."""
import struct
import unittest

from sightline_dev import bots, login_flow as lf, matchstate


class TeamCap(unittest.TestCase):
    def setUp(self):
        self.saved_bots = dict(bots._STATE["bots"])
        self.saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        bots._STATE["bots"].clear()
        for i, (team, hp) in enumerate(((1, 100), (1, 0), (1, 100), (0, 100), (0, 100))):
            bots._STATE["bots"][0x3000 + i] = {"id": struct.pack("<I", 0x700 + i), "team": team, "hp": hp}
        self.saved_settings = lf.match_settings
        lf.match_settings = lambda: {}

    def tearDown(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved_bots)
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved_players)
        lf.match_settings = self.saved_settings

    def humans(self, team, n):
        for i in range(n):
            p = matchstate.Player(bytes([team, i]) * 8, 100 + team * 10 + i, "p", 0x500 + team * 16 + i, i, None)
            p.team = team
            matchstate.MATCH.players[p.launch_id] = p

    def test_room_left(self):
        self.humans(1, 3)                       # 3 players + 3 bots = 6
        self.assertEqual(lf._bots_make_room(1, 1), [])
        self.assertEqual(len(bots._STATE["bots"]), 5)

    def test_a_full_team_drops_bots_dead_first(self):
        self.humans(1, 5)                       # 5 + 3 bots: two go
        out = lf._bots_make_room(1, 1)
        self.assertEqual(out, [b"\xb0" + struct.pack("<I", 0x701), b"\xb0" + struct.pack("<I", 0x702)])
        self.assertEqual(sorted(bots._STATE["bots"]), [0x3000, 0x3003, 0x3004])

    def test_other_team_untouched(self):
        self.humans(0, 6)
        out = lf._bots_make_room(0, 1)
        self.assertEqual(len(out), 2)
        self.assertEqual([b["team"] for b in bots._STATE["bots"].values()], [1, 1, 1])

    def test_free_for_all_keeps_to_its_eight(self):
        # Oct 27, the owner: rooms filled with bots; Free For All holds the mode's
        # player_max (8) players and bots together
        self.humans(1, 6)
        out = lf._bots_make_room(1, 2)                  # 6 players + 5 bots: three go
        self.assertEqual(len(out), 3)
        self.assertEqual(len(bots._STATE["bots"]), 2)

    def test_duel_a_player_takes_the_bots_place_on_their_side(self):
        # Nov 7, a player: a custom Duel's 1v1 got a bot beside the
        # player who loaded second
        self.humans(0, 1)
        out = lf._bots_make_room(0, lf.DUEL)
        self.assertEqual(len(out), 2)
        self.assertEqual([b["team"] for b in bots._STATE["bots"].values()], [1, 1, 1])
        self.humans(1, 1)                               # each side has a player: no bots
        self.assertEqual(len(lf._bots_make_room(1, lf.DUEL)), 3)
        self.assertEqual(bots._STATE["bots"], {})

    def test_duel_bot_goes_on_the_side_with_no_player(self):
        self.assertEqual(lf.duel_bot_split(1), {1: 0, 0: 1})       # nobody in yet
        self.humans(0, 1)
        self.assertEqual(lf.duel_bot_split(1), {0: 0, 1: 1})
        self.humans(1, 1)
        self.assertEqual(lf.duel_bot_split(2), {0: 0, 1: 0})

    def test_duel_old_way_is_a_setting_away(self):
        lf.match_settings = lambda: {"duel_bot_side": False}
        self.humans(0, 1)
        self.assertEqual(lf.duel_bot_split(1), {1: 0, 0: 1})
        self.assertEqual(lf._bots_make_room(0, lf.DUEL), [])

    def test_setting(self):
        lf.match_settings = lambda: {"team_cap": 0}
        self.humans(1, 6)
        self.assertEqual(lf._bots_make_room(1, 1), [])


if __name__ == "__main__":
    unittest.main()
