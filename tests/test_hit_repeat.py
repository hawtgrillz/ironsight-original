# SPDX-License-Identifier: AGPL-3.0-only
"""A hit message (HitInfo 90, Melee 91) that comes twice counts once."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def hit(target=0x703, attacker=0x701, weapon=6, x=1.5):
    return b"\x90" + struct.pack("<IIHf", target, attacker, weapon, 1234.5) + struct.pack("<3f", x, 2.0, 3.0) + bytes(44)


def dgram(inner, counter):
    return (b"\x01" + struct.pack("<H", 8 + 3 + len(inner) + 4) + b"K" * 8
            + b"\x00" + struct.pack("<H", len(inner)) + inner + struct.pack("<I", counter))


class RepeatHit(unittest.TestCase):
    def setUp(self):
        lf._hit_recent.clear()
        lf._HITREG.clear()
        self.addCleanup(lf._hit_recent.clear)
        self.addCleanup(lf._HITREG.clear)
        for launch, aid in ((b"h" * 16, 1), (b"k" * 16, 2)):          # (only a player of the match is listened to)
            lf.matchstate.MATCH.join(launch, aid, "P", None)
            self.addCleanup(lf.matchstate.MATCH.leave, launch)

    def test_second_copy_dropped(self):
        a, b = b"a" * 16, b"b" * 16
        self.assertFalse(lf._repeat_hit(a, hit(), now=100.0))
        self.assertTrue(lf._repeat_hit(a, hit(), now=100.05))        # it has come already
        self.assertFalse(lf._repeat_hit(a, hit(x=1.6), now=100.06))  # another bullet
        self.assertFalse(lf._repeat_hit(b, hit(), now=100.07))       # another player's game

    def test_old_copy_forgotten(self):
        a = b"a" * 16
        self.assertFalse(lf._repeat_hit(a, hit(), now=100.0))
        self.assertFalse(lf._repeat_hit(a, hit(), now=100.0 + lf.HIT_DEDUPE_SECONDS + 0.1))
        self.assertEqual(len(lf._hit_recent[a]), 1)

    def test_switch_off(self):
        a = b"a" * 16
        with mock.patch.object(lf, "match_settings", return_value={"hit_dedupe": False}):
            self.assertFalse(lf._repeat_hit(a, hit(), now=100.0))
            self.assertFalse(lf._repeat_hit(a, hit(), now=100.01))

    def test_udp_handler_handles_one_copy(self):
        s = FakeSession(b"h" * 16, 1)
        calls = []
        with mock.patch.object(lf, "pvp_hit", side_effect=lambda sess, inner, **kw: calls.append(inner) or True), \
                mock.patch.object(lf, "drone_body_hit", return_value=False):
            lf.udp_handler(s, dgram(hit(), 7))
            lf.udp_handler(s, dgram(hit(), 7))          # the copy: same game datagram
            lf.udp_handler(s, dgram(hit(x=9.0), 8))     # the next bullet
        self.assertEqual(len(calls), 2)
        self.assertEqual(lf._HITREG[s.launch_id].get("rep"), 1)

    def test_melee_copy_counted_apart(self):
        s = FakeSession(b"k" * 16, 2)
        melee = b"\x91" + bytes(40)
        with mock.patch.object(lf.bots, "melee_as_hit", return_value=None):
            lf.udp_handler(s, dgram(melee, 3))
            lf.udp_handler(s, dgram(melee, 3))
        self.assertEqual(lf._HITREG[s.launch_id].get("mrep"), 1)
        self.assertEqual(lf._HITREG[s.launch_id].get("mshort"), 1)


if __name__ == "__main__":
    unittest.main()
