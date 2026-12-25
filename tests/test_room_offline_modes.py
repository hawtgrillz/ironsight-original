# SPDX-License-Identifier: AGPL-3.0-only
"""The Gun Range and the Tutorial can't be a room's mode (a player), and Duel's
map vote offers its two maps."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr, login_flow as lf  # noqa: E402

from test_room_join import A, InTheRoom, start  # noqa: E402


def change(mode, map_id, maxp=4, score=10000):
    name = "Room".encode("utf-16le")
    return (b"\x39\x00" + bytes([mode, len(name)]) + name + struct.pack("<IBI", map_id, maxp, score) + b"\x00"
            + struct.pack("<I", 1) + b"\x04auto" + lf.ROOM_SETTINGS_TEMPLATE)


class Rooms(InTheRoom):
    def now(self):
        r = cr.room_of(A)
        return r["mode"], r["map"], r["max"]

    def test_the_room_keeps_its_mode(self):
        was = self.now()
        self.assertNotIn(was[0], lf.OFFLINE_MODES)
        for mode, m in ((101, 14), (9, 11), (1, 14)):
            out = lf.room_setting(self.s[A], change(mode, m))
            self.assertEqual(self.now(), was, (mode, m))
            n = out[0][2]
            self.assertEqual(struct.unpack_from("<BI", out[0], 3 + n), was[:2])       # and the panel shows it
        self.assertTrue(any("Gun Range".encode("utf-16-le") in bytes(x) for x in self.s[A].got))

    def test_so_its_start_works(self):
        lf.room_setting(self.s[A], change(101, 14))
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])

    def test_off_as_before(self):
        self.settings = dict(self.settings, room_offline_put_back=False)
        lf.room_setting(self.s[A], change(101, 14))
        self.assertEqual(self.now()[1], 14)

    def test_another_mode_is_taken(self):
        lf.room_setting(self.s[A], change(5, 1005, 8, 5))
        self.assertEqual(self.now(), (5, 1005, 8))


class DuelVote(unittest.TestCase):
    def test_both_maps_every_time(self):
        for _ in range(20):
            self.assertEqual(sorted(lf.vote_maps(lf.DUEL)), sorted(lf.DUEL_MAP_IDS))


if __name__ == "__main__":
    unittest.main()
