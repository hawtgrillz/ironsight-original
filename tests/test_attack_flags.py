# SPDX-License-Identifier: AGPL-3.0-only
"""Attack bf's u32 after the distance: 0x2 past the gun's range_min, as in
the official recordings (Nov 2, a player's Flinch Bullets question)."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

AK12 = next(w for w, g in bots.GUNS.items() if str(g.get("type", "")).startswith("bullet"))


def hit(weapon, distance):
    return (b"\x90" + struct.pack("<IIH", 0x401, 0x402, weapon) + bytes(36) + b"\x03\x01"
            + struct.pack("<f", distance) + b"\0" + bytes.fromhex("0000c024118750"))


def flags(msg):
    return struct.unpack_from("<I", msg, 24)[0]


class RangeFlag(unittest.TestCase):
    def setUp(self):
        self.addCleanup(bots._STATE.pop, "attack_range_flag", None)
        self.g = bots.GUNS[AK12]

    def test_near_hits_carry_nothing(self):
        msg = bots._attack(0x402, 0x401, hit(AK12, self.g["range_min"] - 1), 50.0)
        self.assertEqual(len(msg), 66)
        self.assertEqual(flags(msg), 0)

    def test_hits_past_range_min_carry_0x2(self):
        for d in (self.g["range_min"] + 1, self.g["range_max"] + 500):
            self.assertEqual(flags(bots._attack(0x402, 0x401, hit(AK12, d), 50.0)), 2)

    def test_not_for_explosives_or_knives(self):
        other = next(w for w, g in bots.GUNS.items() if not str(g.get("type", "")).startswith("bullet"))
        self.assertEqual(bots.attack_range_flag(other, 99999.0), 0)

    def test_the_setting_turns_it_off(self):
        bots.set_extras({"attack_range_flag": False})
        self.addCleanup(bots.set_extras, {})
        self.assertEqual(flags(bots._attack(0x402, 0x401, hit(AK12, 99999.0), 50.0)), 0)

    def test_bot_hits_too(self):
        msg = bots._bot_attack(0x401, 0x2001, (0, 0, 0), (self.g["range_max"] + 100, 0, 0), 50.0)
        w = bots.bot_weapon(0x2001)
        want = 2 if str(bots.GUNS.get(w, {}).get("type", "")).startswith("bullet") else 0
        self.assertEqual(flags(msg), want)
