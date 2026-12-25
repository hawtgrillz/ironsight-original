# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' threat memory (Nov 25, Dam: from a high
spot they picked at bots for ages and was shot back once). Match setting "bot_threat_memory": a shot passing close to
a bot alerts it, a bot under fire it can't answer heads for the shooter, and a bot that dies makes for its killer
after it respawns while they stay where they were."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, MATE, PLAYER = 0x6021, 0x6022, 0x7021


def f1(shooter, muzzle, impact):
    """A client WeaponFire F1: u32 shooter, 3 x i16 muzzle, 3 x i16 impact (cm), u32 0, u16 0, u32 slot."""
    return b"\xf1" + struct.pack("<I3h3hIHI", shooter, *muzzle, *impact, 0, 0, 0)


class ThreatMemory(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("bot_threat_memory", "lock"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)
        bots._STATE["bot_threat_memory"] = True
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        self.mate = make_bot(MATE, 1, (300, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot, MATE: self.mate}
        bots._PLAYERS[PLAYER] = {"pos": [0, 600, 3000], "team": 1, "hp": 100.0}
        self.now = time.monotonic()

    def test_a_shot_past_an_enemy_bot_alerts_it(self):
        with mock.patch.object(bots, "_sees", return_value=True):
            n = bots.near_miss(PLAYER, f1(PLAYER, (0, 750, 3000), (80, 100, -500)), self.now)
        self.assertEqual(n, 1)                                  # passes ~1 m from the bot's chest; the mate's team
        self.assertEqual(self.bot["threat"], (PLAYER, self.now))
        self.assertNotIn("threat", self.mate)

    def test_a_shot_far_off_does_nothing(self):
        n = bots.near_miss(PLAYER, f1(PLAYER, (0, 750, 3000), (2000, 100, -500)), self.now)
        self.assertEqual(n, 0)
        self.assertNotIn("threat", self.bot)

    def test_off_by_default(self):
        bots._STATE["bot_threat_memory"] = False
        self.assertEqual(bots.near_miss(PLAYER, f1(PLAYER, (0, 750, 3000), (0, 100, -500)), self.now), 0)
        self.assertNotIn("threat", self.bot)

    def test_a_shooter_high_above_is_sought_out(self):
        with mock.patch.object(bots, "_sees", return_value=True):
            bots.near_miss(PLAYER, f1(PLAYER, (0, 750, 3000), (0, 100, -500)), self.now)
        self.assertEqual(self.bot["last_seen"][0], [0, 600, 3000])  # 6 m above it: it heads up there

    def test_a_shooter_on_its_level_in_sight_is_just_fought(self):
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, 3000]
        with mock.patch.object(bots, "_sees", return_value=True):
            bots.near_miss(PLAYER, f1(PLAYER, (0, 150, 3000), (0, 100, -500)), self.now)
        self.assertNotIn("last_seen", self.bot)

    def test_revenge_while_the_killer_stays(self):
        self.bot["revenge"] = (PLAYER, [0, 600, 3000], self.now)
        self.assertEqual(bots._revenge_goal(self.bot, self.now + 10), [0, 600, 3000])
        bots._PLAYERS[PLAYER]["pos"] = [0, 600, 3000 + bots.REVENGE_STAY + 100]   # moved on: forgotten
        self.assertIsNone(bots._revenge_goal(self.bot, self.now + 11))
        self.assertNotIn("revenge", self.bot)

    def test_revenge_runs_out(self):
        self.bot["revenge"] = (PLAYER, [0, 600, 3000], self.now)
        self.assertIsNone(bots._revenge_goal(self.bot, self.now + bots.REVENGE_SECONDS + 1))

    def test_dying_remembers_the_killer(self):
        timers = bots._STATE.get("timers")
        self.addCleanup(bots._STATE.__setitem__, "timers", timers)
        bots._STATE["timers"] = []
        with mock.patch.object(bots, "knock_bot", return_value=None), \
                mock.patch.object(bots, "kill_msgs", return_value=[]), \
                mock.patch.object(bots, "drop_knives_on", return_value=None), \
                mock.patch.object(bots, "_add_team_point", return_value=None):
            bots._kill_bot(BOT, PLAYER, 1, self.now, [], lambda m: None)
        self.assertEqual(self.bot["revenge"][:2], (PLAYER, [0, 600, 3000]))


if __name__ == "__main__":
    unittest.main()
