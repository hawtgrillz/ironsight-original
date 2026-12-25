# SPDX-License-Identifier: AGPL-3.0-only
"""A bot on its knife for a close enemy it can't reach goes back to its gun (Nov 24, Tower; their 67.rep: the bot stood 2.3-2.5 m from them for 9 s, on its knife,
its route in ending on the nav node nearest them, never in reach)."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER = 0x6011, 0x7011


class KnifeChase(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers", "knife_gun_game",
                  "knife_close"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)        # (knife_close's default is on: None would turn it off)
        bots._STATE["knife"] = True
        bots._STATE["no_knife_mode"] = False
        bots._STATE["knife_gun_game"] = False
        bots._STATE["knife_close"] = True
        bots._STATE["role_knife"] = None
        bots._STATE["bot_gun_hook"] = lambda e: None
        bots._STATE["melee_hook"] = None
        bots._STATE["timers"] = []
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 190], "team": 1, "hp": 100.0}
        self.now = time.monotonic()
        self.bot["reload_done"] = self.now - 1                # rounds in the magazine

    def ks(self, z, t):
        with mock.patch.object(bots, "_melee_route", return_value=[]), mock.patch("random.uniform", return_value=0.2):
            return bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, z], self.now + t, [])

    def test_closes_in_then_back_to_the_gun(self):
        self.assertTrue(self.ks(190, 0.0))                   # 1.9 m: on its knife, 1.8 m reach: closes in
        self.assertTrue(self.ks(230, 0.5))                   # 2.3 m and stuck there: still closing in
        self.assertTrue(self.ks(230, 1.1))
        self.assertFalse(self.ks(230, 1.3))                  # 1.3 s without a swing: the gun again
        self.assertNotIn("melee_on", self.bot)
        self.assertFalse(self.ks(190, 1.5))                  # close again: the knife waits KNIFE_CHASE_COOLDOWN
        self.assertFalse(self.ks(190, 1.3 + bots.KNIFE_CHASE_COOLDOWN - 0.1))
        self.assertTrue(self.ks(190, 1.3 + bots.KNIFE_CHASE_COOLDOWN + 0.1))   # then on its knife again

    def test_in_reach_it_still_swings(self):
        self.assertTrue(self.ks(150, 0.0))                   # in reach: reacts, then swings
        with mock.patch("random.random", return_value=0.0):
            self.assertTrue(self.ks(150, 0.3))
        self.assertIn("knife", self.bot)

    def test_melee_mode_keeps_closing_in(self):
        with mock.patch.object(bots, "_melee_only", return_value=True):
            self.assertTrue(self.ks(230, 0.0))
            self.assertTrue(self.ks(230, 5.0))               # Melee: a knife is all it has

    def test_old_state_without_a_start_time(self):
        self.bot["melee_on"] = PLAYER                         # on its knife from before this server version
        self.assertTrue(self.ks(230, 0.0))
        self.assertFalse(self.ks(230, 1.5))


if __name__ == "__main__":
    unittest.main()
