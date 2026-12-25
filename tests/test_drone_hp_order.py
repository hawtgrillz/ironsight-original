# SPDX-License-Identifier: AGPL-3.0-only
"""A drone's HP never goes back up on anyone's screen (Nov 19,
Tower): two hits worked out a moment apart on
two threads could go out in the other order. drones.fresh_hp and
login_flow._push_tcp (match setting "drone_hp_in_order") send each S 97 with
the drone's HP at that moment when it is lower."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from tests.test_drone_combat import called  # noqa: E402

drones = lf.drones


def c97(obj, shooter=0x777):
    return (b"\x97" + struct.pack("<IIH", shooter, obj, 1) + struct.pack("<3f", 10.0, 20.0, 30.0)
            + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(12) + struct.pack("<f", 500.0) + bytes(13))


def hp_of(msg):
    return struct.unpack_from("<f", msg, drones.S97_HP_AT)[0]


class FakeSession:
    def __init__(self):
        self.sent = []

    def push(self, payload):
        self.sent.append(payload)


class FakePlayer:
    def __init__(self):
        self.session = FakeSession()
        self.launch_id = b"\x01" * 16
        self.entity = 0x999


class FreshHp(unittest.TestCase):
    def setUp(self):
        drones.reset()
        self.obj, _a1 = called(35)                     # 800 HP
        self.first = drones.shot(c97(self.obj), lambda w, d: 100.0)[0]
        self.second = drones.shot(c97(self.obj), lambda w, d: 100.0)[0]

    def test_an_older_hp_takes_the_drones_hp_now(self):
        self.assertEqual((hp_of(self.first), hp_of(self.second)), (700.0, 600.0))
        late = drones.fresh_hp(self.first)
        self.assertEqual(hp_of(late), 600.0)
        self.assertEqual(late[:drones.S97_HP_AT], self.first[:drones.S97_HP_AT])
        self.assertEqual(late[drones.S97_HP_AT + 4:], self.first[drones.S97_HP_AT + 4:])

    def test_the_newest_and_other_messages_go_as_they_are(self):
        self.assertIs(drones.fresh_hp(self.second), self.second)
        other = b"\x97" + struct.pack("<I", 0x7FFF0000) + bytes(38)        # no such drone
        self.assertIs(drones.fresh_hp(other), other)
        state = b"\x99\x01" + bytes(5)
        self.assertIs(drones.fresh_hp(state), state)

    def test_pushed_out_of_order_the_bar_never_goes_up(self):
        p = FakePlayer()
        with mock.patch.object(lf, "match_settings", return_value={"drone_hp_in_order": True}), \
                mock.patch.object(lf, "_event_restamp", side_effect=lambda _l, m: m):
            lf._push_tcp(p, [self.second])
            lf._push_tcp(p, [self.first])
        self.assertEqual([hp_of(m) for m in p.session.sent], [600.0, 600.0])

    def test_off_by_default(self):
        p = FakePlayer()
        with mock.patch.object(lf, "match_settings", return_value={}), \
                mock.patch.object(lf, "_event_restamp", side_effect=lambda _l, m: m):
            lf._push_tcp(p, [self.second, self.first])
        self.assertEqual([hp_of(m) for m in p.session.sent], [600.0, 700.0])

    def test_frame_flags_stay(self):
        p = FakePlayer()
        flagged = lf.FramedPayload(self.first, lf.RECORD_ONLY)
        with mock.patch.object(lf, "match_settings", return_value={"drone_hp_in_order": True}), \
                mock.patch.object(lf, "_event_restamp", side_effect=lambda _l, m: m):
            lf._push_tcp(p, [flagged])
        self.assertEqual(hp_of(p.session.sent[0]), 600.0)
        self.assertEqual(p.session.sent[0].frame_flags, lf.RECORD_ONLY)


if __name__ == "__main__":
    unittest.main()
