# SPDX-License-Identifier: AGPL-3.0-only
"""Melee hits as the official server sent them (Dec 22, 124 knife hits in 118 recordings: a light one flagged 0x82, a heavy
one 0, the blow's own way and distance), and fist / knife bots that stay before their enemy ("bot_melee_hold")."""
import math
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sightline_dev import bots, login_flow as lf  # noqa: E402


def fields(bf):
    return {"hp": struct.unpack_from("<f", bf, 6)[0], "by": struct.unpack_from("<I", bf, 14)[0], "dist": struct.unpack_from("<f", bf, 20)[0],
            "flags": struct.unpack_from("<I", bf, 24)[0], "v": struct.unpack_from("<9f", bf, 28), "kind": bf[64:]}


class Hits(unittest.TestCase):
    def hit(self, weapon, heavy):
        m = lf.sniper_melee_msg(7, 8, (0.0, 0.0, 0.0), heavy, weapon, (0.0, 0.0, 120.0))
        return bots._attack(8, 7, bots.melee_as_hit(m), 50.0, 2)

    def test_a_players_swing(self):
        light, heavy, fist = (fields(self.hit(*a)) for a in ((197, False), (197, True), (0, False)))
        self.assertEqual((light["flags"], heavy["flags"], fist["flags"]), (0x82, 0, 0))
        for f in (light, heavy, fist):
            self.assertAlmostEqual(f["dist"], math.hypot(120, 40), delta=0.1)
            self.assertAlmostEqual(math.hypot(*f["v"][3:6]), 1.0, places=4)
            self.assertGreater(f["v"][5], 0.9)                       # towards the one hit
            self.assertEqual([round(a + b, 4) for a, b in zip(f["v"][3:6], f["v"][6:9])], [0, 0, 0])
            self.assertEqual((f["by"], f["kind"]), (8, b"\x03\x06"))
        self.assertEqual(len(self.hit(197, True)), 66)

    def test_the_damage_is_still_picked_by_the_swing(self):
        for heavy, want in ((True, 100.0), (False, 50.0)):
            x = bots.melee_as_hit(lf.sniper_melee_msg(7, 8, (0, 0, 0), heavy, 197, (0, 0, 120)))
            self.assertEqual(bots.gun_damage(197, 2, struct.unpack_from("<f", x, 49)[0]), want)

    def test_a_bots_knife(self):
        at = ((0, 0, 0), (0, 0, 120), 50.0, 2)
        self.assertEqual(fields(bots._bot_attack(7, 8, *at, 197, light=True))["flags"], 0x82)
        self.assertEqual(fields(bots._bot_attack(7, 8, *at, 197))["flags"], 0)
        self.assertEqual(fields(bots._bot_attack(7, 8, *at, 1, light=False))["flags"], 0)       # a rifle, near


class Stands(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bots._STATE, {"melee_hold": True, "role_knife": 0}),
                  mock.patch.object(bots, "_melee_only", lambda: True)):
            p.start()
            self.addCleanup(p.stop)
        self.bot = {"pos": [0.0, 0.0, 0.0]}

    def stands(self, z, y=0.0, kind="player"):
        return bots._melee_stands(8, self.bot, kind, [0.0, y, z])

    def test_in_reach_it_stays(self):
        self.assertTrue(self.stands(140))
        self.assertFalse(self.stands(160))                   # the fist: 150 cm
        self.assertFalse(self.stands(100, kind="drone"))
        bots._STATE["role_knife"] = 197
        self.assertTrue(self.stands(160))
        self.assertTrue(self.stands(92, 99))                 # on stairs: how far apart they are counts
        self.assertFalse(self.stands(92, 170))
        bots._STATE["melee_hold"] = False
        self.assertFalse(self.stands(100))
        self.assertFalse(bots._melee_reaches(8, 92, 99))


class Watches(unittest.TestCase):
    class Room:                                               # a wall 1 m ahead (z), open to the sides
        def clear(self, a, b, *_skip):
            return b[2] < 100.0

    def test_not_at_a_wall(self):
        bot = {"pos": [0.0, 0.0, 0.0], "yaw": 0, "hold_until": 9.0}
        with mock.patch.dict(bots._STATE, {"look_open": True, "sight3d": self.Room()}):
            bots._look_open(bot, 0.0)
            self.assertIsNotNone(bot["open_yaw"])
            self.assertGreaterEqual(min(bot["yaw"], 65536 - bot["yaw"]), 4096 * 4 - 1)      # a quarter turn, no more than it needs
            self.assertLessEqual(min(bot["yaw"], 65536 - bot["yaw"]), 4096 * 5)
            free = {"pos": [0.0, 0.0, 0.0], "yaw": 32768, "hold_until": 9.0}
            bots._look_open(free, 0.0)
            self.assertEqual(free["yaw"], 32768)

    def test_as_near_as_it_can_get(self):
        nav = {"nodes": [[0, 0, 0], [0, 0, 1000], [0, 0, 2000], [0, 0, 5000]], "edges": [[1], [0, 2], [1, 3], [2]]}
        with mock.patch.dict(bots._NAV, nav), mock.patch.object(bots, "_blocked_links", lambda: {(2, 3), (3, 2)}):
            self.assertEqual(bots._route(0, 3), [])
            self.assertEqual(bots._near_route(0, 3), [0, 1, 2])
            self.assertEqual(bots._near_route(2, 3), [])           # there already


if __name__ == "__main__":
    unittest.main()
