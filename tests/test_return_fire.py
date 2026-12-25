# SPDX-License-Identifier: AGPL-3.0-only
"""Bots answer fire (Nov 12): a bot just hit fights the one who hit it, past its usual sight and
before a nearer enemy."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402


class ReturnFire(BotCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda v=bots._STATE.get("return_fire"): bots._STATE.__setitem__("return_fire", v)
                        if v is not None else bots._STATE.pop("return_fire", None))
        bots._STATE["return_fire"] = True
        self.now = time.monotonic()
        self.b = make_bot(0x7101, 0, (0, 0, 0), yaw=0)       # facing +z
        bots._STATE["bots"] = {0x7101: self.b}

    def player(self, ent, pos, team=1):
        bots._PLAYERS[ent] = {"pos": list(pos), "team": team, "t": self.now, "hp": 100}

    def test_past_its_sight_only_when_hit(self):
        self.player(0x7201, (0, 0, 3200))                    # 32 m: past a rifle's 25 m
        self.assertIsNone(bots._targets(self.b, self.now, 2500))
        self.b["threat"] = (0x7201, self.now)
        self.assertEqual(bots._targets(self.b, self.now, 2500)[1], 0x7201)

    def test_the_one_who_hit_it_before_a_nearer_enemy(self):
        self.player(0x7201, (0, 0, 2000))
        self.player(0x7202, (0, 0, 600))
        self.assertEqual(bots._targets(self.b, self.now, 2500)[1], 0x7202)
        self.b["threat"] = (0x7201, self.now)
        self.assertEqual(bots._targets(self.b, self.now, 2500)[1], 0x7201)

    def test_an_enemy_bot_that_hit_it(self):
        other = make_bot(0x7102, 1, (0, 0, 3500))
        bots._STATE["bots"][0x7102] = other
        self.b["threat"] = (0x7102, self.now)
        self.assertEqual(bots._targets(self.b, self.now, 2500)[:2], ("bot", 0x7102))

    def test_not_too_far_old_hidden_or_a_teammate(self):
        self.player(0x7201, (0, 0, bots.RETURN_FIRE_RANGE + 100))
        self.b["threat"] = (0x7201, self.now)
        self.assertIsNone(bots._targets(self.b, self.now, 2500))
        bots._PLAYERS[0x7201]["pos"] = [0, 0, 3200]
        self.b["threat"] = (0x7201, self.now - bots.THREAT_SECONDS - 0.1)
        self.assertIsNone(bots._targets(self.b, self.now, 2500))
        self.b["threat"] = (0x7201, self.now)
        bots._PLAYERS[0x7201]["team"] = 0
        self.assertIsNone(bots._targets(self.b, self.now, 2500))
        bots._PLAYERS[0x7201]["team"] = 1
        self.b.pop("sight_memo", None)
        saved = bots.line_of_sight
        self.addCleanup(setattr, bots, "line_of_sight", saved)
        bots.line_of_sight = lambda *a, **k: False             # behind a wall
        self.assertIsNone(bots._targets(self.b, self.now, 2500))

    def test_setting_off_nearest_as_before(self):
        bots._STATE["return_fire"] = False
        self.player(0x7201, (0, 0, 2000))
        self.player(0x7202, (0, 0, 600))
        self.b["threat"] = (0x7201, self.now)
        self.assertEqual(bots._targets(self.b, self.now, 2500)[1], 0x7202)
        bots._PLAYERS.pop(0x7202)
        bots._PLAYERS[0x7201]["pos"] = [0, 0, 3200]
        self.assertIsNone(bots._targets(self.b, self.now, 2500))

    def test_fights_back_in_a_tick(self):
        self.player(0x7201, (3200, 0, 0))                    # 32 m to its side
        self.b["threat"] = (0x7201, time.monotonic())
        bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
        self.assertEqual(self.b["target"], 0x7201)
        self.assertEqual(self.b["yaw"], 0xC000)


if __name__ == "__main__":
    unittest.main()
