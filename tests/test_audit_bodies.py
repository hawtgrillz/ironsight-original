# SPDX-License-Identifier: AGPL-3.0-only
"""What goes on to everybody from a drone call (a2) and a bomb message (98) is what a real game sends, nothing more (Dec 24)."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import drones, snd  # noqa: E402

# a real plant (Search and Destroy, the finish at site a), a real defuse's start and its end: 4 + 101 bytes after the name
FINISH_A = bytes.fromhex(
    "dcb81c0000494c8814304ea001dcb81c0071fd010003000000010000000000000000000000010700000000000000c9384e6000000000644430c8"
    "74000040160511304e900000403a4b400e8d9401004002c4400e8d94008c11900039490da2004323910039490da200")
START_DEFUSE_A = bytes.fromhex(
    "0200000000494c8814304ea00101000000b035150014000000010000000000000002000000010700000000000000c9384e6000000000644430c8"
    "74000040160511304e900000403a4b400e8d9401004002c4400e8d94008c11900039490da2014323910039490da201")


class BombBody(unittest.TestCase):
    def test_a_real_one_stays_as_it_is(self):
        for body in (FINISH_A, START_DEFUSE_A):
            self.assertEqual(len(body), 105)
            self.assertEqual(snd._game_body("a", body), body)
        for table in (snd.PLANT_START_BODIES, snd.PLANT_FINISH_BODIES):
            for site, body in table.items():
                self.assertEqual(snd._game_body(site, body), body)      # the bots' own

    def test_nothing_else_of_a_player_s_goes_on(self):
        own = snd.PLANT_FINISH_BODIES["b"]
        out = snd._game_body("b", b"\x07\0\0\0" + b"\xee" * 101)
        self.assertEqual(len(out), 105)
        free = {*range(4), 12, *range(13, 22), 25, *range(33, 37), 95, 104}
        self.assertEqual([i for i in range(105) if out[i] != own[i] and i not in free], [])
        for odd in (b"", b"\x07\0\0\0", b"\x07\0\0\0" + b"\xee" * 6000):
            out = snd._game_body("b", odd)
            self.assertEqual((len(out), out[37:]), (105, own[37:]))
            self.assertNotIn(b"\xee", out)


class DroneCall(unittest.TestCase):
    def test_only_a_strike_has_more_than_42_bytes(self):
        self.addCleanup(drones.reset)
        made = []
        for extra in (b"", b"\xee" * 96):
            drones.reset()
            drones.SPEED[0] = 1.0
            drones.join(0x401, [(1, 5501, 1), (5, 5505, 2), (3, 5502, 3)], now=0.0)
            _all, mine = drones.reserve(0x401, 0, 0, now=1000.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            to_all, _own = drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + bytes(37) + extra, 0, now=1001.0)
            a1 = next(m for m in to_all if m[:1] == b"\xa1")
            made.append(len(a1))
            self.assertNotIn(b"\xee", a1)
        self.assertEqual(made, [63, 63])


if __name__ == "__main__":
    unittest.main()
