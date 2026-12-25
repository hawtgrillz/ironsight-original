# SPDX-License-Identifier: AGPL-3.0-only
"""Bots slow down aiming and strafing while they fight (Nov 5). Official players' states: the
move code by the way they went against the way they faced (0x06 ahead,
0x07 / 0x08 diagonals, 0x09 / 0x0a sideways, 0x0b back, 0x0c back to a
side), aiming 358 cm/s ahead and 286 sideways, from the hip 472 / 373."""
import math
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


def yaw(deg: float) -> int:
    return int(deg / 360.0 * 65536) & 0xFFFF


class Codes(unittest.TestCase):
    def test_the_official_codes(self):
        self.assertEqual(bots.move_code(yaw(10), yaw(0)), 0x06)
        self.assertEqual(bots.move_code(yaw(-45), yaw(0)), 0x07)
        self.assertEqual(bots.move_code(yaw(45), yaw(0)), 0x08)
        self.assertEqual(bots.move_code(yaw(-90), yaw(0)), 0x09)
        self.assertEqual(bots.move_code(yaw(90), yaw(0)), 0x0A)
        self.assertEqual(bots.move_code(yaw(180), yaw(0)), 0x0B)
        self.assertEqual(bots.move_code(yaw(-135), yaw(0)), 0x0C)
        self.assertEqual(bots.move_code(yaw(350), yaw(340)), 0x06)       # across 0


class Gait(unittest.TestCase):
    def bot(self, face_deg, target=True, shooting=False):
        now = time.monotonic()
        b = {"pos": [0.0, 0.0, 0.0], "aim_yaw": yaw(face_deg), "target": 5 if target else None,
             "next_shot": now + (0.1 if shooting else 5.0), "shot_t": now - 5.0}
        return b, now

    def node_at(self, deg):
        # the game's forward is (-sin, cos)
        r = math.radians(deg)
        return (-math.sin(r) * 500.0, 0.0, math.cos(r) * 500.0)

    def test_strafing_while_aiming_is_slow(self):
        b, now = self.bot(0, shooting=True)
        self.assertEqual(bots._fight_gait(b, self.node_at(90), now), bots.BOT_AIM_SIDE_SPEED)
        self.assertEqual(b["move_code"], 0x0A)
        self.assertEqual(bots._fight_gait(b, self.node_at(0), now), bots.BOT_AIM_SPEED)
        self.assertEqual(b["move_code"], 0x06)
        self.assertEqual(bots._fight_gait(b, self.node_at(180), now), bots.BOT_AIM_SIDE_SPEED)
        self.assertEqual(b["move_code"], 0x0B)

    def test_from_the_hip(self):
        b, now = self.bot(0, shooting=False)
        # Nov 28, a player's report: from the hip too, at the aimed sideways speed
        self.addCleanup(bots._STATE.__setitem__, "side_speed", bots._STATE.get("side_speed", bots.BOT_FIGHT_SIDE_SPEED))
        bots._STATE["side_speed"] = bots.BOT_FIGHT_SIDE_SPEED
        self.assertEqual(bots._fight_gait(b, self.node_at(-90), now), bots.BOT_FIGHT_SIDE_SPEED)
        self.assertEqual(bots._fight_gait(b, self.node_at(0), now), bots.BOT_RUN_SPEED)
        bots._STATE["side_speed"] = bots.BOT_SIDE_SPEED            # "bot_side_speed": 375, as before
        self.assertEqual(bots._fight_gait(b, self.node_at(-90), now), bots.BOT_SIDE_SPEED)

    def test_no_target_runs_as_before(self):
        b, now = self.bot(0, target=False)
        self.assertEqual(bots._fight_gait(b, self.node_at(90), now), bots.BOT_RUN_SPEED)
        self.assertEqual(b["move_code"], bots.RUN_FLAGS >> 8)

    def test_all_slower_than_running(self):
        self.assertLess(bots.BOT_AIM_SIDE_SPEED, bots.BOT_AIM_SPEED)
        self.assertLess(bots.BOT_AIM_SPEED, bots.BOT_RUN_SPEED)
        self.assertLess(bots.BOT_SIDE_SPEED, bots.BOT_RUN_SPEED)


if __name__ == "__main__":
    unittest.main()
