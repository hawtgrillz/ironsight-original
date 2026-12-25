# SPDX-License-Identifier: AGPL-3.0-only
"""Kill drops: magazine supply at the victim, pickup and timeout."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots


class KillDrops(unittest.TestCase):
    def setUp(self):
        self.sent = []
        bots._STATE["drop_broadcast"] = self.sent.extend
        bots._STATE["timers"].clear()
        bots._DROPS.clear()
        bots.DROPS = True
        bots._STATE["bots"] = {0x2001: {"hp": 0, "team": 0, "pos": [100, 50, -200], "id": 7}}
        # the killer has Ammo Supply (only those kills leave drops)
        self.addCleanup(bots._STATE.__setitem__, "drop_perk_hook", bots._STATE.get("drop_perk_hook"))
        bots._STATE["drop_perk_hook"] = lambda killer: True

    def test_drop_pickup(self):
        msgs = bots.kill_msgs(0x2001, 0x401, 21)
        drop = msgs[-1]
        self.assertEqual(len(drop), 64)
        self.assertEqual(drop[:6], bytes.fromhex("b106711b711b"))
        obj = struct.unpack_from("<I", drop, 14)[0]
        self.assertEqual(struct.unpack_from("<3h", drop, 18), (100, 50, -200))
        self.assertEqual(struct.unpack_from("<I", drop, 36)[0], 0x2001)
        self.assertEqual(struct.unpack_from("<I", drop, 60)[0], 0x401)
        self.assertEqual(bots.pickup_drop(0x401, b"\xb3" + struct.pack("<I", obj)),
                         [b"\xb4" + struct.pack("<II", 0x401, obj)])
        self.assertEqual(bots.pickup_drop(0x401, b"\xb3" + struct.pack("<I", obj)), [])  # gone

    def test_drop_expires(self):
        drop = bots.kill_msgs(0x2001, 0x401, 21)[-1]
        obj = struct.unpack_from("<I", drop, 14)[0]
        due, fn = bots._STATE["timers"][-1]
        self.assertAlmostEqual(due - time.monotonic(), 30.0, delta=1.0)
        fn()
        self.assertEqual(self.sent, [b"\xb8" + struct.pack("<IBI", obj, 6, 0)])

    def test_no_drop_without_ammo_supply(self):
        bots._STATE["drop_perk_hook"] = lambda killer: False
        self.assertFalse(any(m[:2] == b"\xb1\x06" for m in bots.kill_msgs(0x2001, 0x401, 21)))

    def test_no_drops_when_off(self):
        bots.DROPS = False
        self.assertNotEqual(bots.kill_msgs(0x2001, 0x401, 21)[-1][:2], b"\xb1\x06")

    def test_kill_command(self):
        bots._STATE["bots"][0x2001]["hp"] = 100
        bots._PLAYERS[0x401] = {"hp": 100, "team": 1, "dead": False, "pos": [0, 0, 0]}
        out = []
        self.assertTrue(bots.debug_kill_nearest(0x401, out.extend))
        self.assertTrue(any(m[:1] == b"\xae" for m in out))
        self.assertTrue(any(m[:2] == b"\xb1\x06" for m in out))
        self.assertFalse(bots.debug_kill_nearest(0x401, out.extend))     # nobody left alive

    def test_assist(self):
        bots._PIDS[0x401] = 1
        bots._PIDS[0x411] = 2
        bots._DAMAGE.clear()
        bots.note_damage(0x2001, 0x411)          # B hurt the bot, A finished it
        msgs = bots.kill_msgs(0x2001, 0x401, 21)
        ae = next(m for m in msgs if m[:1] == b"\xae")
        self.assertIn(b"\x01\x01" + struct.pack("<I", 2), ae)        # one assist: B's id
        ad_b = [m for m in msgs if m[:1] == b"\xad" and m[1:5] == struct.pack("<I", 2)]
        self.assertEqual(struct.unpack_from("<H", ad_b[-1], 6)[0], 50)
        msgs = bots.kill_msgs(0x2001, 0x401, 21)                      # no recent damage: none
        ae = next(m for m in msgs if m[:1] == b"\xae")
        self.assertEqual(ae[-5:-3], b"\x01\x00")

    def test_no_assist_in_free_for_all(self):
        # official: 0 assists in 2,526 Free For All kills
        bots._PIDS[0x401] = 1
        bots._PIDS[0x411] = 2
        bots._DAMAGE.clear()
        saved = bots._STATE.get("ffa")
        bots._STATE["ffa"] = True
        try:
            bots.note_damage(0x2001, 0x411)
            msgs = bots.kill_msgs(0x2001, 0x401, 21)
        finally:
            bots._STATE["ffa"] = saved
        ae = next(m for m in msgs if m[:1] == b"\xae")
        self.assertEqual(ae[-5:-3], b"\x01\x00")
        self.assertFalse([m for m in msgs if m[:1] == b"\xad" and m[1:5] == struct.pack("<I", 2)])

    def tearDown(self):
        bots._STATE["timers"].clear()
        bots._DROPS.clear()
        bots.DROPS = True


if __name__ == "__main__":
    unittest.main()
