# SPDX-License-Identifier: AGPL-3.0-only
"""Grenade blast damage to bots (Oct 22): the official server sent Attack bf
to everyone in the blast; before this player's grenade never hurt a bot."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

PLAYER = 0x4B1
FRAG = 220


def throw(weapon=FRAG, pos=(0.0, 150.0, 0.0), direction=(0.0, 0.0, 1.0), fuse=2000):
    body = struct.pack("<3f", *pos) + bytes(12) + struct.pack("<3f", *direction) + bytes(16)
    return b"\x9b\x00" + struct.pack("<IH", PLAYER, weapon) + body + struct.pack("<I", fuse)


def client_8f(obj, pos):
    return b"\x8f" + struct.pack("<IBf3h3H", obj, 0, 0.0, *pos, 0, 0, 0)


class Grenades(BotCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved_grenades = dict(bots._GRENADES)
        bots._GRENADES.clear()
        bots._FIRES.clear()
        bots.set_nav(None)
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        self.near = make_bot(0x2001, 0, (0, 0, 600))          # enemy, 2 m from the blast
        self.far = make_bot(0x2002, 0, (0, 0, 1300))          # enemy, 9 m away
        self.mate = make_bot(0x2003, 1, (100, 0, 400))        # same team as the player
        bots._STATE["bots"] = {0x2001: self.near, 0x2002: self.far, 0x2003: self.mate}
        self.timers = list(bots._STATE["timers"])

    def tearDown(self):
        bots._FIRES.clear()
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved_grenades)
        bots._STATE["timers"][:] = self.timers
        super().tearDown()

    def thrown_object(self):
        bots.on_throw(throw(), self.sent.extend)
        self.assertEqual(len(bots._GRENADES), 1)
        return next(iter(bots._GRENADES))

    def test_remote_bomb_waits_for_the_detonator(self):
        """Oct 24 (a player): remote bombs went off on a 10 s timer of ours and
        the detonator then did nothing. Official: no timer; the thrower's 8f
        sets it off and everyone gets 99 01 <bomb> 1 and 8f <bomb> <where>."""
        timers = len(bots._STATE["timers"])
        bots.on_throw(throw(weapon=223, fuse=360000), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        self.assertTrue(bots.is_placed(obj))
        self.assertEqual(len(bots._STATE["timers"]), timers + 1)     # only its expiry
        self.assertEqual([m[0] for m in self.sent], [0x9B])            # no flight
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        self.sent.clear()
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        self.assertEqual(self.sent[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        self.assertEqual(self.sent[1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertLess(self.near["hp"], 0.1)
        self.assertFalse(bots.is_placed(obj))

    def test_the_shown_blast_carries_the_official_10(self):
        """Oct 27, the owner's report. The official 8f of a
        grenade ends f32 10.0, u8 0 (a drone shell's: 0.0)."""
        bots.on_throw(throw(weapon=228), self.sent.extend)
        obj = max(bots._GRENADES)
        self.sent.clear()
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        boom = next(m for m in self.sent if m[0] == 0x8F)
        self.assertEqual(struct.unpack_from("<fB", boom, 29), (10.0, 0))

    def test_blast_hurts_enemies_in_range_only(self):
        obj = self.thrown_object()
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]          # the thrower ran off (own blast: test_pvp)
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        self.assertLess(self.near["hp"], 0.1)                  # 150 damage up close: dead
        self.assertEqual(self.far["hp"], 100.0)
        self.assertEqual(self.mate["hp"], 100.0)
        attacks = [m for m in self.sent if m[0] == 0xBF]
        self.assertEqual(len(attacks), 1)
        a = attacks[0]
        self.assertEqual(len(a), 70)
        target, part, _hp, _x, thrower = struct.unpack_from("<IBfII", a, 1)
        weapon, _dist, flags = struct.unpack_from("<HfI", a, 18)
        self.assertEqual((target, part, thrower, weapon, flags), (0x2001, 2, PLAYER, FRAG, 8))
        self.assertEqual(a[-6:-4], b"\x03\x07")
        self.assertEqual(struct.unpack_from("<I", a, 66)[0], obj)
        kills = [m for m in self.sent if m[0] == 0xAE]
        self.assertTrue(kills)
        self.assertEqual(struct.unpack_from("<IIH", kills[0], 2), (PLAYER, 0x2001, FRAG))

    def test_edge_of_the_blast(self):
        obj = self.thrown_object()
        bots.explode_at(obj, (0, 0, 150), self.sent.extend)    # near bot 4.5 m away
        self.assertGreater(self.near["hp"], 0)
        self.assertLess(self.near["hp"], 67)                   # 33..150 damage

    def test_damage_curve(self):
        self.assertEqual(bots.explosive_damage(FRAG, 100), 150)
        self.assertAlmostEqual(bots.explosive_damage(FRAG, 500), 33)
        self.assertEqual(bots.explosive_damage(FRAG, 501), 33)    # official: 33 out to 7.5 m
        self.assertEqual(bots.explosive_damage(FRAG, 749), 33)
        self.assertEqual(bots.explosive_damage(FRAG, 751), 0)
        self.assertEqual(bots.explosive_damage(1, 0), 0)      # not an explosive

    def test_official_blast_radius(self):
        """Oct 26, all 1,138 replays: damage_sub holds out to max_range."""
        self.assertEqual(bots.explosive_damage(193, 590), 20)      # M320 20 out to 6 m
        self.assertEqual(bots.explosive_damage(193, 610), 0)
        self.assertEqual(bots.explosive_damage(9115, 240), 20)     # drone Minigun out to 2.5 m
        self.assertEqual(bots.explosive_damage(224, 690), 33)      # S-mine out to 7 m
        self.assertEqual(bots.explosive_damage(228, 500), 10)      # flash 10 up to 6 m
        self.assertAlmostEqual(bots.explosive_damage(228, 700), 7.5)
        self.assertEqual(bots.explosive_damage(228, 801), 0)
        self.assertEqual(bots.explosive_damage(229, 300), 10)      # stun
        self.assertEqual(bots.explosive_damage(230, 100), 0)       # smoke: none
        self.assertEqual(bots.explosive_damage(9110, 700), 90)     # Striker drone out to 8 m

    def test_flash_hurts(self):
        bots.on_throw(throw(weapon=228, fuse=1700), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        self.assertEqual(self.near["hp"], 90.0)
        a = [m for m in self.sent if m[0] == 0xBF]
        self.assertEqual(a[0][-6:-4], b"\x03\x0b")             # flash

    def test_emp_round_goes_off_where_it_hits(self):
        """Oct 26, a player's report. Official: the shooter's 8f at the
        hit, then the blast to everyone and Attack bf kind 0x08, 1-3 HP."""
        bots.on_throw(throw(weapon=205, fuse=10000), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        self.sent.clear()
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 600)), self.sent.extend))
        self.assertEqual(self.sent[0][:6], b"\x99\x01" + struct.pack("<I", obj))   # shown at once
        self.assertEqual(self.sent[1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertEqual(self.near["hp"], 97.0)                # 3 up close
        a = [m for m in self.sent if m[0] == 0xBF]
        self.assertEqual(a[0][-6:-4], b"\x03\x08")             # EMP
        # its 10 s fuse no longer sets off a second, late blast
        self.sent.clear()
        for due, fn in [t for t in bots._STATE["timers"] if t not in self.timers]:
            fn()
        self.assertFalse([m for m in self.sent if m[:2] == b"\x99\x01"])

    def test_m320_round_goes_off_where_it_hits(self):
        bots.on_throw(throw(weapon=193, fuse=10000), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        self.sent.clear()
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 600)), self.sent.extend))
        self.assertEqual(self.sent[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        self.assertLess(self.near["hp"], 20)

    def test_a_frag_still_shows_on_its_fuse(self):
        obj = self.thrown_object()
        self.sent.clear()
        for due, fn in [t for t in bots._STATE["timers"] if t not in self.timers]:
            fn()
        self.assertTrue([m for m in self.sent if m[:6] == b"\x99\x01" + struct.pack("<I", obj)])

    def test_no_simulated_flight_once_the_thrower_reports_it(self):
        obj = self.thrown_object()
        self.sent.clear()
        bots.note_reported(obj)
        for due, fn in sorted([t for t in bots._STATE["timers"] if t not in self.timers], key=lambda t: t[0]):
            fn()
        self.assertFalse([m for m in self.sent if m[:2] == b"\xce\x10"])

    def test_simulated_flight_without_reports(self):
        obj = self.thrown_object()
        self.sent.clear()
        for due, fn in sorted([t for t in bots._STATE["timers"] if t not in self.timers], key=lambda t: t[0]):
            fn()
        self.assertTrue([m for m in self.sent if m[:2] == b"\xce\x10" and struct.unpack_from("<I", m, 2)[0] == obj])

    def test_fist_and_microgun(self):
        self.assertEqual(bots.gun_damage(0, 2, 50), 5)             # official: 5 a punch
        self.assertEqual(bots.gun_damage(9101, 2, 100), 25)
        self.assertAlmostEqual(bots.gun_damage(9101, 2, 1000), 21.25)
        self.assertAlmostEqual(bots.gun_damage(9101, 0, 1000), 29.75)

    def test_tear_gas_and_fire_curves(self):
        """Official (Oct 26 replays): tear gas 5 up to 4 m, 3 at 6 m and out
        to 8 m; incendiary 12 up to 2 m, 8 at 3 m and out to 4 m."""
        self.assertEqual(bots.explosive_damage(216, 300), 5)
        self.assertAlmostEqual(bots.explosive_damage(216, 500), 4)
        self.assertEqual(bots.explosive_damage(216, 790), 3)
        self.assertEqual(bots.explosive_damage(216, 801), 0)
        self.assertEqual(bots.explosive_damage(236, 150), 12)
        self.assertAlmostEqual(bots.explosive_damage(236, 250), 10)
        self.assertEqual(bots.explosive_damage(236, 390), 8)
        self.assertEqual(bots.explosive_damage(236, 401), 0)

    def test_tear_gas_hurts_once(self):
        bots.on_throw(throw(weapon=216, fuse=1700), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        self.assertEqual(self.near["hp"], 95.0)
        self.assertEqual(self.far["hp"], 100.0 - 0)            # 9 m: out of the gas
        a = [m for m in self.sent if m[0] == 0xBF]
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0][-6:-4], b"\x03\x0a")             # gas
        self.assertEqual(bots.explode_at(obj, (0, 0, 400), self.sent.extend), 0)

    def test_incendiary_burns_where_it_caught(self):
        """Official: from the thrower's 99 01 <obj> 1 (with the spot) the
        fire hurts everyone within 4 m every ~270 ms for 7 s, then 99 01
        <obj> 1 and 8f <obj> <spot> put it out; the thrower's 8f at its
        fuse isn't passed on. Ours did no fire damage at all."""
        bots.on_throw(throw(weapon=236, fuse=7000), self.sent.extend)
        self.assertEqual(bots._GRENADES, {})
        obj = next(iter(bots._FIRES))
        bots._PLAYERS[PLAYER]["pos"] = [0, 0, -2000]
        caught = b"\x99\x01" + struct.pack("<IIf3h3H", obj, 1, 0.0, 0, 0, 400, 0, 0, 0)
        self.sent.clear()
        self.assertTrue(bots.thrown_object_state(caught, None, self.sent.extend))
        self.assertEqual(self.sent[0][:10], caught[:10])         # passed on
        self.assertEqual(bots._FIRES[obj]["at"], (0.0, 0.0, 400.0))
        for _ in range(3):
            bots._fire_tick(obj, self.sent.extend)
        self.assertEqual(self.near["hp"], 64.0)                  # 3 x 12 at 2 m
        self.assertEqual(self.far["hp"], 100.0)
        self.assertEqual(self.mate["hp"], 100.0)
        a = [m for m in self.sent if m[0] == 0xBF]
        self.assertEqual(len(a), 3)
        self.assertEqual(a[0][-6:-4], b"\x03\x0d")             # fire
        self.assertEqual(struct.unpack_from("<H", a[0], 18)[0], 236)
        self.sent.clear()
        self.assertTrue(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))
        self.assertEqual(self.sent, [])                          # its fuse: not passed on
        bots._fire_out(obj, self.sent.extend)
        self.assertEqual(self.sent[0][:10], b"\x99\x01" + struct.pack("<II", obj, 1))
        self.assertEqual(self.sent[1][:17], b"\x8f" + struct.pack("<I3f", obj, 0.0, 0.0, 400.0))
        self.assertNotIn(obj, bots._FIRES)
        bots._fire_tick(obj, self.sent.extend)
        self.assertEqual(self.near["hp"], 64.0)

    def test_incendiary_lights_without_the_report(self):
        bots.on_throw(throw(weapon=236, fuse=7000), self.sent.extend)
        obj = next(iter(bots._FIRES))
        due = [(t, fn) for t, fn in bots._STATE["timers"] if t > time.monotonic() + 4.0]
        self.assertTrue(due)
        for _t, fn in due:
            fn()
        self.assertIsNotNone(bots._FIRES[obj]["lit"])

    def test_only_once(self):
        obj = self.thrown_object()
        bots.explode_at(obj, (0, 0, 400), self.sent.extend)
        self.assertEqual(bots.explode_at(obj, (0, 0, 400), self.sent.extend), 0)
        self.assertFalse(bots.on_explode(client_8f(obj, (0, 0, 400)), self.sent.extend))

    def test_fallback_without_the_report(self):
        obj = self.thrown_object()
        due = sorted(t for t, _fn in bots._STATE["timers"] if t > time.monotonic() + 2.0)
        self.assertTrue(due)
        for _t, fn in [x for x in bots._STATE["timers"]]:
            fn()
        self.assertNotIn(obj, bots._GRENADES)

    def test_smoke_and_flash_are_not_tracked(self):
        bots.on_throw(throw(weapon=1), self.sent.extend)
        self.assertEqual(bots._GRENADES, {})

    def test_other_objects_go_to_the_drone_code(self):
        self.assertFalse(bots.on_explode(client_8f(0x7777, (0, 0, 0)), self.sent.extend))


    def test_bring_puts_an_enemy_in_front(self):
        bots.on_throw(throw(direction=(1.0, 0.0, 0.0)), self.sent.extend)
        self.assertTrue(bots.debug_bring(PLAYER))
        self.assertEqual([round(v) for v in self.near["pos"]], [400, 0, 0])
        self.assertEqual(self.mate["pos"], [100, 0, 400])

    def test_bring_uses_where_the_player_looks(self):
        bots._PLAYERS[PLAYER]["yaw"] = 0xC000                  # facing +x (player yaw)
        self.assertTrue(bots.debug_bring(PLAYER, 900))
        self.assertEqual([round(v) for v in self.near["pos"]], [900, 0, 0])
        self.assertGreater(self.near["hold_until"], time.monotonic())

if __name__ == "__main__":
    unittest.main()


class ThrownStates(Grenades):
    """The thrower's 99 01 states for a smoke / incendiary / bolt go to
    everyone (official: smoke 4 865 times, incendiary 3 1,255 ...)."""

    def setUp(self):
        super().setUp()
        renamed = bots._RENAMED.pop(PLAYER, None)        # another test's respawn
        if renamed is not None:
            self.addCleanup(bots._RENAMED.__setitem__, PLAYER, renamed)

    def test_smoke_states_go_to_everyone(self):
        bots.on_throw(throw(weapon=230), self.sent.extend)
        obj = struct.unpack_from("<I", [m for m in self.sent if m[:1] == b"\x9b"][-1], 3)[0]
        self.sent.clear()
        self.assertTrue(bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, 4), PLAYER, self.sent.extend))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(struct.unpack_from("<III", self.sent[0], 2), (obj, 4, 0))
        self.assertEqual(len(self.sent[0]), 18)
        self.sent.clear()
        long = b"\x99\x01" + struct.pack("<II", obj, 3) + bytes(range(16))
        bots.thrown_object_state(long, PLAYER, self.sent.extend)
        self.assertEqual(len(self.sent[0]), 38)
        self.assertEqual(self.sent[0][18:], bytes(4) + bytes(range(16)))
        self.sent.clear()
        bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, 1), PLAYER, self.sent.extend)
        self.assertEqual(len(self.sent), 1)                  # the smoke's pop: to everyone (official)
        self.sent.clear()
        bots.on_throw(throw(weapon=220), self.sent.extend)  # a frag's 1: our blast sends it
        frag = next(iter(bots._GRENADES))
        self.sent.clear()
        bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", frag, 1), PLAYER, self.sent.extend)
        self.assertEqual(self.sent, [])
        bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, 4), 0x4B2, self.sent.extend)
        self.assertEqual(self.sent, [])                      # not the thrower
        self.assertFalse(bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", 0x99999, 4), PLAYER, self.sent.extend))
