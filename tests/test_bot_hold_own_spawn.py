# SPDX-License-Identifier: AGPL-3.0-only
"""A bot that has only just set out doesn't stop to watch right beside its own spawn (Dec 25): match setting
"bot_hold_spawn_cm" (0 = off, as before)."""
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import bots  # noqa: E402
from test_bot_hold_spots import Always  # noqa: E402

SPOT = [1000, 0, 1000, 90.0, 12, 6.0]


class OwnSpawn(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bots._STATE, {"bots": {}, "bot_hold_spots": True, "bot_lookouts": True, "hold_spots": None}),
                  mock.patch.dict(bots._NAV, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        bots.set_hold_spots([SPOT])

    def bot(self, spawn):
        b = {"team": 0, "hp": 100, "pos": [1050.0, 20.0, 1000.0], "path": [5, 6], "spawn": spawn}
        bots._STATE["bots"][1] = b
        return b

    def hold(self, b):
        return bots._try_hold_spot(b, 1000.0, Always(1))

    def test_beside_its_spawn_it_goes_on(self):
        bots._STATE["hold_spawn_cm"] = 2500.0
        b = self.bot([1100.0, 20.0, 2400.0])                 # 14 m away
        self.assertFalse(self.hold(b))
        self.assertNotIn("hold_until", b)
        self.assertNotIn("hold_spot_next", b)                # the next spot on its way is not lost to a cooldown
        b["lookout"] = 7
        self.assertFalse(bots._lookout_arrived(b, 7, 1000.0, random.Random(1)))
        self.assertNotIn("lookout", b)

    def test_farther_off_it_holds(self):
        bots._STATE["hold_spawn_cm"] = 2500.0
        self.assertTrue(self.hold(self.bot([1100.0, 20.0, 5000.0])))
        self.assertTrue(self.hold(self.bot(None)))

    def test_off_as_before(self):
        bots._STATE["hold_spawn_cm"] = 0.0
        self.assertTrue(self.hold(self.bot([1100.0, 20.0, 1100.0])))


if __name__ == "__main__":
    unittest.main()
