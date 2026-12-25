# SPDX-License-Identifier: AGPL-3.0-only
"""Bots aim in and scope in where everyone can see it (Oct 30: sniper
bots "not scoping"). Official player states (record+6): 8 on foot, 10 aiming
down the sights, 14 scoped and steadying; a sniper 8 -> 10 -> 14 -> shot -> 8."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class AimState(unittest.TestCase):
    def bot(self, **kw):
        b = {"target": 0x401, "next_shot": 100.0, "shot_t": 0.0, "moving": False}
        b.update(kw)
        return b

    def test_a_rifle_aims_before_and_while_it_shoots(self):
        self.assertEqual(bots.aim_state(self.bot(target=None), 99.8), bots.STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot(), 98.0), bots.STATE_BYTE)          # spotted, reacting
        self.assertEqual(bots.aim_state(self.bot(), 99.7), bots.AIM_STATE_BYTE)      # about to shoot
        self.assertEqual(bots.aim_state(self.bot(next_shot=101.0, shot_t=99.9), 100.0), bots.AIM_STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot(next_shot=101.5, shot_t=99.0), 100.0), bots.STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot(moving=True, gait="sprint"), 99.9), bots.STATE_BYTE)

    def test_a_knife_only_bot_never_aims(self):
        """Nov 13, a player (Cyborg): a report"""
        self.assertEqual(bots.aim_state(self.bot(melee_only=True), 99.7), bots.STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot(melee_only=True, next_shot=101.0, shot_t=99.9), 100.0),
                         bots.STATE_BYTE)
        self.assertEqual(bots.aim_state(self.bot(melee_only=False), 99.7), bots.AIM_STATE_BYTE)

    def test_a_sniper_scopes_steadies_and_drops_for_the_bolt(self):
        s = dict(scoped_gun=True, next_shot=103.0, shot_t=100.0)
        self.assertEqual(bots.aim_state(self.bot(**s), 100.2), bots.STATE_BYTE)       # the bolt
        self.assertEqual(bots.aim_state(self.bot(**s), 100.9), bots.STATE_BYTE)       # not yet
        self.assertEqual(bots.aim_state(self.bot(**s), 101.8), bots.AIM_STATE_BYTE)   # scoped in
        self.assertEqual(bots.aim_state(self.bot(**s), 102.7), bots.STEADY_STATE_BYTE)

    def test_the_state_record_carries_it(self):
        saved = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"].clear()
        now = time.monotonic()
        bots._STATE["bots"][0x2A3B] = {"record": bytes([0x02]) + bytes(26), "hp": 100, "pos": [100.0, 5.0, 200.0],
                                       "yaw": 100, "path": [], "last": now, "target": 0x401,
                                       "next_shot": now + 0.2, "scoped_gun": False}
        msgs = bots.state_inner(7, b"\x01\x02\x03\x04")
        e = {struct.unpack_from("<I", m, 2)[0]: m[1:] for m in msgs}[0x2A3B]
        self.assertEqual(e[6], bots.AIM_STATE_BYTE)


if __name__ == "__main__":
    unittest.main()
