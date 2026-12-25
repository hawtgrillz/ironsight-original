# SPDX-License-Identifier: AGPL-3.0-only
"""A knife-only bot with no way to its enemy gives up on it (bots._knife_no_way, _melee_skipped; match setting
"bot_knife_give_up"). With the straight walk off (bot_melee_beeline_far false), a Melee / Cyborg / melee-only-room bot
whose enemy was more than 4 m away on a spot its paths don't reach got no route and, a knife being all it has, never
gave up: it stood there until the enemy moved, left its sight or died. Now after KNIFE_NO_WAY_S it leaves that enemy
alone for KNIFE_SKIP_S (unless they come within 4 m) and takes another enemy or goes on its way."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER, OTHER = 0x6021, 0x7021, 0x7022
FAR = 900          # cm along z: well past MELEE_BEELINE_CM


class _Knife(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers", "knife_gun_game",
                  "knife_close", "melee_beeline_far", "knife_give_up", "knife_give_up_hook", "return_fire",
                  "shoot_drones"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)
        bots._STATE.update(knife=True, no_knife_mode=False, knife_gun_game=False, knife_close=True, role_knife=None,
                           melee_hook=None, timers=[], melee_beeline_far=False, knife_give_up=True,
                           knife_give_up_hook=None, return_fire=False, shoot_drones=False)
        bots._STATE["bot_gun_hook"] = lambda e: None
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        self.bot["melee_only"] = True                         # a Cyborg mode cyborg: a knife is all it has
        bots._STATE["bots"] = {BOT: self.bot}
        self.now = time.monotonic()
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, FAR], "team": 1, "hp": 100.0, "t": self.now}
        self.bot["reload_done"] = self.now - 1

    def ks(self, t, route=(), z=FAR, target=PLAYER):
        with mock.patch.object(bots, "_melee_route", return_value=list(route)), \
                mock.patch("random.uniform", return_value=0.2):
            return bots._knife_swing(BOT, self.bot, "player", target, [0, 0, z], self.now + t, [])

    def targets(self, t):
        with mock.patch.object(bots, "_in_view", return_value=True), mock.patch.object(bots, "_sees", return_value=True):
            return bots._targets(self.bot, self.now + t, 5000.0)


class KnifeGivesUp(_Knife):
    def test_no_way_there_gives_up_after_a_while(self):
        self.assertTrue(self.ks(0.0))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)
        self.assertTrue(self.ks(1.0))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)        # still trying
        self.assertTrue(self.ks(1.3))                              # 1.3 s with no route: gives up
        self.assertNotIn("melee_on", self.bot)
        self.assertIsNone(self.bot["target"])
        self.assertEqual(self.bot["path"], [])
        self.assertFalse(self.bot["push"])
        self.assertNotIn("last_seen", self.bot)                    # no chase to where they stood
        self.assertAlmostEqual(self.bot["melee_skip"][PLAYER], self.now + 1.3 + bots.KNIFE_SKIP_S, places=3)

    def test_left_alone_while_far_then_again(self):
        self.ks(0.0)
        self.ks(1.3)
        self.assertIsNone(self.targets(1.4))                       # out of reach and given up on: nobody
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, 300]                 # comes within 4 m: fair game again
        self.assertEqual(self.targets(1.5)[1], PLAYER)
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, FAR]
        bots._PLAYERS[PLAYER]["t"] = self.now + 9.0
        self.assertEqual(self.targets(1.3 + bots.KNIFE_SKIP_S + 0.1)[1], PLAYER)   # and after KNIFE_SKIP_S

    def test_takes_another_enemy(self):
        self.ks(0.0)
        self.ks(1.3)
        bots._PLAYERS[OTHER] = {"pos": [0, 0, 2000], "team": 1, "hp": 100.0, "t": self.now}
        self.assertEqual(self.targets(1.4)[1], OTHER)              # the farther one it may reach

    def test_a_route_keeps_it_going(self):
        for t in (0.0, 1.0, 2.0, 5.0):
            self.assertTrue(self.ks(t, route=[1, 2]))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)
        self.assertEqual(self.bot["path"], [1, 2])
        self.assertNotIn("melee_skip", self.bot)

    def test_a_route_found_again_restarts_the_clock(self):
        self.ks(0.0)
        self.ks(1.0, route=[1])                                    # a way again
        self.ks(1.5)
        self.assertTrue(self.ks(2.4))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)         # 0.9 s since: not yet
        self.ks(2.8)
        self.assertNotIn("melee_on", self.bot)

    def test_a_new_target_restarts_the_clock(self):
        bots._PLAYERS[OTHER] = {"pos": [0, 0, FAR], "team": 1, "hp": 100.0, "t": self.now}
        self.ks(0.0)
        self.ks(1.0, target=OTHER)
        self.ks(1.5, target=OTHER)
        self.assertEqual(self.bot.get("melee_on"), OTHER)
        self.ks(2.3, target=OTHER)
        self.assertNotIn("melee_on", self.bot)
        self.assertIn(OTHER, self.bot["melee_skip"])
        self.assertNotIn(PLAYER, self.bot["melee_skip"])

    def test_logged_once(self):
        seen = []
        bots._STATE["knife_give_up_hook"] = lambda **kw: seen.append(kw)
        self.ks(0.0)
        self.ks(1.3)
        self.assertEqual(seen, [{"entity": BOT, "target": PLAYER}])

    def test_melee_mode_too(self):
        self.bot.pop("melee_only")
        with mock.patch.object(bots, "_melee_only", return_value=True):
            self.ks(0.0)
            self.ks(1.3)
        self.assertIn(PLAYER, self.bot.get("melee_skip", {}))


class AsBefore(_Knife):
    def test_with_the_straight_walk_on(self):
        bots._STATE["melee_beeline_far"] = True
        for t in (0.0, 1.3, 5.0):
            self.assertTrue(self.ks(t))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)
        self.assertNotIn("melee_skip", self.bot)

    def test_setting_off(self):
        bots._STATE["knife_give_up"] = False
        for t in (0.0, 1.3, 5.0):
            self.assertTrue(self.ks(t))
        self.assertEqual(self.bot.get("melee_on"), PLAYER)
        self.assertNotIn("melee_skip", self.bot)

    def test_settings_map(self):
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        bots.set_extras({})
        self.assertTrue(bots._STATE["knife_give_up"])
        bots.set_extras({"bot_knife_give_up": False})
        self.assertFalse(bots._STATE["knife_give_up"])

    def test_gun_bots_unchanged(self):
        self.bot.pop("melee_only")
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, 190]
        self.assertTrue(self.ks(0.0, z=190))                       # close: on its knife
        self.assertFalse(self.ks(1.3, z=230))                      # KNIFE_CHASE_S: the gun again, as before
        self.assertNotIn("melee_skip", self.bot)


if __name__ == "__main__":
    unittest.main()
