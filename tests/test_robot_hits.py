# SPDX-License-Identifier: AGPL-3.0-only
"""Robots don't bleed (Nov 11). The u8
before the kind in a 66-byte Attack says what the hit landed on: official,
3 on race man / woman, 38 on every robot (race guard / shooter)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

ROBOT, PERSON = 0x2601, 0x2602


class RobotHits(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(bots._STATE, {"robot_hook": lambda ent: ent == ROBOT, "robot_hit_material": True})
        p.start()
        self.addCleanup(p.stop)

    def test_a_bot_s_bullet(self):
        for target, want in ((ROBOT, 38), (PERSON, 3)):
            m = bots._bot_attack(target, 0x2001, (0, 0, 0), (0, 0, 1000), 70.0, weapon=1)
            self.assertEqual((len(m), m[-2]), (66, want))

    def test_a_thrown_knife_and_a_grenade_s_contact(self):
        v = (0.0, 0.0, 1.0)
        k = bots.knife_attack(ROBOT, 0x4B1, 226, 0x7001, (0, 0, 0), v, v, 2, 50.0, 300.0)
        c = bots.contact_attack(ROBOT, 0x4B1, 220, (0, 0, 0), v, v, 90.0, 300.0)
        self.assertEqual((k[-2], c[-2]), (38, 38))
        self.assertEqual(bots.knife_attack(PERSON, 0x4B1, 226, 0x7001, (0, 0, 0), v, v, 2, 50.0, 300.0)[-2], 3)

    def test_blasts_stay_3(self):
        g = bots.grenade_attack(ROBOT, 0x4B1, 220, 0x7002, (0, 0, 0), (0, 100, 50), 40.0, 50.0)
        self.assertEqual((len(g), g[-6]), (70, 3))

    def test_setting_off(self):
        bots._STATE["robot_hit_material"] = False
        self.assertEqual(bots._bot_attack(ROBOT, 0x2001, (0, 0, 0), (0, 0, 1000), 70.0, weapon=1)[-2], 3)

    def test_the_server_s_hook_knows_a_robot_bot(self):
        """login_flow's hook: a bot dressed as ACE-01 (39) is a robot, one
        in the custom male (1001) isn't."""
        parsed = {ROBOT: {"char": (39, 39, 0)}, PERSON: {"char": (1001, 1001, 0)}}
        fake_bots = {ROBOT: {"block": b"r"}, PERSON: {"block": b"p"}}
        with mock.patch.dict(bots._STATE, {"bots": fake_bots}), \
                mock.patch.object(lf, "parse_loadout_block",
                                  lambda b, o: (parsed[ROBOT if b == b"r" else PERSON], 0)):
            self.assertTrue(lf._is_robot_entity(ROBOT))
            self.assertFalse(lf._is_robot_entity(PERSON))


class HitPoint(unittest.TestCase):
    """Dec 23: where the game draws the blood or sparks, muzzle + direction x distance ("bot_hit_point")."""

    def lands(self, part, target=PERSON, dst=(300.0, -40.0, 400.0)):
        m = bots._bot_attack(target, 0x2001, (0, 0, 0), dst, 70.0, part, weapon=1)
        dist, (x, y, z, ux, uy, uz) = struct.unpack_from("<f", m, 20)[0], struct.unpack_from("<6f", m, 28)
        self.assertEqual((x, y, z), (0, bots.EYE_HEIGHT, 0))                       # the shot still starts at the bot's eyes
        self.assertAlmostEqual(ux * ux + uy * uy + uz * uz, 1.0, 4)
        return round(x + ux * dist - dst[0]), round(y + uy * dist - dst[1]), round(z + uz * dist - dst[2])

    def test_at_the_part_that_was_hit(self):
        with mock.patch.dict(bots._STATE, {"bot_hit_point": True, "stance": True}), mock.patch.dict(bots._PLAYERS, clear=True):
            for part, height in bots.PART_AIM_HEIGHT.items():
                self.assertEqual(self.lands(part), (0, height, 0))
            bots._PLAYERS[PERSON] = {"stance": 0x10}                               # crouched
            self.assertEqual(self.lands(2), (0, round(120 * 95 / 154), 0))

    def test_as_before_without_it(self):
        with mock.patch.dict(bots._STATE, {"bot_hit_point": False}):
            self.assertEqual({self.lands(p) for p in bots.PART_AIM_HEIGHT}, {(0, bots.EYE_HEIGHT, 0)})


class Hooked(unittest.TestCase):
    def test_login_flow_hooks_it_up(self):
        self.assertIs(bots._STATE.get("robot_hook"), lf._is_robot_entity)


if __name__ == "__main__":
    unittest.main()
