# SPDX-License-Identifier: AGPL-3.0-only
"""A thrown knife or axe hanging in the air falls (Dec 23): EntityDetach fb, and gone if its game reports no landing. Match
setting "knife_air_drop"."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

ME, OBJ, VICTIM = 0x7001, 0x2A00, 0x6001


class Wall:
    """Solid for x < 0."""
    v = 12.5

    def solid_at(self, p):
        return p[0] < 0


def f5(at):
    return b"\xf5" + struct.pack("<I", OBJ) + bytes(8) + struct.pack("<9f", *at, *([0.0] * 6))


class KnifeInTheAir(unittest.TestCase):
    def setUp(self):
        self.settings = {"knife_air_drop": True}
        self.sent = []
        self.clock = time.monotonic()
        self.g = {"thrower": ME, "weapon": 226, "t": self.clock, "hit": True}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_player_of", lambda s: SimpleNamespace(entity=ME)),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf.time, "monotonic", lambda: self.clock),
                  mock.patch.dict(bots._THROWN, {OBJ: self.g}, clear=True),
                  mock.patch.dict(bots._STATE, {"sight3d": Wall(), "timers": [], "bots": {}})):
            p.start()
            self.addCleanup(p.stop)

    def later(self, s):
        self.clock += s
        due = [t for t in bots._STATE["timers"] if t[0] <= self.clock]
        for t in due:
            bots._STATE["timers"].remove(t)
            t[1]()
        return [bytes(m[:1]) for m in self.sent]

    def test_in_the_air_it_falls(self):
        lf.knife_hit(None, f5((300, 150, 0)))
        self.sent.clear()
        self.assertEqual(self.later(1.0), [])
        self.assertEqual(self.later(0.6), [b"\xfb"])
        lf.knife_hit(None, f5((-5, 0, 0)))                  # its game: landed on something
        self.sent.clear()
        self.assertEqual(self.later(1.6), [])
        self.assertEqual(self.later(3.0), [])
        self.assertIn(OBJ, bots._THROWN)                    # to be picked up
        self.assertEqual(self.g["at"][0], -5.0)

    def test_no_landing_reported_it_goes(self):
        lf.knife_hit(None, f5((300, 150, 0)))
        for _ in range(4):
            self.later(1.6)
        self.assertNotIn(OBJ, bots._THROWN)
        self.assertEqual([bytes(m[:1]) for m in self.sent[1:]], [b"\xfb", b"\x99", b"\x8f"])

    def test_a_longer_wait(self):
        """"knife_air_gone_s": 18: the thrower's own game lets go after 15 to 16 s and reports then."""
        self.settings["knife_air_gone_s"] = 18
        lf.knife_hit(None, f5((300, 150, 0)))
        for _ in range(9):
            self.later(1.6)
        self.assertIn(OBJ, bots._THROWN)                    # 14.4 s: still there
        lf.knife_hit(None, f5((-5, 4, 0)))                  # it landed
        for _ in range(6):
            self.later(1.6)
        self.assertIn(OBJ, bots._THROWN)
        self.assertEqual([bytes(m[:1]) for m in self.sent].count(b"\xfb"), 1)
        for value, wait in ((18, 18.0), (None, 2.5), (True, 2.5), ("x", 2.5), (1, 2.5), (900, 60.0)):
            self.settings["knife_air_gone_s"] = value
            self.assertEqual(lf._knife_air_gone_s(), wait, value)

    def test_no_report_at_all_it_goes_after_that_wait(self):
        self.settings["knife_air_gone_s"] = 18
        lf.knife_hit(None, f5((300, 150, 0)))
        for _ in range(14):
            self.later(1.6)
        self.assertNotIn(OBJ, bots._THROWN)

    def test_in_a_wall_it_stays(self):
        lf.knife_hit(None, f5((20, 150, 0)))
        self.sent.clear()
        for _ in range(4):
            self.assertEqual(self.later(1.6), [])

    def test_in_someone_alive_it_stays_until_they_are_gone(self):
        bots._STATE["bots"][VICTIM] = {"hp": 40.0}
        self.g["on_bot"] = VICTIM
        lf.knife_hit(None, f5((300, 150, 0)))
        self.sent.clear()
        self.assertEqual(self.later(1.6), [])
        bots._STATE["bots"].clear()                         # respawned under a new id
        self.assertEqual(self.later(1.6), [b"\xfb"])

    def test_off_and_a_map_without_a_grid(self):
        self.settings.clear()
        lf.knife_hit(None, f5((300, 150, 0)))
        self.assertEqual(bots._STATE["timers"], [])
        self.settings["knife_air_drop"] = True
        bots._STATE["sight3d"] = None
        lf.knife_hit(None, f5((300, 150, 0)))
        self.sent.clear()
        self.assertEqual(self.later(1.6), [])


if __name__ == "__main__":
    unittest.main()
