# SPDX-License-Identifier: AGPL-3.0-only
"""Where each bot kill was shot from (Nov 9: bots
firing through walls on Oceanfront and Cruise, with nothing in the regions'
logs to trace a reported kill by)."""
import os
import random
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

bots = lf.bots
VICTIM = 0x4E7             # not the 0x4B1 other tests use


class BotKillLine(BotCase):
    def setUp(self):
        super().setUp()
        self.saved_hook = bots._STATE.get("kill_hook")
        self.addCleanup(bots._STATE.__setitem__, "kill_hook", self.saved_hook)
        self.saved_sight = bots._STATE.get("sight3d")
        self.addCleanup(bots._STATE.__setitem__, "sight3d", self.saved_sight)
        bots._STATE["sight3d"] = None
        # the kill arms a respawn and notes the damage: none of it may reach
        # later tests (a respawn renames the player's entity)
        timers = list(bots._STATE.get("timers") or [])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))
        self.addCleanup(bots._DAMAGE.pop, VICTIM, None)
        self.addCleanup(bots._LAST_HIT.pop, VICTIM, None)
        score = dict(bots._STATE.get("score") or {})
        self.addCleanup(lambda: bots._STATE.__setitem__("score", score))

    def test_a_killing_shot_goes_to_the_hook(self):
        got = []
        bots._STATE["kill_hook"] = got.extend
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        b["next_shot"] = 0
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[VICTIM] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 1}
        with mock.patch.object(random, "random", lambda: 0.0):
            for _ in range(3):
                bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
                b["next_shot"] = 0
                if got:
                    break
        self.assertEqual(len(got), 1)
        bot, victim, eye, aim, part, gun = got[0]
        self.assertEqual((bot, victim), (0x2001, VICTIM))
        self.assertEqual(tuple(eye), (0, bots.EYE_HEIGHT, 0))
        self.assertEqual((aim[0], aim[2]), (0, 1000))
        self.assertTrue(bots._PLAYERS[VICTIM]["dead"])

    def test_logged_with_what_the_grid_says(self):
        logged = []
        self.addCleanup(setattr, lf, "_log_event", lf._log_event)
        lf._log_event = lambda ev, **f: logged.append((ev, f))
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}

        class Wall:
            def clear(self, a, b, sa, sb):
                return False
        bots._STATE["sight3d"] = Wall()
        lf._bot_kills_log([(0x2001, VICTIM, (10.4, 150.0, 0.0), (0.0, 120.0, 1000.0), 2, 1)])
        (ev, f), = logged
        self.assertEqual(ev, "bot_kill")
        self.assertEqual((f["bot"], f["victim"], f["part"], f["gun"]), (0x2001, VICTIM, 2, 1))
        self.assertEqual(f["eye"], [10, 150, 0])
        self.assertEqual(f["aim"], [0, 120, 1000])
        self.assertFalse(f["grid0"])
        self.assertIn("mover", f)
        lf.match_settings = lambda: {"log_bot_kills": False}
        lf._bot_kills_log([(0x2001, VICTIM, (0, 150, 0), (0, 120, 1000), 2, 1)])
        self.assertEqual(len(logged), 1)


if __name__ == "__main__":
    unittest.main()
