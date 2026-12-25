# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 18, a player: a room's max can't go below the players already in it."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_custom_room import SETTING  # noqa: E402
from test_room_join import A, B, C, Base, enter, start  # noqa: E402


def with_max(setting: bytes, maxp: int) -> bytes:
    o = 4 + setting[3] + 4                       # cmd, mode, name, u32 map -> u8 max
    return setting[:o] + bytes([maxp]) + setting[o + 1:]


def says(msgs, text: str) -> bool:
    return any(text.encode("utf-16le") in m or text.encode() in m for m in msgs)


def max_of(answer: bytes) -> int:
    assert answer[:2] == b"\x39\x00"
    _name, o = cr.read_wstr8(answer, 2)
    return answer[o + 5]                          # u8 mode, u32 map, u8 max


class MaxFloor(Base):
    def setUp(self):
        super().setUp()
        _out, self.room = self.make()
        for aid, name in ((B, "Bravo"), (C, "Charlie")):
            lf.room_enter(self.s[aid], enter(self.room["id"]), start, name)
        self.assertEqual(len(cr.room_of(A)["members"]), 3)

    def test_a_max_below_the_players_stays_at_their_count(self):
        out = lf.room_setting(self.s[A], with_max(SETTING, 2))
        self.assertEqual(max_of(out[0]), 3)
        self.assertEqual(cr.room_of(A)["max"], 3)
        self.assertTrue(says(out[1:], "stays at 3"))

    def test_a_max_at_or_above_the_players_is_taken(self):
        out = lf.room_setting(self.s[A], with_max(SETTING, 8))
        self.assertEqual(max_of(out[0]), 8)
        self.assertEqual(cr.room_of(A)["max"], 8)
        self.assertFalse(says(out[1:], "stays at"))

    def test_off_takes_any_max(self):
        self.settings = dict(self.settings, room_max_floor=False)
        out = lf.room_setting(self.s[A], with_max(SETTING, 2))
        self.assertEqual(max_of(out[0]), 2)


if __name__ == "__main__":
    unittest.main()
