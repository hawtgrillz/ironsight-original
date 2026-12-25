# SPDX-License-Identifier: AGPL-3.0-only
"""Bots knife an enemy in reach while their magazine is dry (Nov 10). Official quick melee, seen
by everyone else: f3 <entity> 15 03 (heavy) / 02 (light), then the hit's
Attack about 0.32 s later."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401  (login_flow sets bots' hooks at import)
from test_bot_ai import BotCase, make_bot  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

BOT, PLAYER = 0x6001, 0x7001
REPLAY = _REPLAY_17


def swings(msgs):
    return [m[6] for m in msgs if m[:1] == b"\xf3" and len(m) >= 7 and m[5] == bots.SUB_MELEE]


class Knife(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers", "knife_gun_game"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["knife"] = True
        bots._STATE["no_knife_mode"] = False
        bots._STATE["knife_gun_game"] = False                 # a match set up by another test may have left it on
        bots._STATE["role_knife"] = None
        bots._STATE["bot_gun_hook"] = lambda e: None        # set in every mode; answers only in Gun Game
        bots._STATE["melee_hook"] = None
        bots._STATE["timers"] = []
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 150], "team": 1, "hp": 100.0}
        self.now = time.monotonic()
        self.bot["reload_done"] = self.now + 1.5           # its magazine ran dry

    def swing(self, heavy=True):
        out = []
        with mock.patch("random.random", return_value=0.0 if heavy else 0.99), \
                mock.patch("random.uniform", return_value=0.2):
            bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now, out)   # sees it, reacts
            self.assertEqual(swings(out), [])
            self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 0.2, out))
        return out

    def land(self, hit=True, at=0.6):
        tcp = []
        with mock.patch("random.random", return_value=0.0 if hit else 0.99):
            bots._knife_tick(BOT, self.bot, self.now + at, tcp, lambda m: None, lambda e: [])
        return tcp

    def test_a_reloading_bot_swings_after_a_moment(self):
        out = self.swing()
        self.assertEqual(swings(out), [3])                   # f3 <bot> 15 03: a heavy attack
        self.assertEqual(struct.unpack_from("<I", out[-1], 1)[0], BOT)
        self.assertTrue(self.bot["knife"]["heavy"])
        self.assertEqual(self.bot["knife"]["weapon"], bots.MELEE_WEAPON)
        # a swing under way: no shooting until it's done
        self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 0.3, []))

    def test_light_swing(self):
        self.assertEqual(swings(self.swing(heavy=False)), [2])

    def test_no_swing_when_not_reloading_out_of_reach_or_off(self):
        out = []
        self.bot["reload_done"] = self.now - 1                # rounds in the magazine, 3 m off: it shoots
        for _ in range(3):
            self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 300], self.now + 1, out))
        self.bot["reload_done"] = self.now + 5
        for _ in range(3):                                    # 3 m away
            self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 300], self.now + 1, out))
        for _ in range(3):                                    # on the floor above
            self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 300, 100], self.now + 1, out))
        for _ in range(3):                                    # a drone is shot, never knifed
            self.assertFalse(bots._knife_swing(BOT, self.bot, "drone", 0x9001, [0, 0, 100], self.now + 1, out))
        for key, value in (("knife", False), ("no_knife_mode", True), ("bot_gun_hook", lambda e: 1)):
            saved = bots._STATE[key]
            bots._STATE[key] = value
            for _ in range(3):
                self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 1, out))
            bots._STATE[key] = saved
        self.assertEqual(out, [])

    def test_gun_game_bots_knife_with_the_setting_on(self):
        """Nov 10, a player's report"""
        saved = (bots._STATE.get("bot_gun_hook"), bots._STATE.get("knife_gun_game"))
        self.addCleanup(bots._STATE.__setitem__, "bot_gun_hook", saved[0])
        self.addCleanup(bots._STATE.__setitem__, "knife_gun_game", saved[1])
        bots._STATE["bot_gun_hook"] = lambda e: 1           # on a Gun Game level gun
        bots._STATE["knife_gun_game"] = True
        self.assertEqual(swings(self.swing()), [3])

    def test_the_gun_game_hook_only_stops_it_in_gun_game(self):
        """Nov 10, a player's report: the
        server's own hook is set in every mode, and its being set kept every
        bot off its knife."""
        from sightline_dev import gungame, login_flow as lf
        bots._STATE["bot_gun_hook"] = lf._gg_bot_gun
        with mock.patch.object(gungame, "active", lambda: False):
            self.assertFalse(bots._gun_game_bot(BOT))
            self.assertEqual(swings(self.swing()), [3])

    def test_an_enemy_within_two_metres_gets_the_knife_until_five(self):
        """Nov 10, a player's report"""
        self.bot["reload_done"] = self.now - 1                # a full magazine
        out = []
        with mock.patch("random.random", return_value=0.0), mock.patch("random.uniform", return_value=0.2):
            self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now, out))
            self.assertEqual(self.bot["melee_on"], PLAYER)
            self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 0.2, out))
        self.assertEqual(swings(out), [3])
        self.bot.pop("knife")
        # it backs off to 4 m: the bot closes in, no shooting
        out = []
        self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 400], self.now + 1, out))
        self.assertTrue(self.bot["push"])
        self.assertEqual(swings(out), [])
        # past 5 m: back to the gun
        self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 600], self.now + 1.1, out))
        self.assertNotIn("melee_on", self.bot)
        # (Nov 24) closing in for over KNIFE_CHASE_S without a swing: the gun too (test_bot_knife_chase)
        # with the setting off: only a reloading bot knifes
        saved = bots._STATE.get("knife_close")
        self.addCleanup(bots._STATE.__setitem__, "knife_close", saved)
        bots._STATE["knife_close"] = False
        self.assertFalse(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 4, []))

    def test_heavy_hit_kills_with_the_knife(self):
        self.swing()
        self.assertEqual(self.land(at=0.3), [])               # not yet (0.2 + 0.32 s)
        tcp = self.land()
        attack = next(m for m in tcp if m[:1] == b"\xbf")
        self.assertEqual(struct.unpack_from("<I", attack, 1)[0], PLAYER)
        self.assertEqual(struct.unpack_from("<I", attack, 14)[0], BOT)
        self.assertEqual(struct.unpack_from("<H", attack, 18)[0], bots.MELEE_WEAPON)
        self.assertEqual(attack[-1], 6)                       # a knife's hit (sound, marker)
        self.assertTrue(bots._PLAYERS[PLAYER]["dead"])
        kill = [m for m in tcp if m[:1] == b"\xb9"]
        self.assertTrue(kill)
        self.assertTrue(bots._STATE["timers"])                 # the player's respawn

    def test_light_hit_does_the_knifes_light_damage(self):
        self.swing(heavy=False)
        self.land()
        self.assertAlmostEqual(bots._PLAYERS[PLAYER]["hp"], 40.0)   # Combat Knife damage_sub 60
        self.assertFalse(bots._PLAYERS[PLAYER].get("dead"))

    def test_miss_or_out_of_reach_does_nothing(self):
        self.swing()
        self.assertEqual(self.land(hit=False), [])
        self.assertEqual(bots._PLAYERS[PLAYER]["hp"], 100.0)
        self.bot.pop("knife")
        self.bot["knife_ready"] = 0.0
        self.assertTrue(bots._knife_swing(BOT, self.bot, "player", PLAYER, [0, 0, 150], self.now + 0.2, []))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, 400]            # stepped back
        self.assertEqual(self.land(), [])
        self.assertEqual(bots._PLAYERS[PLAYER]["hp"], 100.0)

    def test_the_reload_starts_again_after_the_swing(self):
        self.swing()
        self.land(hit=False)                                  # swung at 0.2: gun back at 1.32
        tcp = []
        with mock.patch.object(bots, "extra", return_value=True):
            bots._knife_tick(BOT, self.bot, self.now + 1.0, tcp, lambda m: None, lambda e: [])
            self.assertIn("knife", self.bot)                  # not yet
            bots._knife_tick(BOT, self.bot, self.now + 1.4, tcp, lambda m: None, lambda e: [])
        self.assertNotIn("knife", self.bot)
        self.assertIn(bots._sub(BOT, bots.SUB_RELOAD_DRY), tcp)
        self.assertAlmostEqual(self.bot["reload_done"], self.now + 1.4 + bots.RELOAD_ANIM_SECONDS)

    def gun_back(self, tcp):
        return [i for i, m in enumerate(tcp) if m[:1] == b"\x85" and struct.unpack_from("<I", m, 1)[0] == BOT]

    def test_the_gun_comes_back_after_a_heavy_swing(self):
        """Nov 10, a player's report. Official: ChangeWeapon back a heavy
        swing's ~1.12 s after it, then the switch's sub actions and idle."""
        self.bot["reload_done"] = self.now - 1
        self.swing()
        tcp = self.land(at=0.6)                               # the hit (a kill)
        self.assertTrue(bots._PLAYERS[PLAYER].get("dead"))
        self.assertEqual(self.gun_back(tcp), [])
        tcp = []
        bots._knife_tick(BOT, self.bot, self.now + 1.2, tcp, lambda m: None, lambda e: [])
        self.assertEqual(self.gun_back(tcp), [])               # 1.0 s after the swing: still the knife
        bots._knife_tick(BOT, self.bot, self.now + 1.35, tcp, lambda m: None, lambda e: [])
        back = self.gun_back(tcp)
        self.assertEqual(len(back), 1)
        msg = tcp[back[0]]
        self.assertEqual(msg[5], int(self.bot.get("hold_slot", 0)))   # the slot it holds
        # (Dec 17, bot_switch_draw) the draw starts now, its 13 / 14 / idle at a player's times (_switch_tick)
        self.assertEqual(tcp[back[0] + 1:], [bots._sub(BOT, 0x12)])
        self.assertEqual([c for _t, c in self.bot["switch_subs"]], [0x13, 0x14, bots.SUB_IDLE])
        self.assertNotIn("knife", self.bot)
        # Nov 11, a player: the gun comes up first
        t = self.now + 1.35
        self.assertGreaterEqual(self.bot["next_shot"], t + bots.KNIFE_DRAW_SECONDS)
        self.bot["target"] = PLAYER
        self.assertEqual(bots.aim_state(self.bot, t + 0.3), bots.STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot, t + bots.KNIFE_DRAW_SECONDS + 0.05), bots.AIM_STATE_BYTE)

    def test_no_aiming_with_the_knife(self):
        self.bot["target"] = PLAYER
        self.bot["next_shot"] = self.now
        self.bot["knife"] = {"hit_at": None, "back_at": self.now + 1}
        self.assertEqual(bots.aim_state(self.bot, self.now), bots.STATE_BYTE)

    def test_the_gun_comes_back_sooner_after_a_light_swing(self):
        self.bot["reload_done"] = self.now - 1
        self.swing(heavy=False)
        tcp = self.land(at=0.55)
        bots._knife_tick(BOT, self.bot, self.now + 0.65, tcp, lambda m: None, lambda e: [])
        self.assertEqual(len(self.gun_back(tcp)), 1)          # 0.45 s after the swing

    def test_a_bot_killed_mid_swing_sends_no_gun(self):
        self.swing()
        self.land(at=0.6)
        self.bot["hp"] = 0
        tcp = []
        bots._knife_tick(BOT, self.bot, self.now + 1.4, tcp, lambda m: None, lambda e: [])
        self.assertEqual(self.gun_back(tcp), [])

    def test_knifes_a_bot(self):
        other = make_bot(0x6002, 1, (0, 0, 150))
        bots._STATE["bots"][0x6002] = other
        with mock.patch("random.random", return_value=0.99), mock.patch("random.uniform", return_value=0.0):
            bots._knife_swing(BOT, self.bot, "bot", 0x6002, [0, 0, 150], self.now, [])
            bots._knife_swing(BOT, self.bot, "bot", 0x6002, [0, 0, 150], self.now, [])
        self.land(at=0.4)
        self.assertAlmostEqual(other["hp"], 40.0)
        self.assertEqual(other["threat"][0], BOT)

    def test_which_knife(self):
        self.assertEqual(bots._knife_weapon(BOT), bots.MELEE_WEAPON)
        bots._STATE["melee_hook"] = lambda e: 218
        self.assertEqual(bots._knife_weapon(BOT), 218)
        bots._STATE["role_knife"] = 197                       # a sniper role's Claw Knife
        self.assertEqual(bots._knife_weapon(BOT), 197)

    def test_combat_tick_knifes_instead_of_waiting_for_the_reload(self):
        self.bot["mag"] = 0
        self.bot["next_shot"] = self.now + 2.5
        sent, shots = [], []
        seen = lambda *a: None if bots._PLAYERS[PLAYER].get("dead") else ("player", PLAYER, [0, 0, 150])
        with mock.patch.object(bots, "_targets", side_effect=seen), \
                mock.patch("random.random", return_value=0.0), mock.patch("random.uniform", return_value=0.1):
            for i in range(12):
                with mock.patch.object(bots.time, "monotonic", return_value=self.now + i * 0.1):
                    bots.combat_tick(shots.extend, sent.extend, lambda e: [])
        self.assertEqual(shots, [])                           # no bullets
        self.assertEqual(swings(sent), [3])
        self.assertTrue(bots._PLAYERS[PLAYER].get("dead"))

    def test_off_by_default(self):
        bots.set_extras({})
        self.assertFalse(bots._STATE["knife"])
        bots.set_extras({"bots_knife": True})
        self.assertTrue(bots._STATE["knife"])


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class KnifeOfTheLoadout(unittest.TestCase):
    def test_melee_slot_of_a_bot_block(self):
        from sightline_dev import login_flow as lf
        saved = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        lf.REPLAY_PATH = REPLAY
        block = lf.build_loadout_block(lf._recorded_block())
        saved_bots = bots._STATE.get("bots")
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        bots._STATE["bots"] = {BOT: {"block": block}, 0x6002: {"block": b""}}
        self.assertEqual(lf._bot_melee_gun(BOT), 218)          # the Skeleton knife in slot 4
        self.assertIsNone(lf._bot_melee_gun(0x6002))
        self.assertIs(bots._STATE["melee_hook"], lf._bot_melee_gun)
        for mode in (64, 67, 68, 70, 65, 69, 62):              # no knife in their roles
            self.assertIn(mode, lf.NO_KNIFE_MODES)
        for mode in (55, 56):        # Gun Game, Team GunGame: the knife is in slot 4 (Nov 10)
            self.assertNotIn(mode, lf.NO_KNIFE_MODES)
        for mode in (61, 71):        # Team Sniper, Sniper Solo: a swing there hurts nobody (Nov 10)
            self.assertIn(mode, lf.NO_KNIFE_MODES)
        for mode in (1, 5, 53, 14, 59):
            self.assertNotIn(mode, lf.NO_KNIFE_MODES)
        self.assertEqual(lf.ROLE_KNIFE[61], 197)


if __name__ == "__main__":
    unittest.main()
