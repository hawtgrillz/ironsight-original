# SPDX-License-Identifier: AGPL-3.0-only
"""Knife-only bots (Melee mode, Cyborg mode cyborgs) stab placed enemy drones (Nov 28): the swing on a drone target, the hit queued for drone_shot_hook,
and handed over by combat_tick outside the lock."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, DRONE = 0x6001, 0x51234


def swings(msgs):
    return [m[6] for m in msgs if m[:1] == b"\xf3" and len(m) >= 7 and m[5] == bots.SUB_MELEE]


class KnifeDrones(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers",
                  "knife_gun_game", "knife_drones", "knife_drone_hits"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["knife"] = True
        bots._STATE["no_knife_mode"] = False
        bots._STATE["knife_gun_game"] = False
        bots._STATE["role_knife"] = 197
        bots._STATE["bot_gun_hook"] = lambda e: None
        bots._STATE["melee_hook"] = None
        bots._STATE["timers"] = []
        bots._STATE["knife_drones"] = True
        bots._STATE["knife_drone_hits"] = []
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot}
        self.now = time.monotonic()

    def swing(self, tpos=(0, 0, 120)):
        out = []
        with mock.patch("random.random", return_value=0.0), mock.patch("random.uniform", return_value=0.2):
            bots._knife_swing(BOT, self.bot, "drone", DRONE, list(tpos), self.now, out)
            got = bots._knife_swing(BOT, self.bot, "drone", DRONE, list(tpos), self.now + 0.2, out)
        return got, out

    def test_cyborg_stabs_a_drone(self):
        self.bot["melee_only"] = True
        got, out = self.swing()
        self.assertTrue(got)
        self.assertEqual(len(swings(out)), 1)
        bots._knife_tick(BOT, self.bot, self.now + 0.9, [], lambda m: None, lambda e: [])
        hits = bots._STATE["knife_drone_hits"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][:3], (BOT, DRONE, 197))

    def test_drone_walked_out_of_reach_no_hit(self):
        self.bot["melee_only"] = True
        self.swing()
        self.bot["pos"] = [0, 0, -600]
        bots._knife_tick(BOT, self.bot, self.now + 0.9, [], lambda m: None, lambda e: [])
        self.assertEqual(bots._STATE["knife_drone_hits"], [])

    def test_a_gun_bot_still_shoots_drones(self):
        got, out = self.swing()
        self.assertFalse(got)
        self.assertEqual(swings(out), [])

    def test_setting_off(self):
        self.bot["melee_only"] = True
        bots._STATE["knife_drones"] = False
        got, out = self.swing()
        self.assertFalse(got)

    def test_air_drone_left_alone(self):
        self.bot["melee_only"] = True
        got, out = self.swing((0, 600, 50))
        self.assertFalse(got)
        self.assertEqual(swings(out), [])

    def test_far_drone_closes_in(self):
        self.bot["melee_only"] = True
        got, out = self.swing((0, 0, 900))
        self.assertTrue(got)                  # on its knife: walks up to it, no shot
        self.assertEqual(swings(out), [])

    def test_damage_is_the_flat_knife_hit(self):
        self.assertEqual(login_flow._drone_hit_damage(197, 100.0, 0), login_flow.DRONE_MELEE_DAMAGE)


if __name__ == "__main__":
    unittest.main()
