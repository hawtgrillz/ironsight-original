# SPDX-License-Identifier: AGPL-3.0-only
"""Smoke blinds the bots: smoke grenades and Titan's launch dust (Nov 8, Titan: a bot standing in the rocket's dust sniped them
through it)."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, hazards  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

OBJ = 0x7A11


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._SMOKES)
        bots._SMOKES.clear()
        self.hook = bots._STATE.get("clouds_hook")
        bots._STATE["clouds_hook"] = None
        self.blinds = bots._STATE.get("smoke_blinds")
        bots._STATE["smoke_blinds"] = True

    def tearDown(self):
        bots._SMOKES.clear()
        bots._SMOKES.update(self.saved)
        bots._STATE["clouds_hook"] = self.hook
        bots._STATE["smoke_blinds"] = self.blinds

    def smoke_at(self, pos, popped_at=100.0):
        bots.smoke_thrown(OBJ, now=popped_at - 1.0)
        bots.smoke_contact(OBJ, pos)
        bots.smoke_state(OBJ, 1, now=popped_at)


class Chord(unittest.TestCase):
    def test_through_the_middle(self):
        c = (0.0, 0.0, 500.0, -100.0, 400.0)
        self.assertAlmostEqual(bots._chord((-2000, 150, 0), (2000, 150, 0), c), 1000.0, places=3)

    def test_beside_or_above(self):
        c = (0.0, 0.0, 500.0, -100.0, 400.0)
        self.assertEqual(bots._chord((-2000, 150, 600), (2000, 150, 600), c), 0.0)
        self.assertEqual(bots._chord((-2000, 900, 0), (2000, 900, 0), c), 0.0)

    def test_from_inside(self):
        c = (0.0, 0.0, 500.0, -100.0, 400.0)
        self.assertAlmostEqual(bots._chord((0, 150, 0), (2000, 150, 0), c), 500.0, places=3)
        self.assertAlmostEqual(bots._chord((0, 150, 0), (100, 150, 0), c), 100.0, places=3)


class Grenade(Base):
    def test_blind_once_it_pops_and_till_it_is_done(self):
        bots.smoke_thrown(OBJ, now=99.0)
        bots.smoke_contact(OBJ, (1000.0, 0.0, 0.0))
        a, b = (0.0, 150.0, 0.0), (2000.0, 90.0, 0.0)
        self.assertFalse(bots.smoke_between(a, b, now=99.5))          # not popped yet
        bots.smoke_state(OBJ, 1, now=100.0)
        self.assertTrue(bots.smoke_between(a, b, now=101.6))          # grown
        bots.smoke_state(OBJ, 1, now=115.0)                           # official: 1, then 0 at the end
        self.assertTrue(bots.smoke_between(a, b, now=110.0))
        bots.smoke_state(OBJ, 0, now=115.0)
        self.assertFalse(bots.smoke_between(a, b, now=115.1))

    def test_gone_after_its_time_without_an_end(self):
        self.smoke_at((1000.0, 0.0, 0.0))
        a, b = (0.0, 150.0, 0.0), (2000.0, 90.0, 0.0)
        self.assertTrue(bots.smoke_between(a, b, now=105.0))
        self.assertFalse(bots.smoke_between(a, b, now=100.0 + bots.SMOKE_SECONDS + 0.1))

    def test_a_line_past_it_sees(self):
        self.smoke_at((1000.0, 0.0, 0.0))
        self.assertFalse(bots.smoke_between((0.0, 150.0, 1500.0), (2000.0, 90.0, 1500.0), now=105.0))

    def test_close_together_inside_still_see(self):
        self.smoke_at((0.0, 0.0, 0.0))
        self.assertFalse(bots.smoke_between((0.0, 150.0, 0.0), (100.0, 90.0, 0.0), now=105.0))

    def test_where_it_bounced_through_the_f5(self):
        bots.smoke_thrown(OBJ, now=99.0)
        reg = bots._STATE.setdefault("thrown_by", {})
        reg[OBJ] = (0x401, 0.0)
        self.addCleanup(reg.pop, OBJ, None)
        f5 = b"\xf5" + struct.pack("<I", OBJ) + bytes(8) + struct.pack("<3f", 1000.0, 5.0, -20.0) + bytes(24)
        saved = lf._broadcast
        lf._broadcast = lambda msgs: None
        try:
            self.assertTrue(lf.thrown_contact(f5))
        finally:
            lf._broadcast = saved
        self.assertEqual(bots._SMOKES[OBJ]["at"], (1000.0, 5.0, -20.0))

    def test_the_throw_and_the_states(self):
        """on_throw notes a smoke grenade; the thrower's 99 01 1 pops it."""
        sent = []
        throw = bytearray(64)
        struct.pack_into("<I", throw, 2, 0x401)
        struct.pack_into("<H", throw, 6, bots.SMOKE_GRENADE)
        saved_sees = bots.current_entity
        bots.current_entity = lambda e: e
        try:
            before = set(bots._SMOKES)
            bots.on_throw(bytes(throw), sent.extend)
            new = set(bots._SMOKES) - before
            self.assertEqual(len(new), 1)
            obj = new.pop()
            bots.smoke_contact(obj, (0.0, 0.0, 0.0))
            bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, 1), 0x401, sent.extend)
            self.assertIsNotNone(bots._SMOKES[obj]["pop"])
        finally:
            bots.current_entity = saved_sees


class Sees(Base):
    def setUp(self):
        super().setUp()
        self.los = bots.line_of_sight
        bots.line_of_sight = lambda *a, **k: True
        self.scale = bots.stance_scale
        bots.stance_scale = lambda ent: 1.0

    def tearDown(self):
        bots.line_of_sight = self.los
        bots.stance_scale = self.scale
        super().tearDown()

    def test_a_bot_cannot_see_through_smoke(self):
        import time
        now = time.monotonic()
        bot = {"pos": [0.0, 0.0, 0.0]}
        self.assertTrue(bots._sees(bot, 0x402, [2000.0, 0.0, 0.0], now))
        self.smoke_at((1000.0, 0.0, 0.0), popped_at=now - 5.0)
        bot = {"pos": [0.0, 0.0, 0.0]}
        self.assertFalse(bots._sees(bot, 0x402, [2000.0, 0.0, 0.0], now))

    def test_switched_off(self):
        import time
        now = time.monotonic()
        bots._STATE["smoke_blinds"] = False
        self.smoke_at((1000.0, 0.0, 0.0), popped_at=now - 5.0)
        self.assertTrue(bots._sees({"pos": [0.0, 0.0, 0.0]}, 0x402, [2000.0, 0.0, 0.0], now))


class TitanDust(unittest.TestCase):
    def setUp(self):
        self.saved = {k: (dict(v) if isinstance(v, dict) else v) for k, v in hazards._S.items()}

    def tearDown(self):
        hazards._S.clear()
        hazards._S.update(self.saved)

    def test_the_launch_dust_over_the_pit(self):
        hazards.reset(1001)
        name = b"main_death_on"
        hazards.on_sent(1001, [b"\x98" + bytes([len(name)]) + name + bytes(30)], now=50.0)
        cl = hazards.clouds(1001, now=53.0)
        self.assertEqual(len(cl), 1)
        cx, cz, r, lo, hi = cl[0]
        # a line across the pit at head height is blind, 3 s after the launch
        self.assertGreater(bots._chord((cx - 2000, 0.0, cz), (cx + 2000, -20.0, cz), cl[0]), 1000.0)
        self.assertEqual(hazards.clouds(1001, now=60.5), [])          # settled after 10 s
        self.assertEqual(hazards.clouds(1006, now=53.0), [])          # another map: none

    def test_through_the_hook(self):
        hazards.reset(1001)
        name = b"main_death_on"
        hazards.on_sent(1001, [b"\x98" + bytes([len(name)]) + name + bytes(30)], now=50.0)
        saved_map, saved_ms = lf.current_map, lf.match_settings
        lf.current_map = lambda: 1001
        lf.match_settings = lambda: {}
        try:
            self.assertEqual(len(lf._clouds_now(55.0)), 1)
        finally:
            lf.current_map, lf.match_settings = saved_map, saved_ms


if __name__ == "__main__":
    unittest.main()
