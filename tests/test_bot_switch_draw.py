# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's weapon switch plays its draw (Dec 17). Official players' switches: ChangeWeapon 85 and f3 12 at once, f3 13 ~174 ms,
f3 14 ~197 ms, the idle f3 48 ~600 ms later, and no shot for ~0.45 s. Ours sent all of it at once, so the idle ended the
draw. match_settings "bot_switch_draw" (default on): timed; false = as before."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

ENT = 0x2009


def codes(msgs):
    return [m[5] for m in msgs if m[:1] == b"\xf3"]


class SwitchDraw(unittest.TestCase):
    def setUp(self):
        self.addCleanup(bots._STATE.__setitem__, "bot_switch_draw", bots._STATE.get("bot_switch_draw"))
        bots._STATE["bot_switch_draw"] = True
        self.bot = {"hp": 100, "team": 0, "hold_slot": 1}

    def test_timed_like_a_player(self):
        out = bots._switch_msgs(ENT, 1, self.bot, 100.0)
        self.assertEqual(out[0], b"\x85" + struct.pack("<IBIB", ENT, 1, 0x414, 0))
        self.assertEqual(codes(out), [0x12])                         # the draw starts; no idle yet
        self.assertGreaterEqual(self.bot["next_shot"], 100.0 + bots.SWITCH_DRAW_SECONDS)
        later = {}
        for k in range(1, 30):
            now = 100.0 + k * 0.05
            got = []
            bots._switch_tick(ENT, self.bot, now, got)
            for c in codes(got):
                later[c] = round(now - 100.0, 2)
        self.assertEqual(sorted(later), [0x13, 0x14, bots.SUB_IDLE])
        self.assertAlmostEqual(later[0x13], 0.2, delta=0.051)
        self.assertAlmostEqual(later[0x14], 0.2, delta=0.051)
        self.assertAlmostEqual(later[bots.SUB_IDLE], 0.65, delta=0.051)
        self.assertNotIn("switch_subs", self.bot)

    def test_off_is_all_at_once(self):
        bots._STATE["bot_switch_draw"] = False
        out = bots._switch_msgs(ENT, 0, self.bot, 100.0)
        self.assertEqual(codes(out), [0x12, 0x13, 0x14, bots.SUB_IDLE])
        self.assertNotIn("switch_subs", self.bot)

    def test_without_a_time_as_before(self):
        self.assertEqual(codes(bots._switch_msgs(ENT, 0)), [0x12, 0x13, 0x14, bots.SUB_IDLE])

    def test_the_gun_back_after_the_knife(self):
        bot = {"hp": 100, "team": 0, "hold_slot": 0, "pos": [0, 0, 0],
               "knife": {"hit_at": None, "back_at": 50.0, "target": None}}
        tcp = []
        bots._knife_tick(ENT, bot, 50.0, tcp, lambda m: None, lambda e: [])
        self.assertEqual(codes(tcp), [0x12])
        self.assertTrue(bot.get("switch_subs"))
        self.assertGreaterEqual(bot["next_shot"], 50.0 + bots.KNIFE_DRAW_SECONDS)

    def test_a_shot_waits_for_the_draw(self):
        self.bot["next_shot"] = 0.0
        bots._gun_in_hand(ENT, self.bot, 10.0)
        self.assertGreaterEqual(self.bot["next_shot"], 10.0 + bots.SWITCH_DRAW_SECONDS)


if __name__ == "__main__":
    unittest.main()
