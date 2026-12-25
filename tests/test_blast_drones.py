# SPDX-License-Identifier: AGPL-3.0-only
"""Blasts hurt enemy drones (Oct 26). Official: S 97 <drone> <where> <direction> <HP left>
<thrower> <weapon> <u32 8> for each drone caught in a blast, EMP x100 on a
drone (hittype_damage_info.xml)."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones, login_flow  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

PLAYER = 0x4B1
ENEMY = 0x2001
EMP_GRENADE, FRAG = 237, 220


def drone(obj, owner, index, pos, hp=None):
    drones._OBJ[obj] = {"owner": owner, "drone": index, "called": True,
                        "hp": float(hp if hp is not None else drones.DRONES[index][2]),
                        "last12": struct.pack("<3h3h", *pos, 0, 0, 0)}


class BlastOnDrones(BotCase):
    def setUp(self):
        super().setUp()
        self.saved_obj = dict(drones._OBJ)
        drones._OBJ.clear()
        self.saved_settings = login_flow.match_settings
        login_flow.match_settings = lambda: {}
        bots.set_nav(None)
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        bots._PLAYERS[ENEMY] = {"pos": [0, 0, 5000], "team": 0, "t": time.monotonic(), "hp": 100}
        self.sent = []

    def tearDown(self):
        drones._OBJ.clear()
        drones._OBJ.update(self.saved_obj)
        login_flow.match_settings = self.saved_settings
        super().tearDown()

    def go_off(self, weapon, at=(0.0, 0.0, 0.0)):
        g = {"thrower": PLAYER, "weapon": weapon, "t": time.monotonic()}
        bots.explode_at(0x7000, at, self.sent.extend, g)
        return [m for m in self.sent if m[:1] == b"\x97"]

    def test_emp_grenade_takes_a_drone_down(self):
        drone(0x8001, ENEMY, 15, (0, 0, 100))                   # an 800 HP drone 1 m away
        hits = self.go_off(EMP_GRENADE)
        self.assertEqual(len(hits), 1)
        obj, hp, by, gun, flag = struct.unpack_from("<I", hits[0], 1) + struct.unpack_from("<fIHI", hits[0], 29)
        self.assertEqual((obj, hp, by, gun, flag), (0x8001, 0.0, PLAYER, EMP_GRENADE, 8))
        self.assertTrue(drones._OBJ[0x8001]["destroyed"])
        self.assertIn(b"\x99\x01" + struct.pack("<II", 0x8001, 1), [m[:10] for m in self.sent])

    def test_emp_on_the_metal_reaper(self):
        """Oct 28, a player's report: 800 off its 1,800 HP from an EMP grenade 1 m away."""
        drone(0x8009, ENEMY, 14, (0, 0, 100))
        hits = self.go_off(EMP_GRENADE)
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(struct.unpack_from("<f", hits[0], 29)[0], 1000.0, places=3)

    def test_frag_hurts_by_its_own_damage(self):
        drone(0x8002, ENEMY, 9, (0, 0, 100))                    # 1200 HP
        hits = self.go_off(FRAG)
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(struct.unpack_from("<f", hits[0], 29)[0], 1200 - 150, places=3)
        self.assertFalse(drones._OBJ[0x8002].get("destroyed"))

    def test_not_own_or_far_drones(self):
        drone(0x8003, PLAYER, 15, (0, 0, 100))                  # the thrower's own
        drone(0x8004, ENEMY, 15, (0, 0, 3000))                  # 30 m away
        self.assertEqual(self.go_off(EMP_GRENADE), [])
        self.assertEqual(drones._OBJ[0x8003]["hp"], 800.0)

    def test_setting_off(self):
        login_flow.match_settings = lambda: {"blast_drones": False}
        drone(0x8005, ENEMY, 15, (0, 0, 100))
        self.assertEqual(self.go_off(EMP_GRENADE), [])

    def barrel(self, at=(0.0, 0.0, 0.0)):
        out = login_flow.barrel_blast(PLAYER, at)
        return [m for m in out if m[:1] == b"\x97"]

    def test_a_barrel_or_car_blast_hurts_enemy_drones(self):
        """Nov 11, a player's report: the blast's 200 at 1 m (the barrels' falloff), weapon 0xffff."""
        drone(0x8006, ENEMY, 9, (0, 0, 100))                    # 1200 HP
        drone(0x8007, PLAYER, 9, (0, 0, 100))                   # the shooter's own: no
        drone(0x8008, ENEMY, 9, (0, 0, 2000))                   # 20 m away: no
        hits = self.barrel()
        self.assertEqual(len(hits), 1)
        obj, hp, by, gun, flag = struct.unpack_from("<I", hits[0], 1) + struct.unpack_from("<fIHI", hits[0], 29)
        self.assertEqual((obj, by, gun, flag), (0x8006, PLAYER, 0xFFFF, 8))
        self.assertAlmostEqual(hp, 1200 - 200, places=3)
        self.assertEqual(drones._OBJ[0x8007]["hp"], 1200.0)
        self.assertEqual(drones._OBJ[0x8008]["hp"], 1200.0)

    def test_barrel_setting_off(self):
        login_flow.match_settings = lambda: {"barrel_blast_drones": False}
        drone(0x8009, ENEMY, 9, (0, 0, 100))
        self.assertEqual(self.barrel(), [])



class CarrierFieldObject(unittest.TestCase):
    """The Orca carrier's and the walkers' b1 03 go to the owner too
    (official); a LaWS's doesn't (the carried ghost)."""

    def setUp(self):
        self.saved = dict(drones._OBJ)

    def tearDown(self):
        drones._OBJ.clear()
        drones._OBJ.update(self.saved)

    def test_which(self):
        for obj, index, want in ((0x9001, 23, True), (0x9002, 14, True), (0x9003, 15, False), (0x9004, 19, False), (0x9005, 7, True)):
            drones._OBJ[obj] = {"owner": PLAYER, "drone": index, "called": True}
            self.assertEqual(drones.owner_sees_field_object(b"\xd1" + struct.pack("<I", obj)), want, index)
        self.assertFalse(drones.owner_sees_field_object(b"\xd1" + struct.pack("<I", 0x9999)))


if __name__ == "__main__":
    unittest.main()
