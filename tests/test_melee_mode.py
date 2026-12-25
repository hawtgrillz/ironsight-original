# SPDX-License-Identifier: AGPL-3.0-only
"""Melee (mode 25, gamemode_knf.lua): rounds like Team Battle Royal, first
to 5, the knife_player kit, bots that fight with their knives (Nov 11)."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER = 0x6A01, 0x7A01


class Mode(unittest.TestCase):
    def test_rules_and_selection(self):
        rule = lf.mode_rule(25)
        self.assertEqual((rule["name"], rule["score"], rule["round_time"]), ("Melee", 5, 120000))
        self.assertIn(25, lf.ELIM_MODES)
        self.assertEqual(lf.custom_room_mode({"c": 25}), 25)
        self.assertEqual(lf.pick_quick_mode([25]), 25)
        self.assertEqual(lf.bd_flag(25), 1)                  # a round mode
        self.assertEqual(lf.BOT_WEAPON_PROFILE[25], "melee")
        self.assertNotIn(25, lf.NO_KNIFE_MODES)

    def test_kit(self):
        w = [[(101, 5, 77), 1, [None] * 5], [(180, 6, 78), 1, [None] * 5], [(224, 7, 79), 0, []],
             [(229, 8, 80), 0, []], [(197, 9, 81), 0, []]] + [None] * 4 + [[(0, 0xFFFF, 0), 0, []]] + [None] * 3
        d = lf._role_block({"weapons": w}, 25)
        new = d["weapons"]
        self.assertIsNone(new[0])                             # no guns
        self.assertIsNone(new[1])
        self.assertEqual(new[4], w[4])                        # their own melee (the Claw Knife here)
        self.assertEqual(new[2][0][0], lf.THROWING_KNIFE_GUN)
        self.assertEqual(new[3][0][0], lf.SMOKE_GRENADE_GUN)
        self.assertEqual(lf.ROLE_SLOTS[25], (b"knife_player", 4))
        w[4] = None
        self.assertEqual(lf._role_block({"weapons": w}, 25)["weapons"][4][0][0], bots.MELEE_WEAPON)

    def test_bots_hold_no_gun(self):
        self.assertEqual(lf.arm_bots("melee"), 0)


class MeleeBots(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers",
                  "knife_gun_game", "weapon_profile", "knife_close"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)      # absent stays absent (defaults)
        bots._STATE["knife"] = False                          # the knife setting off: Melee knifes anyway
        bots._STATE["no_knife_mode"] = False
        bots._STATE["knife_gun_game"] = False
        bots._STATE["role_knife"] = None
        bots._STATE["bot_gun_hook"] = lambda e: None
        bots._STATE["melee_hook"] = None
        bots._STATE["timers"] = []
        bots.set_weapon_profile("melee")
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 1500], "team": 1, "hp": 100.0}
        self.now = time.monotonic()

    def test_goes_for_an_enemy_far_off_and_never_lets_go(self):
        out = []
        self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 1500], self.now, out))
        self.assertEqual(self.bot["melee_on"], PLAYER)        # 15 m off: closes in
        self.assertTrue(self.bot["push"])
        self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 300, 2500], self.now + 1, out))
        self.assertEqual(self.bot["melee_on"], PLAYER)        # further, and a floor up: still after it

    def test_swings_in_reach(self):
        out = []
        with mock.patch("random.random", return_value=0.0), mock.patch("random.uniform", return_value=0.2):
            bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now, out)
            self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 0.2, out))
        self.assertIn("knife", self.bot)

    def test_profile_is_the_knife(self):
        wp = bots.bot_profile(self.bot)
        self.assertTrue(wp.get("melee"))
        self.assertEqual(wp["weapon"], bots.MELEE_WEAPON)


if __name__ == "__main__":
    unittest.main()
