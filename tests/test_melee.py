# SPDX-License-Identifier: AGPL-3.0-only
"""Melee 91 (Oct 23): the message names the melee weapon and the attack.
Heavy attacks do the weapon's full damage (100: one hit kills), light ones
its lower damage; the body part counts. Messages from the Oct 23 test."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

# Claw Knife (197): heavy (flag 1) to the chest, light (flag 0) to an upper arm
HEAVY = bytes.fromhex(
    "91ef26000007030000744aa94401230b44bf0749c472c7be3e6a4474bede9465bf5f6911bfe56128"
    "3f014afd3e03064bea9b42000000c02411875001c50065f32d04")
LIGHT = bytes.fromhex(
    "91f32600000703000063c3a4c36f45234453a14cc5fa313c3e1c7945becebf76bfbb48a63d8f0609"
    "3e40d87c3f030659624b4200c04440443c0f8500c5003d682e04")


def damage(msg):
    hit = bots.melee_as_hit(msg)
    weapon = struct.unpack_from("<H", hit, 9)[0]
    dist = struct.unpack_from("<f", hit, 49)[0]
    return weapon, bots.gun_damage(weapon, bots.hit_part(hit), dist)


class Melee(unittest.TestCase):
    def test_heavy_kills_in_one(self):
        weapon, dmg = damage(HEAVY)
        self.assertEqual(weapon, 197)                  # the player's Claw Knife
        self.assertGreaterEqual(dmg, 100.0)

    def test_light_does_the_lower_damage(self):
        weapon, dmg = damage(LIGHT)
        self.assertEqual(weapon, 197)
        self.assertAlmostEqual(dmg, 50.0)               # upper arm: rate 1.0

    def test_heavy_head_is_doubled(self):
        msg = bytearray(HEAVY)
        msg[52:59] = bytes.fromhex("0000003000c441")   # head hitbox
        self.assertAlmostEqual(damage(bytes(msg))[1], 200.0)

    def test_short_message_still_works(self):
        self.assertIsNotNone(bots.melee_as_hit(HEAVY[:45]))

    def test_attack_names_a_melee_hit(self):
        # Oct 27 (the owner): no melee hit sound. The Attack's last byte is the
        # kind of hit; official knife Attacks end 03 06, ours said 03 01 (rifle)
        hit = bots.melee_as_hit(HEAVY)
        attack = bots._attack(0x307, 0x26ef, hit, 0.0, 2)
        self.assertEqual(len(attack), 66)
        self.assertEqual(attack[-2:], b"\x03\x06")
        mace = bytearray(HEAVY)
        mace[60:62] = struct.pack("<H", 214)
        self.assertEqual(bots._attack(0x307, 0x26ef, bots.melee_as_hit(bytes(mace)), 0.0, 2)[-1], 19)

    def test_mace_and_shield_do_their_own_damage(self):
        # Oct 29 (a player): their gun_info
        # types weren't covered, so every hit did the flat 34
        def as_(weapon, msg):
            m = bytearray(msg)
            m[60:62] = struct.pack("<H", weapon)
            return damage(bytes(m))
        self.assertEqual(as_(214, HEAVY), (214, 100.0))          # Mace heavy, chest: one hit
        self.assertEqual(as_(214, LIGHT), (214, 70.0))           # light, upper arm
        self.assertEqual(as_(209, HEAVY), (209, 65.0))           # Shield bash
        self.assertAlmostEqual(as_(209, LIGHT)[1], 33.0 * 0.9)   # light (both ranges equal), upper arm 0.9
        from sightline_dev import login_flow as lf
        self.assertIn(214, lf.DRONE_MELEE_WEAPONS)               # 500 off a drone, like any blade
        self.assertEqual(lf._drone_hit_damage(214, 0.0), lf.DRONE_MELEE_DAMAGE)

    def test_hit_kinds_follow_the_gun_type(self):
        self.assertEqual(bots.hit_kind(240), 6)          # Combat Knife
        self.assertEqual(bots.hit_kind(226), 5)          # Throwing Knife
        self.assertEqual(bots.hit_kind(999999, 1), 1)    # unknown: a rifle


if __name__ == "__main__":
    unittest.main()
