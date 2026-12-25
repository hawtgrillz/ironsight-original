# SPDX-License-Identifier: AGPL-3.0-only
"""Knocked at full health (Dec 18; match setting "knock_at_max_hp"). The knocked
gauge over a downed teammate and the downed player's own HP bar show HP / max HP (client 0x1402e1670, 0x1402a25f0), so
a Sprint player (max 80) knocked at 100 showed a full gauge for 5 s, and a room's 200-HP bot a half-empty one. With the
setting the knocked HP is the character's full health and bleeds in proportion: still empty in 25 s."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import login_flow  # noqa: E402
import test_knock_down as kd  # noqa: E402
from test_bot_ai import make_bot  # noqa: E402

bots = login_flow.bots
A, ENEMY, BOT1, BOT2 = kd.A, kd.ENEMY, kd.BOT1, kd.BOT2


# the ticks until a knocked player at 100 HP and 4 a second is dead (the first tick starts the clock: dt 0)
BLEED_OUT_TICKS = int(login_flow.KNOCK_HP / login_flow.KNOCK_BLEED) + 1


class KnockAtMaxHp(unittest.TestCase):
    setUp = kd.KnockDown.setUp          # players A and B (team 1) and ENEMY in Team Battle Royale, knock_down_modes
    tearDown = kd.KnockDown.tearDown
    hit = kd.KnockDown.hit

    def sprint(self):
        bots._PLAYERS[A]["max_hp"] = 80.0
        bots._PLAYERS[A]["hp"] = 80.0

    def bleed_out_time(self):
        t = time.monotonic()
        for i in range(1, 60):
            login_flow._knock_tick(t + i)
            if bots._PLAYERS[A].get("dead"):
                return i
        return None

    def test_off_knocks_at_100_as_before(self):
        self.sprint()
        out = self.hit(self.a)
        self.assertIn(bots.change_hp(A, login_flow.KNOCK_HP), out)
        self.assertEqual(bots._PLAYERS[A]["hp"], login_flow.KNOCK_HP)
        self.assertEqual(self.bleed_out_time(), BLEED_OUT_TICKS)

    def test_on_knocks_at_full_health(self):
        self.settings["knock_at_max_hp"] = True
        self.sprint()
        out = self.hit(self.a)
        self.assertIn(bots.change_hp(A, 80.0), out)                     # the gauge starts full and moves at once
        self.assertEqual(bots._PLAYERS[A]["hp"], 80.0)
        self.assertAlmostEqual(bots._PLAYERS[A]["knocked"]["bleed"], 3.2)
        self.assertEqual(self.bleed_out_time(), BLEED_OUT_TICKS)                      # the same 25 s

    def test_on_at_100_is_unchanged(self):
        self.settings["knock_at_max_hp"] = True
        out = self.hit(self.a)
        self.assertIn(bots.change_hp(A, 100.0), out)
        self.assertAlmostEqual(bots._PLAYERS[A]["knocked"]["bleed"], login_flow.KNOCK_BLEED)

    def test_a_room_bots_full_health(self):
        self.settings["knock_at_max_hp"] = True
        b1, b2 = make_bot(BOT1, 0, (0, 0, 0)), make_bot(BOT2, 0, (0, 0, 2000))
        b1.update(max_hp=200.0, hp=1.0)
        b2.update(max_hp=200.0, hp=1.0)
        bots._STATE["bots"].update({BOT1: b1, BOT2: b2})
        with bots._STATE["lock"]:
            out = login_flow._bot_knock_hook(BOT1, A, 18)
        self.assertIn(bots.change_hp(BOT1, 200.0), out)
        self.assertAlmostEqual(b1["knocked"]["bleed"], 8.0)
        self.settings["knock_at_max_hp"] = False
        with bots._STATE["lock"]:
            out = login_flow._bot_knock_hook(BOT2, A, 18)                 # ENEMY (team 0) still stands
        self.assertIn(bots.change_hp(BOT2, login_flow.KNOCK_HP), out)     # off: 100, as before
        self.assertAlmostEqual(b2["knocked"]["bleed"], login_flow.KNOCK_BLEED)

    def test_a_knock_from_before_the_change_still_bleeds(self):
        self.hit(self.a)
        bots._PLAYERS[A]["knocked"].pop("bleed")                        # a knock made by the code before this
        self.assertEqual(self.bleed_out_time(), BLEED_OUT_TICKS)


if __name__ == "__main__":
    unittest.main()
