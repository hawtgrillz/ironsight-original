# SPDX-License-Identifier: AGPL-3.0-only
"""Assist Expert (perk 87, "When you make an assist, you gain double
Contribution Points"): an assist worth 100, not 50 (Oct 26)."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

KILLER, HELPER, VICTIM = 0x2101, 0x2102, 0x2103


class AssistExpert(BotCase):
    def setUp(self):
        super().setUp()
        bots._STATE["bots"] = {KILLER: make_bot(KILLER, 1, (0, 0, 0)), HELPER: make_bot(HELPER, 1, (0, 0, 100)),
                               VICTIM: make_bot(VICTIM, 0, (0, 0, 900))}
        for e, b in bots._STATE["bots"].items():
            b["id"] = struct.pack("<I", e + 0x100)
        self.saved_stats = dict(bots._STATS)
        self.saved_hook = bots._STATE.get("assist_rate_hook")
        self.saved_has = login_flow._has_perk

    def tearDown(self):
        bots._STATS.clear()
        bots._STATS.update(self.saved_stats)
        bots._STATE["assist_rate_hook"] = self.saved_hook
        login_flow._has_perk = self.saved_has
        super().tearDown()

    def assist_points(self, perk):
        login_flow._has_perk = lambda e, p: perk and e == HELPER and p == 87
        bots._STATE["assist_rate_hook"] = login_flow.assist_rate
        bots._STATS.pop(bots._stat_key(HELPER), None)
        bots.note_damage(VICTIM, HELPER)
        bots.kill_msgs(VICTIM, KILLER, 1)
        return bots._STATS[bots._stat_key(HELPER)]["score"]

    def test_double_with_the_perk(self):
        self.assertEqual(self.assist_points(True), 100)

    def test_fifty_without(self):
        self.assertEqual(self.assist_points(False), 50)


if __name__ == "__main__":
    unittest.main()
