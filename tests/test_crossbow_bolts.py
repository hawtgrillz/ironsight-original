# SPDX-License-Identifier: AGPL-3.0-only
"""Special crossbow bolts (Nov 25, the owner's yes): match setting "crossbow_bolts" gives the ammo
types on a crossbow their bolt effects: Magnum full damage on any body part, AP through to the next enemy behind,
EMP double on drones, soft point slows a bot hit in a limb."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

XBOW = 194
SHOOTER, BOT1, BOT2 = 0x7041, 0x6041, 0x6042


def hit(target, attacker, origin, direction, dist, weapon=XBOW, part_bytes=b"\x00" * 6):
    b = bytearray(70)
    b[0] = 0x90
    struct.pack_into("<IIH", b, 1, target, attacker, weapon)
    struct.pack_into("<3f", b, 11, *origin)
    struct.pack_into("<3f", b, 23, *direction)
    struct.pack_into("<f", b, 49, dist)
    return bytes(b)


class Bolts(BotCase):
    def setUp(self):
        super().setUp()
        self.ms = {"crossbow_bolts": True}
        p = mock.patch.object(lf, "match_settings", lambda: self.ms)
        p.start()
        self.addCleanup(p.stop)
        self.bolts = frozenset()
        p2 = mock.patch.object(lf, "_bolts", lambda acc, gun: self.bolts)
        p2.start()
        self.addCleanup(p2.stop)
        p3 = mock.patch.object(lf, "_bolts_of_entity", lambda e, w: self.bolts if lf._is_bolt_gun(w) else frozenset())
        p3.start()
        self.addCleanup(p3.stop)

    def test_magnum_full_damage_on_a_leg(self):
        self.assertEqual(lf._bolt_damage(SHOOTER, XBOW, 5, 90.0), 90.0)       # a plain bolt: 90 on a leg
        self.bolts = frozenset({lf.BOLT_MAGNUM})
        self.assertEqual(lf._bolt_damage(SHOOTER, XBOW, 5, 90.0), 100.0)
        self.assertEqual(lf._bolt_damage(SHOOTER, XBOW, 0, 200.0), 200.0)     # the head as it was

    def test_only_crossbows(self):
        self.bolts = frozenset({lf.BOLT_MAGNUM})
        rifle = next(g for g, v in bots.GUNS.items() if str(v.get("type", "")).startswith("bullet"))
        self.assertEqual(lf._bolt_damage(SHOOTER, rifle, 5, 30.0), 30.0)

    def test_off_without_the_setting(self):
        self.bolts = frozenset({lf.BOLT_MAGNUM})
        self.ms["crossbow_bolts"] = False
        self.assertFalse(lf._bolts_on())
        plain = lf._drone_hit_damage(XBOW, 1000.0, drone=9, account_id=None)
        self.bolts = frozenset({lf.BOLT_EMP})
        self.assertEqual(lf._drone_hit_damage(XBOW, 1000.0, drone=9, account_id=93), plain)

    def test_soft_point_slows_a_bot_hit_in_a_limb(self):
        b = make_bot(BOT1, 1, (0, 0, 1000))
        bots._STATE["bots"] = {BOT1: b}
        self.bolts = frozenset({lf.BOLT_SP})
        lf._bolt_damage(SHOOTER, XBOW, 2, 100.0, BOT1)
        self.assertNotIn("slow", b)                                           # the chest: no
        lf._bolt_damage(SHOOTER, XBOW, 5, 90.0, BOT1)
        self.assertEqual(b["slow"][0], lf.BOLT_SP_SLOW)

    def test_ap_goes_through_to_the_bot_behind(self):
        b1, b2 = make_bot(BOT1, 1, (0, 0, 1000)), make_bot(BOT2, 1, (0, 0, 1400))
        bots._STATE["bots"] = {BOT1: b1, BOT2: b2}
        self.bolts = frozenset({lf.BOLT_AP})
        me = mock.Mock(entity=SHOOTER)
        h = hit(BOT1, SHOOTER, (0.0, 150.0, 0.0), (0.0, 0.0, 1.0), 1000.0)
        got = []
        with mock.patch.object(lf, "player_team", return_value=0), \
                mock.patch.object(lf, "pvp_hit", return_value=False), \
                mock.patch.object(bots, "line_of_sight", return_value=True), \
                mock.patch.object(bots, "on_hit", side_effect=lambda h2, bc, s: got.append(h2) or True):
            self.assertTrue(lf._bolt_pierce(None, me, h, None))
        self.assertEqual(struct.unpack_from("<I", got[0], 1)[0], BOT2)
        self.assertAlmostEqual(struct.unpack_from("<f", got[0], 49)[0], 1400.0, delta=1.0)

    def test_ap_misses_one_off_the_line(self):
        b1, b2 = make_bot(BOT1, 1, (0, 0, 1000)), make_bot(BOT2, 1, (300, 0, 1400))
        bots._STATE["bots"] = {BOT1: b1, BOT2: b2}
        self.bolts = frozenset({lf.BOLT_AP})
        me = mock.Mock(entity=SHOOTER)
        h = hit(BOT1, SHOOTER, (0.0, 150.0, 0.0), (0.0, 0.0, 1.0), 1000.0)
        with mock.patch.object(lf, "player_team", return_value=0), mock.patch.object(bots, "on_hit") as oh:
            self.assertFalse(lf._bolt_pierce(None, me, h, None))
        oh.assert_not_called()

    def test_the_second_hit_does_less_and_doesnt_go_on(self):
        self.bolts = frozenset({lf.BOLT_AP})
        lf._BOLT_TL.piercing = True
        try:
            self.assertAlmostEqual(lf._bolt_damage(SHOOTER, XBOW, 2, 100.0), 100.0 * lf.PIERCE_RATE)
            self.assertFalse(lf._bolt_pierce(None, mock.Mock(entity=SHOOTER), hit(BOT1, SHOOTER, (0, 0, 0), (0, 0, 1), 10.0), None))
        finally:
            lf._BOLT_TL.piercing = False

    def test_emp_bolt_on_a_drone(self):
        plain = lf._drone_hit_damage(XBOW, 1000.0, drone=9, account_id=None)
        self.bolts = frozenset({lf.BOLT_EMP})
        self.assertAlmostEqual(lf._drone_hit_damage(XBOW, 1000.0, drone=9, account_id=93), plain * lf.BOLT_EMP_DRONE_RATE)


if __name__ == "__main__":
    unittest.main()
