# SPDX-License-Identifier: AGPL-3.0-only
"""The Flytrap shoots enemy grenades down (Oct 27). Official: S 97 <grenade> ... HP 0, 99 01 <grenade> 1, 8f
<grenade> ... u8 1, and no blast; the owner gets cd 41/81 +10."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones, login_flow  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

OWNER = 0x4B1
ENEMY = 0x2001
MATE = 0x2002
FLYTRAP_OBJ, GRENADE = 0x8101, 0x7101


def laser_hit(flytrap=FLYTRAP_OBJ, obj=GRENADE, weapon=9118, start=(100.0, 150.0, 0.0),
              direction=(0.0, 0.0, -1.0), length=400.0):
    back = tuple(-v for v in direction)
    return (b"\x97" + struct.pack("<IIH", flytrap, obj, weapon) + struct.pack("<3f", *start)
            + struct.pack("<3f", *direction) + struct.pack("<3f", *back) + struct.pack("<f", length)
            + bytes(12))


class FakePlayer:
    def __init__(self, entity):
        self.entity = entity
        self.account_id = 69
        self.launch_id = b"\x45" * 16


class Flytrap(BotCase):
    def setUp(self):
        super().setUp()
        self.saved_obj = dict(drones._OBJ)
        drones._OBJ.clear()
        drones._OBJ[FLYTRAP_OBJ] = {"owner": OWNER, "drone": drones.FLYTRAP, "called": True, "hp": 400.0}
        self.saved_grenades = dict(bots._GRENADES)
        bots._GRENADES.clear()
        self.saved_fires = dict(bots._FIRES)
        bots._FIRES.clear()
        bots._PLAYERS[OWNER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        bots._PLAYERS[ENEMY] = {"pos": [0, 0, 3000], "team": 0, "t": time.monotonic(), "hp": 100}
        bots._PLAYERS[MATE] = {"pos": [0, 0, 600], "team": 1, "t": time.monotonic(), "hp": 100}
        self.enemies = lambda a, b: bots._PLAYERS[a]["team"] != bots._PLAYERS[b]["team"]
        self.saved_lf = (login_flow._broadcast, login_flow._push_tcp, login_flow._enemies)
        self.to_all, self.to_owner = [], []
        login_flow._broadcast = self.to_all.extend
        login_flow._push_tcp = lambda p, msgs: self.to_owner.extend(msgs)
        login_flow._enemies = self.enemies

    def tearDown(self):
        drones._OBJ.clear()
        drones._OBJ.update(self.saved_obj)
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved_grenades)
        bots._FIRES.clear()
        bots._FIRES.update(self.saved_fires)
        login_flow._broadcast, login_flow._push_tcp, login_flow._enemies = self.saved_lf
        super().tearDown()

    def throw(self, thrower=ENEMY, weapon=220):
        bots._GRENADES[GRENADE] = {"thrower": thrower, "weapon": weapon, "t": time.monotonic()}

    def test_enemy_frag_shot_down(self):
        self.throw()
        msgs = bots.intercept(laser_hit(), OWNER, self.enemies)
        self.assertEqual([m[:1] for m in msgs], [b"\x97", b"\x99", b"\x8f"])
        obj, hp, by, gun, flag = struct.unpack_from("<I", msgs[0], 1) + struct.unpack_from("<fIHI", msgs[0], 29)
        self.assertEqual((obj, hp, by, gun, flag), (GRENADE, 0.0, OWNER, 9118, 0))
        self.assertEqual(struct.unpack_from("<II", msgs[1], 2), (GRENADE, 1))
        self.assertEqual(msgs[2][-1], 1)                     # gone, no blast
        self.assertEqual(struct.unpack_from("<3f", msgs[2], 5), (100.0, 150.0, 400.0))
        self.assertNotIn(GRENADE, bots._GRENADES)
        self.assertIn(GRENADE, bots._WENT_OFF)               # no fallback blast either

    def test_its_own_report_later_does_nothing(self):
        self.throw()
        bots.intercept(laser_hit(), OWNER, self.enemies)
        boom = b"\x8f" + struct.pack("<IBf3h3H", GRENADE, 0, 0.0, 0, 0, 0, 0, 0, 0)
        self.assertFalse(bots.on_explode(boom, self.to_all.extend))

    def test_teammates_grenade_stays(self):
        self.throw(thrower=MATE)
        self.assertEqual(bots.intercept(laser_hit(), OWNER, self.enemies), [])
        self.assertIn(GRENADE, bots._GRENADES)

    def test_incendiary_in_flight(self):
        bots._FIRES[GRENADE] = {"thrower": ENEMY, "weapon": 236, "t": time.monotonic(), "at": None, "lit": None}
        self.assertEqual(len(bots.intercept(laser_hit(), OWNER, self.enemies)), 3)
        self.assertNotIn(GRENADE, bots._FIRES)

    def test_a_throwing_knife_in_flight(self):
        bots._THROWN[GRENADE] = {"thrower": ENEMY, "weapon": 226, "t": time.monotonic()}
        try:
            self.assertEqual(len(bots.intercept(laser_hit(), OWNER, self.enemies)), 3)
            self.assertNotIn(GRENADE, bots._THROWN)
            bots._THROWN[GRENADE] = {"thrower": ENEMY, "weapon": 226, "t": time.monotonic(), "landed": True}
            self.assertIsNone(bots.intercept(laser_hit(), OWNER, self.enemies))
        finally:
            bots._THROWN.pop(GRENADE, None)

    def test_not_a_grenade(self):
        self.assertIsNone(bots.intercept(laser_hit(), OWNER, self.enemies))

    def test_through_the_drone_message(self):
        self.throw()
        login_flow._flytrap_hit(FakePlayer(OWNER), laser_hit())
        self.assertEqual([m[:1] for m in self.to_all if m[:1] != b"\xad"], [b"\x97", b"\x99", b"\x8f"])
        if bots.extra("rewards"):
            self.assertEqual(self.to_owner[0][:9], b"\xcd" + struct.pack("<IHH", 41, 81, 0))

    def test_a_hacked_flytrap_works_for_its_hacker(self):
        """Oct 30 (a player): a hacked Flytrap downed no grenades. The hacker's
        game runs it and reports its laser hits; the old owner's no longer."""
        drones._OBJ[FLYTRAP_OBJ]["side"] = ENEMY            # the enemy hacked it
        bots._GRENADES[GRENADE] = {"thrower": OWNER, "weapon": 220, "t": time.monotonic()}
        self.assertFalse(login_flow._flytrap_hit(FakePlayer(OWNER), laser_hit()))
        self.assertTrue(login_flow._flytrap_hit(FakePlayer(ENEMY), laser_hit()))
        self.assertNotIn(GRENADE, bots._GRENADES)            # the old owner's grenade, now an enemy's

    def test_someone_elses_flytrap(self):
        self.throw()
        drones._OBJ[FLYTRAP_OBJ]["owner"] = MATE
        self.assertFalse(login_flow._flytrap_hit(FakePlayer(OWNER), laser_hit()))
        self.assertIn(GRENADE, bots._GRENADES)

    def test_other_guns_untouched(self):
        self.throw()
        self.assertFalse(login_flow._flytrap_hit(FakePlayer(OWNER), laser_hit(weapon=9107)))


if __name__ == "__main__":
    unittest.main()
