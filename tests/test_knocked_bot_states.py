# SPDX-License-Identifier: AGPL-3.0-only
"""A knocked-down bot goes on saying where it lies, as a knocked player's own game does (a player in Team Battle Royale)."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

ENT = 0x2008


class Knocked(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("bots", "live_at", "finished", "paused")}
        self.addCleanup(lambda: bots._STATE.update(self.saved))
        self.bot = {"hp": 100.0, "pos": [373.0, 548.0, -3749.0], "yaw": 0x4000, "record": bytes([0x02]) + bytes(26),
                    "moving": True, "gait": "sprint", "path": [], "last": time.monotonic(), "team": 0}
        bots._STATE.update(bots={ENT: self.bot}, live_at=0.0, finished=False, paused=False)

    def state(self):
        out = [m for m in bots.state_inner(7, b"\0\0\0\0") if m[:1] == b"\xc7"]
        self.assertEqual(len(out), 1)
        return out[0]

    def test_it_lies_still(self):
        self.bot["knocked"] = {"t": time.monotonic(), "by": 1, "weapon": 1}
        m = self.state()
        self.assertEqual(struct.unpack_from("<I", m, 2)[0], ENT)
        self.assertEqual(m[7], 0x10)
        self.assertEqual(struct.unpack_from("<If", m, 8), (3, 0.0))
        self.assertEqual(struct.unpack_from("<3h", m, 16), (373, 548, -3749))
        self.assertFalse(self.bot["moving"])

    def test_the_same_again_and_again(self):
        self.bot["knocked"] = {"t": time.monotonic(), "by": 1, "weapon": 1}
        self.assertEqual(self.state(), self.state())

    def test_up_again_it_is_on_foot(self):
        self.bot["knocked"] = None
        self.assertNotEqual(self.state()[7], 0x10)


if __name__ == "__main__":
    unittest.main()
