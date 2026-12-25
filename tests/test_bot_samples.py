# SPDX-License-Identifier: AGPL-3.0-only
"""Bot snapshots every 10 s during a match (bot_samples.log), Oct 23."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class BotSamples(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = bots.BOT_SAMPLE_PATH
        bots.BOT_SAMPLE_PATH = os.path.join(self.tmp.name, "s.log")
        self.saved = dict(bots._STATE["bots"])
        bots._STATE["bots"].clear()
        bots._STATE["bots"][0x2A20] = {"hp": 40, "team": 1, "pos": [100.0, 5.0, 200.0], "path": [1, 2],
                                       "moving": True, "shot_t": time.monotonic() - 3, "target": 0x4B1}
        bots._STATE["sample_t"] = 0.0
        bots._STATE["live_at"] = time.monotonic() - 30

    def tearDown(self):
        bots.BOT_SAMPLE_PATH = self.path
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved)
        bots._STATE["live_at"] = None
        self.tmp.cleanup()

    def lines(self):
        with open(bots.BOT_SAMPLE_PATH) as fh:
            return [json.loads(x) for x in fh]

    def test_one_line_per_interval(self):
        now = time.monotonic()
        bots._sample_bots(now)
        bots._sample_bots(now + 1)
        bots._sample_bots(now + bots.BOT_SAMPLE_SECONDS + 0.1)
        rows = self.lines()
        self.assertEqual(len(rows), 2)
        b = rows[0]["bots"][0]
        self.assertEqual((b["e"], b["hp"], b["path"], b["tgt"], b["mv"]), (0x2A20, 40, 2, 0x4B1, True))
        self.assertAlmostEqual(b["shot"], 3.0, delta=0.5)
        self.assertGreaterEqual(rows[0]["since_live"], 29)

    def test_combat_tick_samples_even_when_bots_hold_fire(self):
        saved = bots._STATE.get("paused")
        bots._STATE["paused"] = True
        try:
            bots.combat_tick(lambda m: None, lambda m: None, lambda e: None)
        finally:
            bots._STATE["paused"] = saved
        self.assertTrue(self.lines()[0]["paused"])


if __name__ == "__main__":
    unittest.main()
