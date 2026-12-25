# SPDX-License-Identifier: AGPL-3.0-only
"""A bot holds on to the enemy it was fighting for a moment after losing sight (Nov 25, CTF clip: each time they ducked behind a box or peeked, the bot took a new reaction time, then
wandered off to where they'd been instead of the flag). Match setting "bot_target_hold"."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER = 0x2001, 0x4B1


class Hold(BotCase):
    def setUp(self):
        super().setUp()
        if "bot_target_hold" in bots._STATE:
            self.addCleanup(bots._STATE.__setitem__, "bot_target_hold", bots._STATE["bot_target_hold"])
        else:
            self.addCleanup(bots._STATE.pop, "bot_target_hold", None)
        bots._STATE["bot_target_hold"] = True
        self.b = make_bot(BOT, 0, (0, 0, 0), yaw=0)
        bots._STATE["bots"] = {BOT: self.b}
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}

    def tick(self, visible):
        shots = []
        with mock.patch.object(bots, "_sees", return_value=visible):
            bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        return [m for m in shots if m[:1] == b"\xf1"]

    def test_a_peek_gets_no_new_reaction_time(self):
        self.tick(True)                                      # sees them: reaction time
        self.b["next_shot"] = 0                              # over
        self.tick(False)                                     # they duck
        self.assertEqual(self.b["held"][0], PLAYER)
        self.tick(False)                                     # still watching the spot
        self.assertIn("held", self.b)
        self.assertTrue(self.tick(True))                     # they peek again: it fires at once

    def test_without_the_setting_a_new_reaction(self):
        bots._STATE["bot_target_hold"] = False
        self.tick(True)
        self.b["next_shot"] = 0
        self.tick(False)
        self.assertFalse(self.tick(True))                    # a new reaction time first
        self.assertGreater(self.b["next_shot"], time.monotonic() + 0.1)

    def test_the_hold_runs_out(self):
        self.tick(True)
        self.b["next_shot"] = 0
        self.tick(False)
        self.b["held"] = (PLAYER, time.monotonic() - bots.TARGET_HOLD_SECONDS - 0.1, [0, 0, 1000])
        self.tick(False)
        self.assertNotIn("held", self.b)
        self.assertFalse(self.tick(True))
        self.assertGreater(self.b["next_shot"], time.monotonic() + 0.1)


if __name__ == "__main__":
    unittest.main()
