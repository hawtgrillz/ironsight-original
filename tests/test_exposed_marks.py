# SPDX-License-Identifier: AGPL-3.0-only
"""Exposed I-V ("Kill N enemies marked by yourself", Nov 4, a player):
the server keeps who marked whom from DetectEnemy 9a, and a kill of an enemy
the killer marked counts."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Marks(unittest.TestCase):
    def setUp(self):
        lf._MARKS.clear()
        self.addCleanup(lf._MARKS.clear)
        self.me = SimpleNamespace(account_id=7, entity=0x2001, launch_id=b"M" * 16)
        for p in (mock.patch.object(lf, "_player_of", lambda s: self.me),
                  mock.patch.object(lf.drones, "controller_of", lambda d: self.me.entity),
                  mock.patch.object(lf, "_broadcast", lambda msgs: None)):
            p.start()
            self.addCleanup(p.stop)

    def mark(self, enemy, kind=3, ms=1000):
        lf.detect_enemy(None, b"\x9a" + struct.pack("<IBII", enemy, kind, ms, 0x5555))

    def test_a_mark_lasts_its_time(self):
        self.mark(0x3001, ms=1000)
        self.assertTrue(lf._marked_by(0x3001, 7))
        self.assertFalse(lf._marked_by(0x3001, 8))      # someone else's mark doesn't count
        self.assertFalse(lf._marked_by(0x3002, 7))
        lf._MARKS[0x3001][7] = time.monotonic() - 0.1   # faded
        self.assertFalse(lf._marked_by(0x3001, 7))

    def test_observer_mark_is_capped(self):
        self.mark(0x3003, kind=lf.OBSERVER_MARK, ms=60000)
        left = lf._MARKS[0x3003][7] - time.monotonic()
        self.assertLessEqual(left, lf.MARK_MAX_MS / 1000 + lf.MARK_GRACE_SECONDS + 0.1)


if __name__ == "__main__":
    unittest.main()
