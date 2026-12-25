# SPDX-License-Identifier: AGPL-3.0-only
"""The EMP Launcher (Wolverine, 198) fires with C 96 like a drone's shell:
the server announces the round (S 9b ... 01 <15000> <shooter> 00 00), counts
the shot, and hurts around it when the shooter's game says where it went off
(Oct 27)."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

SHOOTER = 0x4B1


class Player:
    entity = SHOOTER
    account_id = 18
    launch_id = b"\x12" * 16


def shot(shooter=SHOOTER, weapon=198):
    body = struct.pack("<9f", 0, 150, 0, 0, 150, 3000, 0, 0, 1) + bytes(16)
    return b"\x96" + struct.pack("<IH", shooter, weapon) + body + struct.pack("<I", 15000)


class Wolverine(BotCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved_lf = (login_flow._broadcast, login_flow._ammo_state)
        login_flow._broadcast = self.sent.extend
        self.ammo = {3: [198, 0, 1]}
        login_flow._ammo_state = lambda e: self.ammo if e == SHOOTER else {}
        bots._PLAYERS[SHOOTER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}

    def tearDown(self):
        login_flow._broadcast, login_flow._ammo_state = self.saved_lf
        super().tearDown()

    def test_the_round_flies(self):
        self.assertTrue(login_flow._player_shell(Player(), shot()))
        msg = self.sent[0]
        self.assertEqual(len(msg), 70)
        self.assertEqual(msg[:3], b"\x9b\xc6\x00")
        obj = struct.unpack_from("<I", msg, 3)[0]
        self.assertEqual(msg[7:59], shot()[7:59])
        self.assertEqual(msg[59:], b"\x01" + struct.pack("<II", 15000, SHOOTER) + b"\x00\x00")
        self.assertEqual(bots._GRENADES[obj]["weapon"], 198)
        self.assertEqual(self.ammo[3][2], 0)                  # the shot counted

    def test_rocket_battle_s_launcher_flies_and_kills(self):
        # Nov 10, a player's report
        self.ammo = {1: [249, 1, 5]}
        self.assertTrue(login_flow._player_shell(Player(), shot(weapon=249)))
        self.assertEqual(self.sent[0][:3], b"\x9b\xf9\x00")
        obj = struct.unpack_from("<I", self.sent[0], 3)[0]
        self.assertEqual(bots._GRENADES[obj]["weapon"], 249)
        self.assertEqual(self.ammo[1][2], 4)
        self.assertEqual(bots.explosive_damage(249, 150.0), 200.0)    # its own blast: a kill up close
        self.assertEqual(bots.explosive_damage(249, 500.0), 0.0)

    def test_rocket_battle_rockets_never_run_out(self):
        """"rocket_battle_unlimited": true: the spare rockets go back to full after every shot (a 9c to the shooter).
        Off unless set since Dec 22: the game's own 1 + 5."""
        from unittest import mock
        pushed = []
        self.ammo = {1: [249, 7, 1, 0, 1, 5]}                 # the last rocket loaded, none spare
        login_flow._match_mode[Player.launch_id] = login_flow.ROCKET_MODE
        self.addCleanup(login_flow._match_mode.pop, Player.launch_id, None)
        on = {"rocket_battle_unlimited": True}
        with mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: pushed.extend(msgs)), \
                mock.patch.object(login_flow, "match_settings", lambda: on):
            self.assertTrue(login_flow._player_shell(Player(), shot(weapon=249)))
            self.assertEqual(self.ammo[1][2:4], [0, 4])
            self.assertEqual(pushed, [b"\x9c" + struct.pack("<IQHHH", SHOOTER, 7, 249, 0, 4)])
            pushed.clear()
            with mock.patch.object(login_flow, "match_settings", lambda: {}):
                self.ammo = {1: [249, 7, 1, 0, 1, 5]}
                login_flow._player_shell(Player(), shot(weapon=249))
            self.assertEqual((self.ammo[1][2:4], pushed), ([0, 0], []))    # the game's own: none left
            login_flow._match_mode[Player.launch_id] = 1                   # not Rocket Battle
            self.ammo = {1: [249, 7, 1, 0, 1, 5]}
            login_flow._player_shell(Player(), shot(weapon=249))
            self.assertEqual(pushed, [])

    def test_one_gun_modes_play_every_team_deathmatch_map(self):
        from unittest import mock
        tdm = set(login_flow.mode_rule(1)["maps"])
        for mode in (61, 62, 67, 69, 70, 71):
            self.assertTrue(tdm <= set(login_flow.mode_maps(mode)), mode)
            self.assertEqual(login_flow.mode_maps(mode)[:len(login_flow.mode_rule(mode)["maps"])],
                             login_flow.mode_rule(mode)["maps"])           # their own first
        self.assertEqual(login_flow.mode_maps(65), login_flow.mode_rule(65)["maps"])   # Crossbow: its own
        with mock.patch.object(login_flow, "match_settings", lambda: {"tdm_map_modes": []}):
            self.assertEqual(login_flow.mode_maps(70), login_flow.mode_rule(70)["maps"])

    def test_only_the_launcher_and_only_your_own(self):
        self.assertFalse(login_flow._player_shell(Player(), shot(weapon=9115)))
        self.assertFalse(login_flow._player_shell(Player(), shot(shooter=0x999)))
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
