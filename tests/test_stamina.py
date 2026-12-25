# SPDX-License-Identifier: AGPL-3.0-only
"""Bots sprint in bouts with rests between (Oct 23: full speed 24/7)."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Stamina(unittest.TestCase):
    def run_for(self, seconds, want=True, step=0.05, seed=1):
        rnd = random.Random(seed)
        bot, t, out = {}, 0.0, []
        while t < seconds:
            out.append((t, bots._stamina(bot, t, want, rnd)))
            t += step
        return out

    def bouts(self, out):
        runs, start, gaps, end = [], None, [], None
        for t, s in out:
            if s and start is None:
                start = t
                if end is not None:
                    gaps.append(t - end)
            if not s and start is not None:
                runs.append(t - start)
                start, end = None, t
        return runs, gaps

    def test_never_sprints_long(self):
        runs, gaps = self.bouts(self.run_for(600))
        self.assertGreater(len(runs), 50)
        self.assertLessEqual(max(runs), bots.SPRINT_LONG_BOUT[1] + 0.1)
        self.assertGreaterEqual(min(gaps), bots.SPRINT_REST_SECONDS[0] - 0.1)

    def test_sprints_most_of_a_long_calm_route_but_not_all(self):
        share = sum(s for _, s in self.run_for(600)) / len(self.run_for(600))
        self.assertTrue(0.4 < share < 0.85, share)

    def test_no_sprint_when_not_wanted(self):
        self.assertFalse(any(s for _, s in self.run_for(30, want=False)))

    def test_stops_when_an_enemy_shows_up(self):
        rnd, bot = random.Random(2), {}
        self.assertTrue(bots._stamina(bot, 0.0, True, rnd))
        self.assertFalse(bots._stamina(bot, 0.5, False, rnd))
        self.assertFalse(bots._stamina(bot, 0.6, True, rnd))     # resting


if __name__ == "__main__":
    unittest.main()
