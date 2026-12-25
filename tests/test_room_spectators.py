# SPDX-License-Identifier: AGPL-3.0-only
"""Custom room spectators (Nov 15, a player's open-beta pictures of the
spectator view): the room screen's four spectator places (team
5), a trial behind match_settings "room_spectators"."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, custom_rooms as cr, login_flow as lf  # noqa: E402

BASE = 0x7E000


class Session:
    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = aid.to_bytes(8, "little")


class Player:
    def __init__(self, team, entity=0x7E10):
        self.team = team
        self.entity = entity
        self.account_id = 7
        self.launch_id = b"s" * 8
        self.handle = "watcher"


class RoomPlaces(unittest.TestCase):
    def setUp(self):
        self.ids = [BASE + i for i in range(7)]
        for a in self.ids:
            cr.leave(a)
        self.room = cr.create(self.ids[0], {"name": "spec", "mode": 1, "map": 1001, "max": 12})
        for a in self.ids[1:]:
            room, why = cr.join(a, self.room["id"])
            self.assertIsNotNone(room, why)
        settings = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", settings)
        self.on = lambda: dict(settings(), rooms=True, custom_rooms=True, room_spectators=True)
        self.off = lambda: dict(settings(), rooms=True, custom_rooms=True, room_spectators=False)

    def tearDown(self):
        for a in self.ids:
            cr.leave(a)

    def test_four_places_when_allowed(self):
        for a in self.ids[1:5]:
            self.assertIsNotNone(cr.set_team(a, cr.TEAM_SPECTATOR, allow_spectators=True))
        self.assertIsNone(cr.set_team(self.ids[5], cr.TEAM_SPECTATOR, allow_spectators=True))   # a fifth
        self.assertEqual(sorted(cr.spectators(cr.room_of(self.ids[0]))), sorted(self.ids[1:5]))
        self.assertIsNotNone(cr.set_team(self.ids[1], cr.TEAM_SPECTATOR, allow_spectators=True))  # again: fine
        self.assertIsNotNone(cr.set_team(self.ids[1], cr.TEAM_EDEN))                                # and back
        self.assertEqual(cr.room_of(self.ids[0])["teams"][self.ids[1]], cr.TEAM_EDEN)

    def test_refused_unless_allowed(self):
        self.assertIsNone(cr.set_team(self.ids[1], cr.TEAM_SPECTATOR))
        lf.match_settings = self.off
        self.assertEqual(lf.room_user_setting(Session(self.ids[1]), b"\x3c\x00\x05"), [])
        lf.match_settings = self.on
        out = lf.room_user_setting(Session(self.ids[1]), b"\x3c\x00\x05")
        self.assertEqual(out, [cr.team_msg(lf._handle(self.ids[1]), 5)])
        self.assertEqual(cr.room_of(self.ids[0])["teams"][self.ids[1]], cr.TEAM_SPECTATOR)

    def test_newcomers_balance_without_spectators(self):
        a = BASE + 20
        cr.leave(a)
        self.addCleanup(cr.leave, a)
        # master EDEN; 1-3 spectators; 4 NAF; 5, 6 EDEN: three EDEN players,
        # one NAF player and three spectators, so a newcomer goes to NAF
        for b in self.ids[1:4]:
            cr.set_team(b, cr.TEAM_SPECTATOR, allow_spectators=True)
        cr.set_team(self.ids[4], cr.TEAM_NAF)
        for b in self.ids[5:]:
            cr.set_team(b, cr.TEAM_EDEN)
        room, _ = cr.join(a, self.room["id"])
        self.assertEqual(room["teams"][a], cr.TEAM_NAF)
        # (the old count took the spectators for NAF players: EDEN 3 > 7 - 3 is false -> EDEN)


class InTheMatch(unittest.TestCase):
    def test_nobody_else_gets_an_add_player(self):
        self.assertEqual(lf.add_player_for(Player(lf.SPECTATOR_TEAM)), [])

    def test_no_afk_kick(self):
        settings = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", settings)
        lf.match_settings = lambda: dict(settings(), afk_kick_seconds=1)
        self.assertFalse(lf.afk_note(Player(lf.SPECTATOR_TEAM), (0.0, 0.0, 0.0), now=1.0))

    def test_bots_never_aim_at_them_nor_wait_for_them(self):
        ent = 0x7E20
        saved = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))
        bots._PLAYERS.clear()
        spot = [12345.0, 7.0, -12345.0]
        bots._PLAYERS[ent] = {"team": bots.SPECTATOR_TEAM, "pos": spot, "t": 1e12}
        with bots._STATE["lock"]:
            self.assertNotIn(spot, bots._spawn_enemies(0))          # not an enemy for a spawn
            self.assertNotIn(spot, bots._spawn_enemies(1))


if __name__ == "__main__":
    unittest.main()
