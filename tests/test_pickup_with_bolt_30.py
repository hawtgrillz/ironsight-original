# SPDX-License-Identifier: AGPL-3.0-only
"""A dropped gun taken along with the player's own bolt or knife is refused (Dec 18: their game asked for their own bolt and the gun lying with it in the same moment, and each such gun
went into their hands). login_flow.PICKUP_WITH_THROWN_S, match setting "pickup_gun_with_thrown_refused"."""
import os
import struct
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ENT = 0x3001
BOLT, GUN = 0x7301, 0x7302


class FakeTimer:
    made = []

    def __init__(self, delay, fn):
        self.delay, self.fn = delay, fn
        FakeTimer.made.append(self)

    def start(self):
        pass


class PickupWithBolt(unittest.TestCase):
    def setUp(self):
        FakeTimer.made = []
        saved = (dict(bots._THROWN), dict(bots._WEAPON_DROPS), dict(bots._DROP_POS), dict(bots._DROP_AMMO),
                 dict(lf._THROWN_PICKED))

        def back():
            for t, s in zip((bots._THROWN, bots._WEAPON_DROPS, bots._DROP_POS, bots._DROP_AMMO, lf._THROWN_PICKED),
                            saved):
                t.clear()
                t.update(s)
        self.addCleanup(back)
        lf._THROWN_PICKED.pop(ENT, None)
        self.sent, self.pushed = [], []
        self.settings = {}
        real = lf.match_settings
        for p in (mock.patch.object(lf, "_entity_of", lambda s: ENT),
                  mock.patch.object(lf, "_player_of", lambda s: types.SimpleNamespace(entity=ENT, account_id=1)),
                  mock.patch.object(lf, "_push_tcp", lambda player, msgs: self.pushed.extend(msgs)),
                  mock.patch.object(lf, "_broadcast", lambda msgs: self.sent.extend(msgs)),
                  mock.patch.object(lf, "_log_event", lambda *a, **k: None),
                  mock.patch.object(lf.threading, "Timer", FakeTimer),
                  mock.patch.object(lf, "match_settings", lambda: dict(real(), pickup_swap=False, **self.settings))):
            p.start()
            self.addCleanup(p.stop)
        self.session = types.SimpleNamespace(account_id=1, launch_id=b"L30")
        self.lay_bolt()
        bots._WEAPON_DROPS[GUN] = struct.pack("<HHQ", 30, 20107, 0) + b"\x00"
        bots._DROP_POS[GUN] = (0.0, 0.0, 0.0)

    def lay_bolt(self):
        bots._THROWN[BOLT] = {"thrower": ENT, "weapon": 194, "t": time.monotonic() - 5.0, "landed": True}

    def b3(self, obj):
        return lf.pickup(self.session, b"\xb3" + struct.pack("<I", obj))

    def gun_in_hand(self):
        return any(m[:1] == b"\xb5" for m in self.sent)

    def test_a_bolt_alone_as_before(self):
        self.b3(BOLT)
        self.assertEqual([m[:1] for m in self.pushed], [b"\xb2"])                  # PickupOwnItem b2 194
        self.assertEqual(struct.unpack_from("<H", self.pushed[0], 1)[0], 194)
        self.assertIn(b"\xb4" + struct.pack("<II", ENT, BOLT), self.sent)

    def test_bolt_then_gun_keeps_the_weapon_in_hand(self):
        self.b3(BOLT)
        self.b3(GUN)                                                               # the same moment
        self.assertFalse(self.gun_in_hand())
        self.assertIn(GUN, bots._WEAPON_DROPS)                                     # still on the floor

    def test_gun_then_bolt_keeps_the_weapon_in_hand(self):
        self.lay_bolt()
        self.b3(GUN)                                                               # waits: a bolt of theirs lies about
        self.assertFalse(self.gun_in_hand())
        self.b3(BOLT)
        (t,) = FakeTimer.made
        self.assertAlmostEqual(t.delay, lf.PICKUP_WITH_THROWN_S)
        t.fn()
        self.assertFalse(self.gun_in_hand())
        self.assertIn(GUN, bots._WEAPON_DROPS)

    def test_a_lone_f_pickup_still_swaps(self):
        bots._THROWN.pop(BOLT)                                                     # nothing of theirs lying about
        self.b3(GUN)
        self.assertTrue(self.gun_in_hand())
        self.assertEqual(FakeTimer.made, [])
        self.assertNotIn(GUN, bots._WEAPON_DROPS)

    def test_with_a_bolt_lying_but_not_taken_it_comes_a_moment_later(self):
        self.b3(GUN)
        self.assertFalse(self.gun_in_hand())
        FakeTimer.made[0].fn()
        self.assertTrue(self.gun_in_hand())

    def test_a_bolt_long_ago_doesnt_count(self):
        self.b3(BOLT)
        lf._THROWN_PICKED[ENT] = time.monotonic() - 2.0
        bots._THROWN.clear()
        self.b3(GUN)
        self.assertTrue(self.gun_in_hand())

    def test_setting_off_as_before(self):
        self.settings["pickup_gun_with_thrown_refused"] = False
        self.b3(BOLT)
        self.b3(GUN)
        self.assertTrue(self.gun_in_hand())


if __name__ == "__main__":
    unittest.main()
