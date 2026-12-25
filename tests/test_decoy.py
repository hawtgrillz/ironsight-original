# SPDX-License-Identifier: AGPL-3.0-only
"""Decoy grenade (217). Official (158 decoys in 50 recordings): the server
sent no gunfire of its own for it (no f0 / f1 / bf naming it); it passed on
the thrower's 99 01 states to everyone, the thrower too, as 18 bytes
(3 when it lands, 4 ~300 ms later, then 6 for 1 s and 4 for 2 s by turns),
and each game plays the fake shots itself from the thrower's primary gun,
copied when the 3 arrives. A decoy still going went at its thrower's
respawn: b8 <decoy> 00 <f32 10.0> (83 of 84 removals came with the
thrower's bd); ours kept it."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402
from tests.test_grenades import PLAYER, throw  # noqa: E402

DECOY = 217
OTHER = 0x2001


class Decoy(BotCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved_grenades = dict(bots._GRENADES)
        self.saved_decoys = dict(bots._DECOYS)
        bots._GRENADES.clear()
        bots._DECOYS.clear()
        self.timers = list(bots._STATE["timers"])
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}

    def tearDown(self):
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved_grenades)
        bots._DECOYS.clear()
        bots._DECOYS.update(self.saved_decoys)
        bots._STATE["timers"][:] = self.timers
        super().tearDown()

    def thrown(self):
        bots.on_throw(throw(weapon=DECOY, fuse=20000), self.sent.extend)
        nine_b = [m for m in self.sent if m[:1] == b"\x9b"]
        self.assertEqual(len(nine_b), 1)
        self.sent.clear()
        return nine_b[0]

    def state(self, obj, state, sender=PLAYER):
        return bots.thrown_object_state(b"\x99\x01" + struct.pack("<II", obj, state), sender, self.sent.extend)

    def test_throw_is_announced_as_official(self):
        """9b <u16 217> <u32 decoy> <52 bytes> 01 <u32 fuse> <u32 thrower>
        00 01: the games take the thrower from it, and the primary gun
        the decoy imitates from the thrower's character."""
        m = self.thrown()
        self.assertEqual(len(m), 70)
        self.assertEqual(struct.unpack_from("<H", m, 1)[0], DECOY)
        self.assertEqual(m[59], 1)
        self.assertEqual(struct.unpack_from("<II", m, 60), (20000, PLAYER))

    def test_every_state_goes_to_everyone(self):
        obj = struct.unpack_from("<I", self.thrown(), 3)[0]
        for s in (3, 4, 6, 4, 6, 4):
            self.assertTrue(self.state(obj, s))
        self.assertEqual([len(m) for m in self.sent], [18] * 6)
        self.assertEqual([m[:6] for m in self.sent], [b"\x99\x01" + struct.pack("<I", obj)] * 6)
        self.assertEqual([struct.unpack_from("<II", m, 6) for m in self.sent],
                         [(s, 0) for s in (3, 4, 6, 4, 6, 4)])

    def test_not_from_someone_else(self):
        obj = struct.unpack_from("<I", self.thrown(), 3)[0]
        self.assertTrue(self.state(obj, 4, sender=OTHER))
        self.assertEqual(self.sent, [])

    def test_removed_at_the_throwers_respawn(self):
        obj = struct.unpack_from("<I", self.thrown(), 3)[0]
        self.state(obj, 3)
        self.assertEqual(bots.remove_mines_of(OTHER), [])
        self.assertEqual(bots.remove_mines_of(PLAYER), [b"\xb8" + struct.pack("<IBf", obj, 0, 10.0)])
        self.assertEqual(bots.remove_mines_of(PLAYER), [])        # once
        self.sent.clear()
        self.state(obj, 4)                                      # a late state of the old life
        self.assertEqual([m for m in self.sent if m[:2] == b"\x99\x01"], [])

    def test_not_once_it_is_done(self):
        obj = struct.unpack_from("<I", self.thrown(), 3)[0]
        self.state(obj, 1)                                      # its end (then 8f)
        self.assertEqual(bots.remove_mines_of(PLAYER), [])
        obj2 = struct.unpack_from("<I", self.thrown(), 3)[0]
        bots._DECOYS[obj2] = (PLAYER, time.monotonic() - bots.DECOY_SECONDS - 1)
        self.assertEqual(bots.remove_mines_of(PLAYER), [])
        self.assertNotIn(obj2, bots._DECOYS)

    def test_no_fuse_or_flight_of_ours(self):
        timers = len(bots._STATE["timers"])
        self.thrown()
        self.assertEqual(bots._GRENADES, {})
        self.assertEqual(len(bots._STATE["timers"]), timers)


if __name__ == "__main__":
    unittest.main()
