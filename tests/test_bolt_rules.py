# SPDX-License-Identifier: AGPL-3.0-only
"""Limited bolts in Crossbow Battle ("crossbow_unlimited": false) leave nobody helpless, and bots count theirs too."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, matchstate  # noqa: E402

ENT, BOT = 0x4C1, 0x2C1


class Bolts(unittest.TestCase):
    def setUp(self):
        self.settings = {"crossbow_unlimited": False}
        self.pushed = []
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.pushed.extend(msgs)),
                  mock.patch.dict(bots._STATE, {"timers": [], "unlimited_ammo": False}),
                  mock.patch.dict(bots._PLAYERS)):
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["bolt_rules"] = lf._bolt_rules(65)
        self.player = mock.Mock(entity=ENT)
        bots._PLAYERS[ENT] = {"ammo": {1: [194, 7, 1, 0, 1, 5]}, "ammo_slot": 1}

    def shoot(self):
        lf.ammo_fired(ENT, b"\xf1" + struct.pack("<I", ENT) + bytes(18) + struct.pack("<I", 1) + bytes(8))

    def due(self):
        with mock.patch.object(matchstate.MATCH, "players", {b"x": self.player}):
            for _t, fn in bots._STATE["timers"]:
                fn()

    def test_only_while_bolts_are_counted(self):
        self.assertEqual(lf._bolt_rules(65), {"life": 5, "kill": 1, "dry": 6.0})
        self.assertIsNone(lf._bolt_rules(62))
        self.settings["crossbow_unlimited"] = True
        self.assertIsNone(lf._bolt_rules(65))

    def test_an_empty_player_gets_one_back(self):
        self.shoot()
        self.assertEqual(len(bots._STATE["timers"]), 1)
        self.assertAlmostEqual(bots._STATE["timers"][0][0] - time.monotonic(), 6.0, delta=1.0)
        self.due()
        self.assertEqual(self.pushed, [b"\x9c" + struct.pack("<IQHHH", ENT, 7, 194, 0, 1)])
        self.due()                                                  # once only
        self.assertEqual(len(self.pushed), 1)

    def test_not_when_another_came_first_or_he_died(self):
        self.shoot()
        lf.ammo_own_item(ENT, 194)
        self.due()
        self.assertEqual(self.pushed, [])
        self.assertEqual(bots._PLAYERS[ENT]["ammo"][1][3], 1)
        bots._PLAYERS[ENT]["ammo"][1][2:4] = [0, 0]
        bots._PLAYERS[ENT]["dead"] = True
        self.due()
        self.assertEqual(self.pushed, [])

    def test_a_kill_s_magazine(self):
        self.settings["crossbow_kill_bolts"] = 3
        bots._STATE["bolt_rules"] = lf._bolt_rules(65)
        bots._PLAYERS[ENT]["ammo"][1][2:4] = [0, 0]
        lf.ammo_refill(ENT)
        self.assertEqual(bots._PLAYERS[ENT]["ammo"][1][3], 3)

    def test_bots_wait_for_a_bolt_too(self):
        bot = {"gun": 194, "reserve": 1, "hold_slot": 1}
        with mock.patch.dict(bots._STATE["bots"], {BOT: bot}), mock.patch.dict(bots._STATE, {"bot_unlimited_ammo": False}):
            now = time.monotonic()
            self.assertEqual(bots._bot_reload(BOT, bot, 1, now, []), 1)
            self.assertNotIn("dry_until", bot)
            bots._bot_reload(BOT, bot, 1, now, [])                  # the last one fired
            self.assertAlmostEqual(bot["dry_until"], now + 6.0)
            self.assertAlmostEqual(bot["reload_done"], now + 6.0 + bots.RELOAD_ANIM_SECONDS)
            bot["next_shot"] = now + 9
            bots._bot_kill_bolts(BOT)
            self.assertEqual(bot["reserve"], 1)
            self.assertNotIn("dry_until", bot)
            self.assertLess(bot["next_shot"], now + 4)
            bots._STATE["bolt_rules"] = None
            bot["reserve"] = 0
            bots._bot_reload(BOT, bot, 1, now, [])
            self.assertNotIn("dry_until", bot)


if __name__ == "__main__":
    unittest.main()
