# SPDX-License-Identifier: AGPL-3.0-only
"""The Hacker perk takes over enemy drones and claymores (Oct 27). The hacker's game
sends f9 0d <object> as the hold starts and f9 0e <object> when it is done;
the official server told everyone f9 0e <hacker> <object>."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones, login_flow  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

HACKER, OWNER, MATE = 0x4B1, 0x2001, 0x4B2
FLYTRAP, LAWS, UAV, CLAYMORE = 0x8201, 0x8202, 0x8203, 0x7201


class Player:
    def __init__(self, entity):
        self.entity = entity
        self.account_id = 18
        self.launch_id = b"\x12" * 16


class Hacker(BotCase):
    def setUp(self):
        super().setUp()
        self.saved_obj = dict(drones._OBJ)
        drones._OBJ.clear()
        for obj, index in ((FLYTRAP, 34), (LAWS, 15), (UAV, 3)):
            drones._OBJ[obj] = {"owner": OWNER, "drone": index, "called": True, "hp": 400.0,
                                "last12": struct.pack("<3h3h", 0, 0, 100, 0, 0, 0)}
        self.saved_grenades = dict(bots._GRENADES)
        bots._GRENADES.clear()
        bots._GRENADES[CLAYMORE] = {"thrower": OWNER, "weapon": 225, "t": time.monotonic(), "placed": True,
                                    "at": (0.0, 0.0, 500.0)}
        teams = {HACKER: 1, MATE: 1, OWNER: 0}
        self.saved_lf = (login_flow._broadcast, login_flow._enemies, login_flow._has_perk)
        self.sent = []
        login_flow._broadcast = self.sent.extend
        login_flow._enemies = lambda a, b: teams.get(a) != teams.get(b)
        self.perk = True
        login_flow._has_perk = lambda e, p: self.perk and p == 95

    def tearDown(self):
        drones._OBJ.clear()
        drones._OBJ.update(self.saved_obj)
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved_grenades)
        login_flow._broadcast, login_flow._enemies, login_flow._has_perk = self.saved_lf
        super().tearDown()

    def hack(self, obj, who=HACKER, kind=0x0E):
        return login_flow.hack_message(Player(who), b"\xf9" + bytes([kind]) + struct.pack("<I", obj))

    def test_a_flytrap_changes_sides(self):
        self.assertTrue(self.hack(FLYTRAP, kind=0x0D))
        self.assertEqual(self.sent, [])                       # the start: nothing yet
        self.assertTrue(self.hack(FLYTRAP))
        self.assertEqual(self.sent, [b"\xf9\x0e" + struct.pack("<II", HACKER, FLYTRAP)])
        self.assertEqual(drones.side_of(drones._OBJ[FLYTRAP]), HACKER)
        self.assertEqual(drones._OBJ[FLYTRAP]["owner"], OWNER)   # still the caller's drone
        self.assertEqual(drones.controller_of(FLYTRAP), HACKER)  # but the hacker's game runs it

    def test_now_the_old_side_can_shoot_it(self):
        self.hack(LAWS)
        hit = (b"\x97" + struct.pack("<IIH", OWNER, LAWS, 5) + struct.pack("<3f", 0, 0, 0)
               + struct.pack("<3f", 0, 0, 1) + bytes(12) + struct.pack("<f", 100.0) + bytes(4))
        out = drones.shot(hit, lambda w, d: 30.0, OWNER, login_flow._enemies)
        self.assertEqual(out[0][:1], b"\x97")
        mate_hit = hit[:1] + struct.pack("<I", MATE) + hit[5:]
        self.assertEqual(drones.shot(mate_hit, lambda w, d: 30.0, MATE, login_flow._enemies), [])

    def test_the_hackers_game_runs_it(self):
        """Official recordings: the owner's game sends nothing more about a
        drone once it is hacked; the hacker's game fires it, moves it and
        gets its kills (Oct 27)."""
        self.hack(LAWS)
        c96 = b"\x96" + struct.pack("<IH", LAWS, 9107) + bytes(52) + struct.pack("<I", 5000)
        self.assertIsNone(drones.shell(c96, bots.new_object, sender=OWNER))       # not the old owner
        fired = drones.shell(c96, bots.new_object, sender=HACKER)
        self.assertIsNotNone(fired)
        self.assertEqual(fired[0], HACKER)
        self.assertEqual(bots.drone_shooter(LAWS), (HACKER, LAWS))                # its kills are the hacker's
        self.assertTrue(login_flow._own_drone(Player(HACKER), struct.pack("<I", LAWS)))
        self.assertFalse(login_flow._own_drone(Player(OWNER), struct.pack("<I", LAWS)))
        # F: the hacker picks it up to put it somewhere else
        pick = b"\x99\x01" + struct.pack("<II", LAWS, drones.PICKED_UP) + bytes(8)
        self.assertEqual(drones.object_state(pick, sender=OWNER), [])
        out = drones.object_state(pick, sender=HACKER)
        b5 = next(m for m in out if m[:1] == b"\xb5")
        self.assertEqual(struct.unpack_from("<I", b5, 1)[0], HACKER)

    def test_not_without_the_perk(self):
        self.perk = False
        self.assertTrue(self.hack(FLYTRAP))
        self.assertEqual(self.sent, [])
        self.assertNotIn("side", drones._OBJ[FLYTRAP])

    def test_not_a_uav_or_a_teammates(self):
        self.hack(UAV)
        self.hack(FLYTRAP, who=OWNER)
        self.assertEqual(self.sent, [])

    def test_a_claymore(self):
        self.hack(CLAYMORE)
        self.assertEqual(self.sent, [b"\xf9\x0e" + struct.pack("<II", HACKER, CLAYMORE)])
        self.assertEqual(bots._GRENADES[CLAYMORE]["thrower"], HACKER)

    def test_not_a_spring_mine_or_a_remote_bomb(self):
        # (Nov 1) took spring mines back out (an earlier decision had
        # added them); remote bombs stay the owner's (a player: the hacker would
        # need the detonator)
        mine, bomb = 0x7202, 0x7203
        base = dict(bots._GRENADES[CLAYMORE])
        bots._GRENADES[mine] = dict(base, weapon=224)
        bots._GRENADES[bomb] = dict(base, weapon=223)
        self.hack(mine)
        self.hack(bomb)
        self.assertEqual(self.sent, [])
        self.assertEqual(bots._GRENADES[mine]["thrower"], OWNER)
        self.assertEqual(bots._GRENADES[bomb]["thrower"], OWNER)

    def test_other_f9_untouched(self):
        self.assertFalse(login_flow.hack_message(Player(HACKER), b"\xf9\x0f" + bytes(8)))


if __name__ == "__main__":
    unittest.main()
