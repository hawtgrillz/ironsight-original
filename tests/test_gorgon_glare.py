# SPDX-License-Identifier: AGPL-3.0-only
"""A Gorgon's glare (Nov 25, Capture the Flag: a sniper bot shot them standing behind their Gorgon, and no bot
went for the Gorgon). Match setting "gorgon_glare": an enemy Gorgon's light on a bot's line of sight hides whoever is
behind it, and the bot shoots the Gorgon."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER, GORGON = 0x6031, 0x7031, 0x5031


class Glare(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("gorgon_glare", "gorgon_lights", "shoot_drones", "drone_shot_hook", "gorgon_beams"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)
        bots._STATE["gorgon_glare"] = True
        bots._STATE.pop("gorgon_beams", None)
        self.now = time.monotonic()
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 4000], "team": 1, "hp": 100.0}
        # their Gorgon 1.5 m in front of them, between them and the bot
        bots._STATE["gorgon_lights"] = [(GORGON, PLAYER, 1, (0.0, 0.0, 3850.0), self.now)]

    def sees(self):
        self.bot.pop("sight_memo", None)
        with mock.patch.object(bots, "line_of_sight", return_value=True):
            return bots._sees(self.bot, PLAYER, bots._PLAYERS[PLAYER]["pos"], self.now)

    def test_behind_her_gorgon_she_is_hidden(self):
        self.assertFalse(self.sees())
        self.assertEqual(self.bot["glare"][0], GORGON)

    def test_and_the_bot_goes_for_the_gorgon(self):
        self.sees()
        self.assertEqual(bots._glare_target(self.bot, self.now + 0.5), ("drone", GORGON, [0.0, 0.0, 3850.0]))
        self.assertIsNone(bots._glare_target(self.bot, self.now + bots.GLARE_SECONDS + 0.1))

    def test_its_lamp_turned_away_from_the_bot_she_is_seen(self):
        # (Nov 25) gorgon_beam_turn's direction
        bots._STATE["gorgon_beams"] = {GORGON: 0.0}           # pointing +z, past them, away from the bot
        self.assertTrue(self.sees())
        bots._STATE["gorgon_beams"] = {GORGON: 3.14159}       # pointing at the bot
        self.assertFalse(self.sees())

    def test_beside_it_she_is_seen(self):
        bots._PLAYERS[PLAYER]["pos"] = [1500, 0, 4000]         # the light 1.5 m+ and 12 degrees+ off the line
        self.assertTrue(self.sees())

    def test_looking_into_the_light_she_is_hidden_even_in_front_of_it(self):
        bots._STATE["gorgon_lights"] = [(GORGON, PLAYER, 1, (0.0, 0.0, 5500.0), self.now)]   # 15 m behind them
        bots._PLAYERS[PLAYER]["pos"] = [300, 0, 4000]          # 4 degrees off the light as the bot sees it
        self.assertFalse(self.sees())

    def test_another_enemy_in_sight_comes_before_the_gorgon(self):
        self.sees()
        other = 0x7032
        bots._PLAYERS[other] = {"pos": [-2000, 0, 1000], "team": 1, "hp": 100.0, "t": self.now}
        with mock.patch.object(bots, "line_of_sight", return_value=True), \
                mock.patch.object(bots, "_placed_attacker", return_value=None), \
                mock.patch.object(bots, "_in_view", return_value=True):
            bots._STATE["shoot_drones"] = True
            bots._STATE["drone_shot_hook"] = lambda *a: None
            self.bot.pop("sight_memo", None)
            found = bots._targets(self.bot, self.now + 0.1, 6000)
        self.assertEqual(found[:2], ("player", other))

    def test_its_own_side_isnt_blinded(self):
        bots._STATE["gorgon_lights"] = [(GORGON, 0x6099, 0, (0.0, 0.0, 3850.0), self.now)]
        self.assertTrue(self.sees())

    def test_off_by_default(self):
        bots._STATE["gorgon_glare"] = False
        self.assertTrue(self.sees())

    def test_a_shot_down_gorgon_is_forgotten(self):
        self.sees()
        bots._STATE["gorgon_lights"] = []
        self.assertIsNone(bots._glare_target(self.bot, self.now + 0.5))


if __name__ == "__main__":
    unittest.main()
