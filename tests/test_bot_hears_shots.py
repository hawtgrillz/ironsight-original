# SPDX-License-Identifier: AGPL-3.0-only
"""Bots hear loud shots (Dec 23): by the gun's own loudness, not with a silencer, only when they have nothing better to do.
Match setting "bot_hears_shots"."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, MATE, ME = 0x6001, 0x6002, 0x7001
AK, VSS, PISTOL = 1, 123, 180


class Hearing(BotCase):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.dict(bots._STATE, {"bot_hears_shots": True, "silenced_hook": None, "ffa": False}),
                  mock.patch.dict(bots._HEARD_AT, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        self.bot.update(target=None, path=[1, 2])
        self.mate = make_bot(MATE, 1, (300, 0, 0))
        bots._STATE["bots"] = {BOT: self.bot, MATE: self.mate}
        bots._PLAYERS[ME] = {"pos": [0, 0, 2500], "team": 1, "hp": 100.0}
        self.addCleanup(bots._PLAYERS.pop, ME, None)
        self.now = time.monotonic()

    def shot(self, gun=AK, go=0.0, at=0.0):
        with mock.patch("random.random", return_value=go):
            return bots.hear_shot(ME, gun, self.now + at)

    def test_an_enemy_bot_in_reach_hears_a_rifle(self):
        self.assertEqual(self.shot(), 1)
        self.assertEqual(self.bot["heard"][0], [0, 0, 2500])
        self.assertEqual(self.bot["last_seen"][0], [0, 0, 2500])     # and goes to see
        self.assertEqual(self.bot["path"], [])
        self.assertNotIn("heard", self.mate)

    def test_every_second_one_only_looks(self):
        self.shot(go=0.9)
        self.assertIn("heard", self.bot)
        self.assertEqual(self.bot["path"], [1, 2])

    def test_a_pistol_reaches_less_far_and_a_silenced_gun_not_at_all(self):
        self.assertEqual(self.shot(PISTOL), 0)
        self.assertEqual(self.shot(VSS, at=2), 0)
        bots._STATE["silenced_hook"] = lambda e, g: True
        self.assertEqual(self.shot(at=4), 0)

    def test_busy_bots_carry_on(self):
        for busy in ({"target": MATE}, {"focus": [0, 0, 0]}, {"flag_run": True}, {"npc": True}, {"hp": 0},
                     {"threat": (ME, self.now)}, {"knocked": True}):
            with self.subTest(busy=busy), mock.patch.dict(self.bot, busy):
                bots._HEARD_AT.clear()
                self.assertEqual(self.shot(), 0)

    def test_not_at_every_shot(self):
        self.shot()
        self.assertEqual(self.shot(at=0.5), 0)
        self.assertEqual(self.shot(at=2.0), 0)
        self.assertEqual(self.shot(at=5.0), 1)

    def test_off(self):
        bots._STATE["bot_hears_shots"] = False
        self.assertEqual(self.shot(), 0)

    def test_the_silencer_is_read_from_the_loadout(self):
        self.bot["block"] = b"block"
        with mock.patch.dict(lf._SILENCED_CACHE, {}, clear=True):
            with mock.patch.object(lf, "_block_attachments", return_value=[3, 35]):
                self.assertTrue(lf._gun_silenced(BOT, AK))
            with mock.patch.object(lf, "_block_attachments", return_value=[3]):
                self.assertFalse(lf._gun_silenced(BOT, 2))


if __name__ == "__main__":
    unittest.main()
