# SPDX-License-Identifier: AGPL-3.0-only
"""Quick Recovery (skill 90): official healing starts 5.73 s after the last
hit (7.14 without) and goes +1.295 HP a tick (1.04 without); a player Nov 8."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class QuickRecovery(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("regen_hook", "no_regen", "finished", "regen_at", "bots")}
        self.saved_players = dict(bots._PLAYERS)
        bots._PLAYERS.clear()
        bots._STATE.update(no_regen=False, finished=False, regen_at=0.0, bots={})

    def tearDown(self):
        bots._STATE.update(self.saved)
        bots._PLAYERS.clear()
        bots._PLAYERS.update(self.saved_players)

    def test_rates(self):
        bots._STATE["regen_hook"] = lambda e: (0.8, 0.8) if e == 1 else None
        for e in (1, 2):
            bots.reset_player(e)
            bots._PLAYERS[e]["hp"] = 50.0
        self.assertEqual(bots._PLAYERS[1]["regen_rates"], (0.8, 0.8))
        self.assertEqual(bots._PLAYERS[2]["regen_rates"], (1.0, 1.0))
        now = time.monotonic()
        for e in (1, 2):
            bots._LAST_HIT[e] = now - 6.0          # past 5.68 s, not past 7.1 s
        bots.regen_tick(now)
        self.assertAlmostEqual(bots._PLAYERS[1]["hp"], 50.0 + 1.04 / 0.8)
        self.assertEqual(bots._PLAYERS[2]["hp"], 50.0)
        bots._LAST_HIT[2] = now - 8.0
        bots.regen_tick(now + 1.0)
        self.assertAlmostEqual(bots._PLAYERS[2]["hp"], 51.04)

    def test_no_hook(self):
        bots._STATE["regen_hook"] = None
        bots.reset_player(3)
        self.assertEqual(bots._PLAYERS[3]["regen_rates"], (1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
