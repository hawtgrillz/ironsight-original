# SPDX-License-Identifier: AGPL-3.0-only
"""The Taser Gun (gun 206; Nov 10, the owner): a hit is a shock of several ticks, each
the same hit again; a shocked bot stands and holds its fire."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, taser  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER = 0x6001, 0x7001


def hit(target=BOT, attacker=PLAYER, weapon=taser.TASER_GUN):
    # (u8 3, u8 17 at 47: the kind of hit the game's own taser shot names, "shock")
    return b"\x90" + struct.pack("<IIH", target, attacker, weapon) + bytes(36) + b"\x03\x11" + bytes(18)


class Shock(unittest.TestCase):
    def setUp(self):
        taser.clear()
        self.addCleanup(taser.clear)

    def test_ticks_after_the_hit(self):
        self.assertTrue(taser.start("S", hit(), now=100.0))
        self.assertEqual(taser.due(100.1), [])
        got = [len(taser.due(100.0 + 0.4 * k + 0.01)) for k in range(1, 7)]
        self.assertEqual(got, [1, 1, 1, 1, 0, 0])            # 5 in all with the hit itself
        self.assertFalse(taser.shocked(BOT))
        self.assertEqual(taser.due(110.0), [])

    def test_one_shock_at_a_time_and_only_the_taser(self):
        self.assertFalse(taser.start("S", hit(weapon=183)))   # an M9A1 shot
        self.assertTrue(taser.start("S", hit(), now=0.0))
        self.assertFalse(taser.start("S", hit(), now=0.1))
        self.assertFalse(taser.start("S", hit(target=PLAYER, attacker=PLAYER)))

    def test_it_ends_with_the_shooter_or_the_target(self):
        taser.start("S", hit(), now=0.0)
        taser.start("S", hit(target=0x6002), now=0.0)
        taser.stop(PLAYER)                                    # the shooter is down
        self.assertEqual(taser.due(5.0), [])
        taser.start("S", hit(), now=0.0)
        taser.stop(BOT)
        self.assertFalse(taser.shocked(BOT))

    def test_settings(self):
        taser.start("S", hit(), ticks=3, every=1.0, now=0.0)
        self.assertEqual([len(taser.due(t)) for t in (0.5, 1.0, 2.0, 3.0)], [0, 1, 1, 0])


class OnBots(BotCase):
    def setUp(self):
        super().setUp()
        taser.clear()
        self.addCleanup(taser.clear)
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 300], "team": 1, "hp": 100.0}

    def test_damage_and_kind(self):
        self.assertEqual(bots.gun_damage(taser.TASER_GUN, 0, 100.0), bots.SHOCK_TICK_DAMAGE)
        self.assertEqual(bots.gun_damage(taser.TASER_GUN, 6, 300.0), bots.SHOCK_TICK_DAMAGE)
        self.assertEqual(bots.hit_kind(taser.TASER_GUN), 17)            # the game's "shock"

    def test_a_shocked_bot_stands_and_holds_fire(self):
        sent = []
        with mock.patch.object(bots, "_protected", return_value=False):
            self.assertTrue(bots.on_hit(hit(), sent.extend, PLAYER))
        self.assertAlmostEqual(self.bot["hp"], 100.0 - bots.SHOCK_TICK_DAMAGE)
        self.assertGreater(self.bot["stunned_until"], time.monotonic())
        self.assertGreaterEqual(self.bot["hold_until"], self.bot["stunned_until"])
        attack = next(m for m in sent if m[:1] == b"\xbf")
        self.assertEqual(attack[-1], 17)
        shots = []
        with mock.patch.object(bots, "_targets", return_value=("player", PLAYER, [0, 0, 300])):
            self.bot["next_shot"] = 0.0
            bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        self.assertEqual(shots, [])

    def test_five_ticks_down_a_bot(self):
        from sightline_dev import login_flow as lf
        sent = []
        taser.start(None, hit(), now=0.0)
        with mock.patch.object(bots, "_protected", return_value=False), \
                mock.patch.object(lf, "_broadcast", sent.extend), \
                mock.patch.object(lf, "_player_of", return_value=None), \
                mock.patch.object(bots, "frozen", return_value=False):
            bots.on_hit(hit(), sent.extend, PLAYER)                # the hit itself
            for k in range(1, 6):
                with mock.patch.object(taser.time, "monotonic", return_value=0.4 * k + 0.01):
                    lf._taser_tick()
        self.assertLessEqual(self.bot["hp"], 0)
        kills = [m for m in sent if m[:1] == b"\xae"]
        self.assertEqual(len(kills), 1)
        self.assertFalse(taser.shocked(BOT))


if __name__ == "__main__":
    unittest.main()
