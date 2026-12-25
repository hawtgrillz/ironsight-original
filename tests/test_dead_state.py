# SPDX-License-Identifier: AGPL-3.0-only
"""A dead bot's state entries are the long kind (Oct 23: shooters kept hitting
dead bots for up to a second; official dead states are always kind | 0x20)."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class DeadState(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._STATE["bots"])
        bots._STATE["bots"].clear()
        rec = bytes([0x02]) + bytes(26)

        def bot(hp, died=None):
            return {"record": rec, "hp": hp, "pos": [100.0, 5.0, 200.0], "yaw": 57563,
                    "dead_since": died, "path": [], "last": time.monotonic()}
        bots._STATE["bots"][0x2A3A] = bot(0, time.monotonic())
        bots._STATE["bots"][0x2A3B] = bot(100)

    def tearDown(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved)

    def entries(self):
        return {struct.unpack_from("<I", m, 2)[0]: m[1:] for m in bots.state_inner(7, b"\x01\x02\x03\x04")}

    def test_dead_entry_is_long_and_turned(self):
        e = self.entries()[0x2A3A]
        self.assertEqual(len(e), 43)
        self.assertTrue(e[0] & 0x20)
        self.assertEqual(struct.unpack_from("<I", e, 7)[0], bots.DEAD_FLAGS)
        yaw = struct.unpack_from("<H", e, 23)[0]
        self.assertEqual(yaw, (57563 + 0x8000) & 0xFFFF)
        self.assertEqual(e[27:31], b"\x01\x02\x03\x04")
        pitch, aim, roll = struct.unpack_from("<fff", e, 31)
        self.assertAlmostEqual(aim, yaw * 360 / 65536, places=3)
        self.assertEqual(e[6], bots.STATE_BYTE)

    def test_settles_after_a_moment(self):
        bots._STATE["bots"][0x2A3A]["dead_since"] = time.monotonic() - 1.0
        self.assertEqual(self.entries()[0x2A3A][6], bots.DEAD_STATE_BYTE)

    def test_living_bot_looks_where_it_faces(self):
        # the long entry too (Oct 27): where it looks, not turned round
        e = self.entries()[0x2A3B]
        self.assertEqual(len(e), 43)
        self.assertTrue(e[0] & 0x20)
        yaw = struct.unpack_from("<H", e, 23)[0]
        deg = yaw * 360 / 65536
        self.assertAlmostEqual(struct.unpack_from("<f", e, 35)[0], deg - 360 if deg > 180 else deg, places=3)
        self.assertNotEqual(e[6], bots.DEAD_STATE_BYTE)


if __name__ == "__main__":
    unittest.main()
