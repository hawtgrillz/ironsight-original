# SPDX-License-Identifier: AGPL-3.0-only
"""Smoke and decoy grenades run on the thrower's game: no flight, fuse or
blast of ours, and every state the thrower's game reports (the smoke's pop,
1) goes to everyone (Oct 26)."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402
from tests.test_grenades import PLAYER, throw  # noqa: E402

SMOKE, DECOY = 230, 217


class UtilityGrenades(BotCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved = dict(bots._GRENADES)
        bots._GRENADES.clear()
        self.saved_decoys = dict(bots._DECOYS)
        self.timers = list(bots._STATE["timers"])
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}

    def tearDown(self):
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved)
        bots._DECOYS.clear()               # this test's decoys would go at another test's respawn
        bots._DECOYS.update(self.saved_decoys)
        bots._STATE["timers"][:] = self.timers
        super().tearDown()

    def obj_of_last_throw(self):
        nine_b = [m for m in self.sent if m[:1] == b"\x9b"]
        return struct.unpack_from("<I", nine_b[-1], 3)[0]

    def test_no_fuse_or_blast_of_ours(self):
        for weapon in (SMOKE, DECOY):
            timers = len(bots._STATE["timers"])
            bots.on_throw(throw(weapon=weapon, fuse=15000), self.sent.extend)
            self.assertEqual(bots._GRENADES, {})
            self.assertEqual(len(bots._STATE["timers"]), timers)
            self.assertFalse([m for m in self.sent if m[:1] in (b"\xce", b"\x8f")])

    def test_the_pop_goes_to_everyone(self):
        bots.on_throw(throw(weapon=SMOKE, fuse=15000), self.sent.extend)
        obj = self.obj_of_last_throw()
        self.sent.clear()
        for state in (4, 1, 6, 0):
            self.assertTrue(bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, state), PLAYER,
                                                     self.sent.extend))
        self.assertEqual([struct.unpack_from("<I", m, 6)[0] for m in self.sent], [4, 1, 6, 0])

    def test_frags_unchanged(self):
        bots.on_throw(throw(weapon=220), self.sent.extend)
        self.assertEqual(len(bots._GRENADES), 1)


if __name__ == "__main__":
    unittest.main()
