# SPDX-License-Identifier: AGPL-3.0-only
"""A bot that is hit flinches as a player's view does (match setting "bot_flinch", bots.flinch_bot)."""
import math
import os
import random
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

AK12, UZI, KAR98, SHIELD = 1, 70, 118, 209


class Power(unittest.TestCase):
    """the game's own numbers (gun_info.xml, ironsight.exe 0x1400ca560)"""

    def test_by_distance(self):
        g = bots.GUNS[AK12]
        near, far = g["range_min"] - 1, g["range_max"] + 1
        self.assertEqual(bots.flinch_power(AK12, 2, near, AK12), 40)
        self.assertEqual(bots.flinch_power(AK12, 2, far, AK12), 20)
        self.assertEqual(bots.flinch_power(AK12, 2, (g["range_min"] + g["range_max"]) / 2, AK12), 30)

    def test_head_and_neck(self):
        self.assertEqual([bots.flinch_power(AK12, part, 0.0, AK12) for part in range(7)], [60, 60, 40, 40, 40, 40, 40])

    def test_a_sniper_rifle_in_hand(self):
        self.assertEqual(bots.flinch_power(UZI, 2, 0.0, KAR98), 100)            # 60 x 2.5, at most 100
        self.assertEqual(bots.flinch_power(AK12, 2, 1e6, KAR98), 50)            # 20 x 2.5

    def test_soft_point_adds_20(self):
        self.assertEqual(bots.flinch_power(AK12, 2, 0.0, AK12, bots.SOFT_POINT_ADD), 60)
        self.assertEqual(bots.flinch_power(AK12, 2, 1e6, AK12, bots.SOFT_POINT_ADD), 40)

    def test_an_unknown_gun(self):
        self.assertEqual(bots.flinch_power(60000, 2, 0.0, None), 0)

    def test_the_setting(self):
        for value, out in ((True, 1.0), (False, 0.0), (None, 0.0), ("on", 0.0), (2, 2.0), (99, 3.0), (-1, 0.0),
                           (float("nan"), 0.0)):
            self.assertEqual(bots.flinch_setting(value), out, value)


class Flinch(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("bot_flinch", "soft_point_hook", "attach_mods_hook", "live_at")}
        was_bots, was_players = dict(bots._STATE["bots"]), dict(bots._PLAYERS)

        def back():
            bots._STATE.update(saved)
            for d, was in ((bots._STATE["bots"], was_bots), (bots._PLAYERS, was_players)):
                d.clear()
                d.update(was)
        self.addCleanup(back)
        bots._STATE["bots"].clear()
        bots._PLAYERS.clear()
        bots._STATE.update(bot_flinch=1.0, soft_point_hook=None, attach_mods_hook=None)
        bots._PLAYERS[5] = {"team": 0, "hp": 100.0, "pos": [0.0, 0.0, 0.0]}
        self.bot = bots._STATE["bots"][7] = {"id": 7, "team": 1, "hp": 100.0, "pos": [900.0, 0.0, 0.0], "path": [],
                                             "gun": AK12, "name": "x"}

    def hit(self, weapon=AK12, distance=900.0):
        h = bytearray(61)
        struct.pack_into("<BIIH", h, 0, 0x90, 7, 5, weapon)
        struct.pack_into("<f", h, 49, distance)
        self.assertTrue(bots.on_hit(bytes(h), lambda out: None))

    def test_a_players_hit(self):
        t = time.monotonic()
        self.hit()
        at, deg, seconds, _settle = self.bot["flinch"]
        self.assertAlmostEqual(deg, 2.0)                                       # 5 degrees x 40 %
        self.assertAlmostEqual(seconds, 0.056)                                 # 40 x 1.4 ms
        self.assertGreaterEqual(self.bot["next_shot"], t + 0.056)

    def test_hits_meanwhile_start_no_second_one(self):
        self.hit()
        first = self.bot["flinch"]
        bots.flinch_bot(self.bot, 7, 5, UZI, 0, 100.0, first[0] + 0.05)
        self.assertIs(self.bot["flinch"], first)
        bots.flinch_bot(self.bot, 7, 5, UZI, 0, 100.0, first[0] + 0.06)
        self.assertIsNot(self.bot["flinch"], first)

    def test_off_nothing_changes(self):
        bots._STATE["bot_flinch"] = 0.0
        state = random.getstate()
        self.hit()
        self.assertNotIn("flinch", self.bot)
        self.assertNotIn("next_shot", self.bot)
        self.assertEqual(random.getstate(), state)

    def test_not_an_npc_nor_a_dead_bot(self):
        for change in ({"npc": "reaper"}, {"hp": 0}):
            with mock.patch.dict(self.bot, change):
                bots.flinch_bot(self.bot, 7, 5, AK12, 2, 0.0, 1.0)
                self.assertNotIn("flinch", self.bot)

    def test_soft_point(self):
        bots._STATE["soft_point_hook"] = lambda entity, gun: (entity, gun) == (5, AK12)
        self.hit()
        self.assertAlmostEqual(self.bot["flinch"][1], 3.0)

    def test_how_often_it_still_hits(self):
        self.bot["flinch"] = (100.0, 2.0, 0.056, 0.16)
        self.assertEqual(bots.flinch_keeps(self.bot, 500.0, 100.01), 1.0)      # 17 cm off: still on the body
        self.assertAlmostEqual(bots.flinch_keeps(self.bot, 2000.0, 100.01), 25.0 / (2000.0 * math.tan(math.radians(2.0))))
        half = bots.flinch_keeps(self.bot, 2000.0, 100.0 + 0.056 + 0.08)
        self.assertGreater(half, bots.flinch_keeps(self.bot, 2000.0, 100.05))
        self.assertEqual(bots.flinch_keeps(self.bot, 2000.0, 100.3), 1.0)
        self.assertNotIn("flinch", self.bot)


class SoftPointHook(unittest.TestCase):
    def test_reads_the_life_block(self):
        lf._SOFT_CACHE.clear()
        self.addCleanup(lf._SOFT_CACHE.clear)
        with mock.patch.dict(bots._STATE["bots"], {77: {"block": b"x"}}, clear=True), \
                mock.patch.object(lf, "_block_attachments", lambda block, gun: [103] if gun == AK12 else [101]), \
                mock.patch.object(lf.gungame, "active", lambda: False):
            self.assertTrue(lf._soft_point(77, AK12))
            self.assertFalse(lf._soft_point(77, UZI))
            self.assertFalse(lf._soft_point(12345, AK12))


if __name__ == "__main__":
    unittest.main()
