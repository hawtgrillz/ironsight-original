# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's player limit counts its teams only (Nov 21, 'Custom games': spectators couldn't join a full 10-player room).
custom_rooms.PLAYERS_ONLY / SPECTATORS_ON (login_flow: "room_max_players_only",
"room_spectators")."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import custom_rooms as cr  # noqa: E402


class PlayersOnly(unittest.TestCase):
    def setUp(self):
        self.saved = (cr.PLAYERS_ONLY, cr.SPECTATORS_ON, dict(cr._ROOMS), dict(cr._OF))
        self.on = {"players_only": True, "spectators": True}
        cr.PLAYERS_ONLY = lambda: self.on["players_only"]
        cr.SPECTATORS_ON = lambda: self.on["spectators"]
        cr._ROOMS.clear()
        cr._OF.clear()
        self.rid = 777
        cr._ROOMS[self.rid] = {"id": self.rid, "members": [], "teams": {}, "ready": [], "max": 4,
                               "password": "", "sub_type": 0, "master": 1, "status": 0, "touched": 0}
        for aid in (1, 2, 3, 4):
            room, why = cr.join(aid, self.rid)
            self.assertEqual(why, "")

    def tearDown(self):
        cr.PLAYERS_ONLY, cr.SPECTATORS_ON = self.saved[0], self.saved[1]
        cr._ROOMS.clear(); cr._ROOMS.update(self.saved[2])
        cr._OF.clear(); cr._OF.update(self.saved[3])

    def test_a_full_room_takes_a_spectator(self):
        room, why = cr.join(5, self.rid)
        self.assertEqual(why, "")
        self.assertEqual(room["teams"][5], cr.TEAM_SPECTATOR)

    def test_the_spectator_cannot_take_a_team_place(self):
        cr.join(5, self.rid)
        self.assertIsNone(cr.set_team(5, cr.TEAM_EDEN))
        cr.leave(4)                                       # a place frees up
        self.assertIsNotNone(cr.set_team(5, cr.TEAM_EDEN))

    def test_a_player_turned_spectator_frees_a_place(self):
        self.assertIsNotNone(cr.set_team(4, cr.TEAM_SPECTATOR, allow_spectators=True))
        room, why = cr.join(5, self.rid)
        self.assertEqual(why, "")
        self.assertIn(room["teams"][5], (cr.TEAM_EDEN, cr.TEAM_NAF))

    def test_full_once_the_spectator_places_are_taken(self):
        for aid in range(5, 5 + cr.MAX_SPECTATORS):
            self.assertEqual(cr.join(aid, self.rid)[1], "")
        self.assertEqual(cr.join(99, self.rid)[1], "full")

    def test_as_before_without_the_setting(self):
        self.on["players_only"] = False
        self.assertEqual(cr.join(5, self.rid)[1], "full")

    def test_no_spectators_no_extra_place(self):
        self.on["spectators"] = False
        self.assertEqual(cr.join(5, self.rid)[1], "full")


if __name__ == "__main__":
    unittest.main()
