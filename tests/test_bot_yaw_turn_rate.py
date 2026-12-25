# SPDX-License-Identifier: AGPL-3.0-only
"""The yaw a bot's states show turns at a player's pace (Dec 11: bots snap their view).
match_settings "bot_yaw_turn_rate" (deg/s; 0 = at once, as before)."""
import unittest

from sightline_dev import bots

DEG = 65536.0 / 360.0


def deg_of(u16):
    d = u16 / DEG
    return d - 360.0 if d > 180.0 else d


class BotYawTurnRate(unittest.TestCase):
    def setUp(self):
        saved = bots._STATE.get("yaw_turn_rate")
        self.addCleanup(lambda: bots._STATE.__setitem__("yaw_turn_rate", saved))

    def test_off_is_at_once(self):
        bots._STATE["yaw_turn_rate"] = 0.0
        bot = {"yaw": 0}
        bots._shown_yaw(bot, 10.0)
        bot["yaw"] = 0x8000
        self.assertEqual(bots._shown_yaw(bot, 10.033), 0x8000)

    def test_turns_at_the_rate(self):
        bots._STATE["yaw_turn_rate"] = 700.0
        bot = {"yaw": 0}
        self.assertEqual(bots._shown_yaw(bot, 10.0), 0)        # first state: as it is
        bot["yaw"] = int(90 * DEG)                               # a new target 90 degrees to the left
        first = deg_of(bots._shown_yaw(bot, 10.033))
        self.assertAlmostEqual(first, 700 * 0.033, delta=0.1)
        t, shown = 10.033, first
        while abs(shown - 90.0) > 0.01:
            t += 0.033
            shown = deg_of(bots._shown_yaw(bot, t))
            self.assertLess(t, 11.0)
        self.assertAlmostEqual(t - 10.0, 0.132, delta=0.034)     # ~130 ms for 90 degrees

    def test_short_way_round(self):
        bots._STATE["yaw_turn_rate"] = 700.0
        bot = {"yaw": int(170 * DEG)}
        bots._shown_yaw(bot, 5.0)
        bot["yaw"] = int(-170 * DEG) & 0xFFFF                     # 20 degrees on, across the 180 line
        shown = deg_of(bots._shown_yaw(bot, 5.02))
        self.assertTrue(shown > 170.0 or shown < -170.0, shown)

    def test_small_change_lands(self):
        bots._STATE["yaw_turn_rate"] = 700.0
        bot = {"yaw": 1000}
        bots._shown_yaw(bot, 1.0)
        bot["yaw"] = 1100
        self.assertEqual(bots._shown_yaw(bot, 1.033), 1100)

    def test_after_a_gap_or_a_death_it_snaps(self):
        bots._STATE["yaw_turn_rate"] = 700.0
        bot = {"yaw": 0}
        bots._shown_yaw(bot, 1.0)
        bot["yaw"] = 0x8000
        self.assertEqual(bots._shown_yaw(bot, 2.0), 0x8000)     # no state for a second: as it is
        bot["shown_yaw"] = None                                  # (the dead body's states clear it)
        bot["yaw"] = 0x4000
        self.assertEqual(bots._shown_yaw(bot, 2.033), 0x4000)

    def test_setting(self):
        saved = {k: bots._STATE.get(k) for k in list(bots._STATE)}
        try:
            bots.set_extras({"bot_yaw_turn_rate": 700})
            self.assertEqual(bots._STATE["yaw_turn_rate"], 700.0)
            bots.set_extras({"bot_yaw_turn_rate": "x"})
            self.assertEqual(bots._STATE["yaw_turn_rate"], 0.0)
            bots.set_extras({})
            self.assertEqual(bots._STATE["yaw_turn_rate"], 0.0)
        finally:
            bots._STATE.update(saved)


if __name__ == "__main__":
    unittest.main()
