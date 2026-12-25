# SPDX-License-Identifier: AGPL-3.0-only
"""Bots take lookouts now and then and hold them a while (Nov 11,
Island)."""

from __future__ import annotations

import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"


def load(name):
    with open(SD / name, encoding="utf-8") as fh:
        return json.load(fh)


class Rng:
    """random with fixed answers for the share test and the pick."""
    def __init__(self, r=0.0, pick=None):
        self.r, self.pick = r, pick

    def random(self):
        return self.r

    def choice(self, seq):
        return seq[0] if self.pick is None else self.pick

    def uniform(self, a, b):
        return a


class Lookouts(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        keys = ("heat", "lookouts_memo", "bot_lookouts")
        saved = {k: bots._STATE.get(k) for k in keys}

        def restore():
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            for k, v in saved.items():
                bots._STATE[k] = v
        self.addCleanup(restore)
        bots.set_nav(load("map_nav.json")["island"])
        heat = load("map_heat.json")["maps"]["island"]
        bots._STATE["heat"] = {tuple(int(v) for v in k.split(",")): n for k, n in heat.items()}
        bots._STATE["bot_lookouts"] = True
        bots._STATE["lookouts_memo"] = None

    def test_island_upper_floors_are_lookouts(self):
        nodes = bots._NAV["nodes"]
        pts = bots.lookout_points()
        self.assertGreater(len(pts), 20)
        self.assertGreater(sum(1 for i in pts if nodes[i][1] >= 900), 20)     # the rooftop floors
        self.assertTrue(all(nodes[i][1] > 400 for i in pts))

    def test_a_wandering_bot_is_sent_to_one_and_holds_it(self):
        pts = bots.lookout_points()
        bot = {}
        goal = bots._lookout_goal(bot, Rng(0.0), 5)
        self.assertEqual(goal, pts[0])
        self.assertEqual(bot["lookout"], pts[0])
        self.assertTrue(bots._lookout_arrived(bot, pts[0], 100.0, Rng()))
        self.assertEqual(bot["hold_until"], 100.0 + bots.LOOKOUT_HOLD[0])
        self.assertNotIn("lookout", bot)
        self.assertFalse(bots._lookout_arrived(bot, pts[0], 120.0, Rng()))   # once

    def test_not_always_and_not_elsewhere(self):
        bot = {}
        self.assertEqual(bots._lookout_goal(bot, Rng(0.99), 5), 5)          # most routes as before
        self.assertNotIn("lookout", bot)
        bot["lookout"] = bots.lookout_points()[0]
        self.assertFalse(bots._lookout_arrived(bot, 0, 100.0, Rng()))         # a fight took it elsewhere
        self.assertNotIn("hold_until", bot)

    def test_setting_off(self):
        bots._STATE["bot_lookouts"] = False
        self.assertEqual(bots._lookout_goal({}, Rng(0.0), 5), 5)

    def test_a_map_without_heat_has_none(self):
        bots._STATE["heat"] = None
        bots._STATE["lookouts_memo"] = None
        self.assertEqual(bots.lookout_points(), [])


if __name__ == "__main__":
    unittest.main()
