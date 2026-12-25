# SPDX-License-Identifier: AGPL-3.0-only
"""Drones in a fight (Oct 23, the owner: attack drones don't hurt, some drones
can't be called, others can't see or shoot a drone).

Official flows (746 replays):
- CallDrone a1 ends with the owner's player id; ours sent 0.
- A drone's movement goes to everyone in CE (888,000 entries), the owner
  included; ours put it in a C7, which no game moved it from.
- C 97: a player hit an enemy drone; S 97 tells everyone its HP left; at 0
  it is destroyed (99 01 <drone> 1, 8f <drone> ...).
- C 96: a drone fires a shell; S 9b announces it; the owner's game reports
  where it went off (8f) and it hurts like a grenade (Hellbird 9115).
- Self-destructing drones (blade, firefly, crawler, bomber) blow up on their
  owner's 8f 03, with the drone's gun.
- A drone's gun hits report the drone as the attacker (Hydra 9119); the
  owner gets the kill, the drone is the second killer.
"""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

drones = lf.drones
OWNER = 0x4B1
OWNER_PID = 0x6184D
A2_BODY = bytes.fromhex("022fb244b3fd8bc21ca158456ebca4c0d7cb04c300000000a8163b3fb3c3b7bd1f392dbf00")


def called(drone, owner=OWNER):
    """A drone of `owner`, reserved and called; returns its object id."""
    drones.join(owner, [(drone, 1, 0x0C000001), None, None], now=0.0)
    drones.fill(owner)
    _all, mine = drones.reserve(owner, 0, 0, now=1.0)
    obj = struct.unpack_from("<I", mine[0], 6)[0]
    to_all, _mine = drones.call(owner, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=1.0,
                                player_id=OWNER_PID)
    return obj, next(m for m in to_all if m[:1] == b"\xa1")


def kills(msgs):
    return [struct.unpack_from("<IIH", m, 2) + struct.unpack_from("<II", m, 20) for m in msgs if m[0] == 0xAE]


class Calls(unittest.TestCase):
    def setUp(self):
        drones.reset()

    def test_a1_names_the_owner(self):
        _obj, a1 = called(35)
        self.assertEqual(struct.unpack_from("<fI", a1, len(a1) - 8), (800.0, OWNER_PID))

    def test_announced_from_an_0a_entry(self):
        obj, _a1 = called(35)
        entry = b"\x0a" + struct.pack("<I", obj) + bytes.fromhex("104486000052952c3f") + bytes(range(12)) + bytes(4 + 12)
        b1 = drones.note_state(OWNER, b"\x84\x01" + entry)
        self.assertEqual(len(b1), 1)
        self.assertEqual(b1[0][18:30], bytes(range(12)))

    def test_drone_state_goes_out_as_an_object(self):
        obj, _a1 = called(35)
        own = b"\x02" + struct.pack("<I", OWNER) + bytes(25)
        drone = b"\x0a" + struct.pack("<I", obj) + bytes(range(25)) + bytes(12)
        chars, objs = lf.split_states(b"\x84\x07" + own + drone, 0x30)
        self.assertEqual([e for e, _x in chars], [OWNER])
        self.assertEqual(objs, [b"\x0a" + struct.pack("<I", obj) + b"\x30" + bytes(range(25)) + bytes(12)])


class ShootingDrones(unittest.TestCase):
    def setUp(self):
        drones.reset()
        self.obj, _a1 = called(3)                       # UAV recon, 300 HP

    def c97(self, shooter, weapon=1, dist=500.0):
        return (b"\x97" + struct.pack("<IIH", shooter, self.obj, weapon)
                + struct.pack("<3f", 10.0, 20.0, 30.0) + struct.pack("<3f", 0.0, 0.0, 1.0)
                + bytes(12) + struct.pack("<f", dist) + bytes(13))

    def test_hits_take_hp_and_tell_everyone(self):
        out = drones.shot(self.c97(0x777), lambda w, d: 33.0)
        self.assertEqual(len(out), 1)
        m = out[0]
        self.assertEqual(len(m), 43)
        obj, x, y, z = struct.unpack_from("<I3f", m, 1)
        hp, shooter, weapon, flags = struct.unpack_from("<fIHI", m, 29)
        self.assertEqual((obj, (x, y, z), hp, shooter, weapon, flags), (self.obj, (10.0, 20.0, 30.0), 267.0, 0x777, 1, 0))

    def test_shot_down_at_zero(self):
        for _ in range(9):
            out = drones.shot(self.c97(0x777), lambda w, d: 33.0)
        self.assertEqual(struct.unpack_from("<f", out[0], 29)[0], 3.0)
        out = drones.shot(self.c97(0x777), lambda w, d: 33.0)
        self.assertEqual([m[0] for m in out], [0x97, 0x99, 0x8F])
        self.assertEqual(struct.unpack_from("<f", out[0], 29)[0], 0.0)
        self.assertEqual(struct.unpack_from("<II", out[1], 2), (self.obj, 1))
        self.assertEqual(drones.shot(self.c97(0x777), lambda w, d: 33.0), [])     # already down

    def test_goes_down_where_it_flies(self):
        """The 8f puts the UAV where its owner's game last had it (official:
        the drone's own place, y 4000 for a UAV), not at the shot's "from"
        point, the shooter's gun (Oct 24: a shot-down UAV
        dropped under the player and blew up there)."""
        entry = b"\x02" + struct.pack("<I", self.obj) + bytes(9) + struct.pack("<3h3h", 6356, 4000, 3945, 0, 5800, 0) + bytes(4)
        self.assertEqual(drones.note_state(OWNER, b"\x84\x01" + entry, now=1.1), [])   # waits for the d1
        entry = b"\x02" + struct.pack("<I", self.obj) + bytes(9) + struct.pack("<3h3h", 6400, 4000, 3900, 0, 5800, 0) + bytes(4)
        drones.note_state(OWNER, b"\x84\x01" + entry)
        out = drones.shot(self.c97(0x777), lambda w, d: 1000.0)
        self.assertEqual([m[0] for m in out], [0x97, 0x99, 0x8F])
        x, y, z, p, yaw, r, f = struct.unpack_from("<3f3ff", out[2], 5)
        self.assertEqual((x, y, z), (6400.0, 4000.0, 3900.0))
        self.assertAlmostEqual(yaw, 31.86, 2)
        self.assertEqual((p, r, f, out[2][33]), (0.0, 0.0, 0.0, 0))
        self.assertEqual(struct.unpack_from("<3f", out[0], 5), (10.0, 20.0, 30.0))   # the 97 keeps the shot's point

    def test_own_drone_is_not_hurt(self):
        self.assertEqual(drones.shot(self.c97(OWNER), lambda w, d: 33.0), [])

    def test_untrusted_reports(self):
        nan = (b"\x97" + struct.pack("<IIH", 0x777, self.obj, 1) + struct.pack("<3f", 10.0, 20.0, 30.0)
               + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(12) + struct.pack("<f", float("nan")) + bytes(13))
        self.assertEqual(drones.shot(nan, lambda w, d: d), [])
        self.assertEqual(drones.shot(self.c97(0x777), lambda w, d: float("nan"), sender=0x777)[0][29:33],
                         struct.pack("<f", 300.0))                                # NaN damage counts as none
        self.assertEqual(drones.shot(self.c97(0x777), lambda w, d: 33.0, sender=0x888), [])   # not the shooter
        self.assertEqual(drones.shot(self.c97(0x777), lambda w, d: 33.0, sender=0x777,
                                     enemies=lambda a, b: False), [])            # a teammate's drone

    def test_damage_uses_the_gun(self):
        self.assertEqual(lf._drone_hit_damage(1, 500.0), bots.gun_damage(1, drones.DRONE_HIT_PART, 500.0))
        self.assertEqual(lf._drone_hit_damage(9119, 500.0), 15.0)

    def test_a_knife_takes_500_off_any_drone(self):
        # official: a LaWS (800) in two stabs, a Gorgon (1200) in three, a Spy in one
        for knife in (197, 204, 208, 215, 218, 241):
            self.assertEqual(lf._drone_hit_damage(knife, 100.0), 500.0)
        self.assertNotEqual(lf._drone_hit_damage(0, 100.0), 500.0)     # no weapon
        self.assertNotEqual(lf._drone_hit_damage(1, 100.0), 500.0)     # a gun


class DroneDamage(BotCase):
    def setUp(self):
        super().setUp()
        drones.reset()
        self.sent = []
        self.saved_grenades = dict(bots._GRENADES)
        bots._GRENADES.clear()
        bots.set_nav(None)
        bots._PLAYERS[OWNER] = {"pos": [0, 0, -3000], "team": 1, "t": time.monotonic(), "hp": 100}
        self.enemy = make_bot(0x2001, 0, (0, 0, 600))
        self.mate = make_bot(0x2003, 1, (50, 0, 600))
        bots._STATE["bots"] = {0x2001: self.enemy, 0x2003: self.mate}

    def tearDown(self):
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved_grenades)
        super().tearDown()

    def test_hellbird_shells(self):
        obj, _a1 = called(11)
        c96 = (b"\x96" + struct.pack("<IH", obj, 9115) + struct.pack("<3f", 0.0, 2000.0, 0.0)
               + struct.pack("<3f", 0.0, 0.0, 600.0) + struct.pack("<3f", 0.0, -1.0, 0.0) + bytes(16)
               + struct.pack("<I", 5000))
        owner, weapon, drone, shell, msg = drones.shell(c96, bots.new_object)
        self.assertEqual((owner, weapon, drone), (OWNER, 9115, obj))
        self.assertEqual(len(msg), 70)
        self.assertEqual(msg[:3], b"\x9b" + struct.pack("<H", 9115))
        self.assertEqual(msg[7:59], c96[7:59])
        self.assertEqual(msg[59:], b"\x01" + struct.pack("<II", 5000, obj) + b"\x00\x00")
        bots.drone_shell(owner, weapon, drone, shell)
        land = b"\x8f" + struct.pack("<IBf3h3H", shell, 0, 0.0, 0, 0, 600, 0, 0, 0)
        self.assertTrue(bots.on_explode(land, self.sent.extend))
        self.assertEqual(self.enemy["hp"], 50.0)          # 9115: 50 up close
        self.assertEqual(self.mate["hp"], 100.0)
        self.assertEqual(self.sent[0][:2], b"\x99\x01")
        self.assertEqual(self.sent[1][:5], b"\x8f" + struct.pack("<I", shell))
        _o, _w, _d, shell2, _m = drones.shell(c96, bots.new_object)
        bots.drone_shell(owner, weapon, drone, shell2)
        bots.on_explode(b"\x8f" + struct.pack("<IBf3h3H", shell2, 0, 0.0, 0, 0, 600, 0, 0, 0), self.sent.extend)
        k = kills(self.sent)
        self.assertEqual(k[0][:3], (OWNER, 0x2001, 9115))
        self.assertEqual(k[0][3], obj)                     # the drone, second killer

    def test_shell_after_the_owner_respawned(self):
        obj, _a1 = called(11)
        c96 = (b"\x96" + struct.pack("<IH", obj, 9115) + bytes(48) + bytes(4) + struct.pack("<I", 5000))
        self.assertIsNone(drones.shell(c96, bots.new_object, sender=0x999))      # not the owner
        self.assertIsNone(drones.shell(b"\x96" + struct.pack("<IH", obj, 9102) + bytes(56), bots.new_object))
        owner, weapon, drone, shell, _msg = drones.shell(c96, bots.new_object, sender=OWNER)
        bots.drone_shell(owner, weapon, drone, shell)
        new = OWNER + 0x10                                   # respawned: a new entity
        drones.rekey(OWNER, new)
        bots._PLAYERS[new] = bots._PLAYERS.pop(OWNER)
        self.mate["pos"] = [0, 0, 600]
        land = b"\x8f" + struct.pack("<IBf3h3H", shell, 0, 0.0, 0, 0, 600, 0, 0, 0)
        self.assertTrue(bots.on_explode(land, self.sent.extend))
        self.assertFalse(bots.on_explode(land, self.sent.extend))           # once
        self.assertEqual(self.mate["hp"], 100.0)            # still the owner's team
        self.assertEqual(self.enemy["hp"], 50.0)
        attack = next(m for m in self.sent if m[0] == 0xBF)
        self.assertEqual(struct.unpack_from("<I", attack, 14)[0], new)

    def test_blade_blows_up(self):
        obj, _a1 = called(8)
        c8f = (b"\x8f" + struct.pack("<IB", obj, 3) + bytes(4) + struct.pack("<IIII", 8, 0x44, 6, 0x448)
               + bytes(2) + struct.pack("<f", 0.0) + struct.pack("<3f", 0.0, 0.0, 600.0) + struct.pack("<3f", 0.0, 0.0, 1.0))
        self.assertEqual(len(c8f), 56)
        owner, gun, drone, at, msgs = drones.blow_up(c8f)
        self.assertEqual((owner, gun, drone, at), (OWNER, 9111, obj, (0.0, 0.0, 600.0)))
        self.assertEqual(msgs[1], b"\x8f" + struct.pack("<I3f3ffB", obj, 0.0, 0.0, 600.0, 0.0, 0.0, 1.0, 10.0, 0))
        bots.drone_blast(owner, gun, drone, at, self.sent.extend)
        self.assertLessEqual(self.enemy["hp"], 0)          # 175 up close
        k = kills(self.sent)
        self.assertEqual(k[0][:3], (OWNER, 0x2001, 9111))
        self.assertEqual(k[0][4], obj)                     # the drone as the kill's object
        self.assertIsNone(drones.blow_up(c8f))             # once

    def test_crawler_reported_gone_by_its_target_still_blows_up(self):
        """Oct 25 (a player): the Crawler drove up to its target;
        the target's game reported it gone (8f 03, 0x0b) 40 ms before the
        owner's report of the blast. The first took the drone away and the
        blast hurt no one."""
        obj, _a1 = called(20)
        report = (b"\x8f" + struct.pack("<IB", obj, 3) + bytes(4) + struct.pack("<IIII", 0x10, 0x44, 0x0B, 0x448)
                  + bytes(6) + struct.pack("<3f", 0.0, 0.0, 600.0) + struct.pack("<3f", 0.02, -8.99, -0.06))
        self.assertEqual(len(report), 56)
        self.assertIsNone(drones.blow_up(report, sender=0x2001))              # not theirs
        self.assertEqual(drones.object_activate(report, 0x2001), [])          # nor its end
        self.assertTrue(drones.is_drone_object(obj))
        owner, gun, drone, at, msgs = drones.blow_up(report, sender=OWNER)
        self.assertEqual((owner, drone, at), (OWNER, obj, (0.0, 0.0, 600.0)))
        bots.drone_blast(owner, gun, drone, at, self.sent.extend)
        self.assertLess(self.enemy["hp"], 100.0)
        # the owner's own report still ends a drone
        obj2, _a1 = called(3)
        self.assertTrue(drones.object_activate(b"\x8f" + struct.pack("<IB", obj2, 3) + bytes(30), OWNER))

    def test_blade_only_from_its_owner_and_a_real_spot(self):
        obj, _a1 = called(8)
        head = b"\x8f" + struct.pack("<IB", obj, 3) + bytes(4) + struct.pack("<IIII", 8, 0x44, 6, 0x448) + bytes(6)
        self.assertIsNone(drones.blow_up(head + struct.pack("<3f", 0.0, float("inf"), 600.0) + bytes(12)))
        good = head + struct.pack("<3f", 0.0, 0.0, 600.0) + bytes(12)
        self.assertIsNone(drones.blow_up(good, sender=0x999))
        self.assertIsNotNone(drones.blow_up(good, sender=OWNER))

    def test_striker_missiles(self):
        obj, _a1 = called(6)
        c9b = (b"\x9b\x00" + struct.pack("<IH", obj, 9114) + struct.pack("<3f", 0.0, 5000.0, 600.0)
               + bytes(12) + struct.pack("<3f", 0.0, -1.0, 0.0) + bytes(16) + struct.pack("<I", 3000))
        timers = len(bots._STATE["timers"])
        bots.on_throw(c9b, self.sent.extend)
        bots.on_throw(c9b, self.sent.extend)
        # no fuse or flight timers (the owner's game reports the impact),
        # only each missile's expiry
        self.assertEqual(len(bots._STATE["timers"]), timers + 2)
        a, b = [m for m in self.sent if m[0] == 0x9B]
        self.assertEqual((a[-6:-2], a[-2:], b[-2:]), (struct.pack("<I", obj), b"\x00\x00", b"\x01\x00"))
        missile = struct.unpack_from("<I", a, 3)[0]
        self.assertEqual(bots._GRENADES[missile]["thrower"], OWNER)
        bots.on_explode(b"\x8f" + struct.pack("<IBf3h3H", missile, 0, 0.0, 0, 0, 600, 0, 0, 0), self.sent.extend)
        k = kills(self.sent)
        self.assertEqual(k[0][:3], (OWNER, 0x2001, 9110))      # on the Striker's gun, as official (293 of 293)
        self.assertEqual(k[0][3], obj)

    def test_someone_elses_drone_hits_nothing(self):
        obj, _a1 = called(35)
        hit = (b"\x90" + struct.pack("<IIH", 0x2001, obj, 9119) + bytes(38) + struct.pack("<f", 500.0) + bytes(20))
        self.assertTrue(bots.on_hit(hit, self.sent.extend, sender=0x999))
        self.assertEqual(self.enemy["hp"], 100.0)

    def test_laws_on_a_mode_npc(self):
        # Nov 20, a player (Takeover): the LaWS hit the Metal Reaper for next to nothing (gun 9107 "damage" 1.0)
        obj, _a1 = called(15)
        self.enemy.update(npc="npc_takeover_metalreaper", hp=3000.0, max_hp=3000.0)
        hit = (b"\x90" + struct.pack("<IIH", 0x2001, obj, 9107) + bytes(38) + struct.pack("<f", 500.0) + bytes(20))
        saved = bots._STATE.get("laws_npc_damage")
        self.addCleanup(bots._STATE.__setitem__, "laws_npc_damage", saved)
        bots._STATE["laws_npc_damage"] = 0.0
        bots.on_hit(hit, self.sent.extend)
        self.assertGreater(self.enemy["hp"], 2990.0)                     # off: as before
        bots._STATE["laws_npc_damage"] = 100.0
        hp = self.enemy["hp"]
        bots.on_hit(hit, self.sent.extend)
        self.assertAlmostEqual(self.enemy["hp"], hp - 100.0)
        self.mate.update(npc=None)
        self.enemy["npc"] = None                                          # a plain bot: not this rule
        hp = self.enemy["hp"]
        bots.on_hit(hit, self.sent.extend)
        self.assertGreater(self.enemy["hp"], hp - 50.0)

    def test_hydra_gun_hits(self):
        obj, _a1 = called(35)
        hit = (b"\x90" + struct.pack("<IIH", 0x2001, obj, 9119) + bytes(38) + struct.pack("<f", 500.0) + bytes(20))
        for _ in range(7):
            bots.on_hit(hit, self.sent.extend)
        self.assertEqual(self.enemy["hp"], 100.0 - 7 * bots.gun_damage(9119, bots.hit_part(hit), 500.0))
        attack = next(m for m in self.sent if m[0] == 0xBF)
        self.assertEqual(struct.unpack_from("<I", attack, 14)[0], OWNER)   # the owner hurt them
        for _ in range(3):
            bots.on_hit(hit, self.sent.extend)
        k = kills(self.sent)
        self.assertEqual(k[0][:3], (OWNER, 0x2001, 9119))
        self.assertEqual(k[0][3], obj)


class Relay(unittest.TestCase):
    def test_hit_on_a_drone_is_not_passed_on_raw(self):
        class P:
            entity = OWNER
            launch_id = b"x" * 8
        saved = lf.matchstate.MATCH.by_session
        lf.matchstate.MATCH.by_session = lambda s: P()
        try:
            self.assertIsNone(lf.relay_to_others(object(), b"\x97" + struct.pack("<I", OWNER) + bytes(60)))
        finally:
            lf.matchstate.MATCH.by_session = saved


if __name__ == "__main__":
    unittest.main()


class BulletsOnDrones(unittest.TestCase):
    """Nov 1: the official damage on a drone was the gun's own, no body-part
    rate, times the hit table's material rate: machine guns x1.4, rifles x1,
    snipers x1.2, SMGs x0.8, any bullet on a Storm Shield x0.2; an EMP Bullet
    adds half the gun's damage."""

    def base(self, gun, dist=500.0):
        g = bots.GUNS[gun]
        return bots.gun_damage(gun, drones.DRONE_HIT_PART, dist) / g["rates"][drones.DRONE_HIT_PART]

    def test_rates_by_kind_of_gun(self):
        for gun, rate in ((151, 1.4), (62, 0.8), (1, 1.0), (112, 1.2), (4, 1.0)):
            self.assertAlmostEqual(lf._drone_hit_damage(gun, 500.0, 9), self.base(gun) * rate, places=4)
        # the HK417's neck rate (1.4) is not a drone's
        self.assertLess(lf._drone_hit_damage(4, 500.0, 9), bots.gun_damage(4, drones.DRONE_HIT_PART, 500.0))

    def test_storm_shield_takes_a_fifth(self):
        for gun in (151, 62, 1, 112):
            self.assertAlmostEqual(lf._drone_hit_damage(gun, 500.0, 19), self.base(gun) * 0.2, places=4)
        self.assertEqual(lf._drone_hit_damage(197, 100.0, 19), 500.0)     # a knife: still 500

    def test_emp_bullets_add_half(self):
        saved = lf._attach_in_loadout
        lf._EMP_CACHE.clear()
        lf._attach_in_loadout = lambda aid, gun: [105] if aid == 7 else [103]
        try:
            self.assertAlmostEqual(lf._drone_hit_damage(62, 500.0, 9, 7), self.base(62) * 1.3, places=4)
            self.assertAlmostEqual(lf._drone_hit_damage(62, 500.0, 9, 8), self.base(62) * 0.8, places=4)
        finally:
            lf._attach_in_loadout = saved
            lf._EMP_CACHE.clear()

    def test_the_setting_turns_it_off(self):
        saved = lf.match_settings
        lf.match_settings = lambda: {**saved(), "drone_bullet_rates": False}
        try:
            self.assertEqual(lf._drone_hit_damage(62, 500.0, 19), bots.gun_damage(62, drones.DRONE_HIT_PART, 500.0))
        finally:
            lf.match_settings = saved

    def test_shot_hands_the_drone_to_damage_for(self):
        seen = []
        drones.reset_objects()
        with drones._lock:
            drones._OBJ[0x6100] = {"owner": OWNER, "drone": 19, "called": True, "hp": 800.0}
        c97 = b"\x97" + struct.pack("<IIH", 0x777, 0x6100, 1) + bytes(48)
        out = drones.shot(c97, lambda w, d: 99.0, damage_for=lambda w, d, dr: seen.append(dr) or 10.0)
        self.assertEqual(seen, [19])
        self.assertAlmostEqual(struct.unpack_from("<f", out[0], 29)[0], 790.0)
        drones.reset_objects()


class KamikazeOrder(unittest.TestCase):
    """Nov 4, a player's report. Official:
    99 01 <drone>, the kills, then the drone's 8f (3,573 of 3,573)."""

    def test_kills_come_between_the_99_and_the_8f(self):
        from sightline_dev import login_flow
        sent = []
        real = login_flow.bots.drone_blast
        login_flow.bots.drone_blast = lambda owner, gun, obj, at, broadcast: broadcast([b"\xae\x00kill"])
        self.addCleanup(setattr, login_flow.bots, "drone_blast", real)
        boom = (0x401, 9111, 0x701, (0.0, 0.0, 0.0), [b"\x99\x01drone", b"\x8fdrone"])
        login_flow._drone_blew_up(boom, sent.extend)
        self.assertEqual([m[0] for m in sent], [0x99, 0xAE, 0x8F])
