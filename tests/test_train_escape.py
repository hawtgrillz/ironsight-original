# SPDX-License-Identifier: AGPL-3.0-only
"""Bots get off the track when a train comes (Nov 10, Bio Lab
Secure Point). A bot already on the track kept going along its
path, and Bio Lab's cutting is a corridor (its path points run along the
track); one fighting there didn't move at all. bots._escape_hazard sends it
to the nearest path point out of the train's way."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, hazards, sight3d  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"
BIOLAB = 1015
TRACK_X, TRACK_HALF = hazards.HAZARDS[BIOLAB][0]["track"]


def load(name):
    with open(SD / name, encoding="utf-8") as fh:
        return json.load(fh)


@unittest.skipUnless((SD / "map_sight" / "farm.bin").exists(), "no Bio Lab grid")
class TrainEscape(unittest.TestCase):
    def setUp(self):
        saved_nav, saved_grid = dict(bots._NAV), dict(bots._GRID)
        keys = ("climbs", "sight3d", "danger_hook", "live_at", "finished", "paused", "hazard_escape")
        saved = {k: bots._STATE.get(k) for k in keys}
        saved_hz = dict(hazards._S)

        def restore():
            bots._NAV.clear(); bots._NAV.update(saved_nav)
            bots._GRID.clear(); bots._GRID.update(saved_grid)
            for k, v in saved.items():
                bots._STATE[k] = v
            hazards._S.clear(); hazards._S.update(saved_hz)
        self.addCleanup(restore)
        nav = load("map_nav.json")["farm"]
        bots.set_nav({"nodes": [list(n) for n in nav["nodes"]], "edges": [list(e) for e in nav["edges"]]})
        bots._STATE["climbs"] = {(tuple(r[0:3]), tuple(r[3:6])) for r in load("map_climbs.json")["maps"]["farm"]}
        bots.set_walkgrid(load("map_walkgrid.json").get("farm"))
        bots.set_sight("farm")
        bots._STATE.update(live_at=0.0, finished=False, paused=False, hazard_escape=True)
        self.clock = [1000.0]
        # the train came in 14 s ago: its front reaches z -2,000 about 2 s from now
        hazards._S.clear()
        hazards._S.update({"map": BIOLAB, "on": {0: {"start": self.clock[0] - 14.0, "until": self.clock[0] + 92.0,
                                                     "next": self.clock[0]}}, "cloud": {}})
        bots._STATE["danger_hook"] = lambda p: hazards.danger_soon(BIOLAB, p, self.clock[0])

    def bot(self, pos, path):
        return {"pos": list(pos), "path": list(path), "last": self.clock[0], "yaw": 0, "hp": 100}

    def run_bot(self, bot, fighting=False, seconds=2.0):
        dt = 0.1
        for _ in range(int(seconds / dt)):
            self.clock[0] += dt
            if not bots._escape_hazard(bot, self.clock[0]) and not fighting:
                bots._advance(bot, self.clock[0])
            # what the train does to it
            p = bot["pos"]
            for h in hazards.HAZARDS[BIOLAB]:
                st = hazards._S["on"][0]
                z = hazards.anim_z(h["anim"], self.clock[0] - st["start"])
                if z is None or abs(p[0] - TRACK_X) > TRACK_HALF:
                    continue
                if any(abs(p[2] - (zc - z)) <= zh for zc, zh in h["cars"]):
                    return False
        return True

    def test_the_danger_is_real(self):
        self.assertTrue(bots._STATE["danger_hook"]([-2450.0, -83.0, -2000.0]))

    def test_walking_along_the_track_it_steps_off(self):
        nodes = bots._NAV["nodes"]
        # a path point further along the cutting, toward the train
        ahead = min((i for i, n in enumerate(nodes) if abs(n[0] - TRACK_X) < 150 and n[1] < 0 and n[2] > -1500),
                    key=lambda i: abs(nodes[i][2] + 1200))
        b = self.bot([-2450.0, -83.0, -2000.0], [ahead])
        self.assertTrue(self.run_bot(b))
        self.assertGreater(abs(b["pos"][0] - TRACK_X), TRACK_HALF)
        self.assertFalse(bots._STATE["danger_hook"](b["pos"]))

    def test_a_fighting_bot_on_the_track_steps_off(self):
        b = self.bot([-2400.0, -83.0, -2000.0], [])
        b["target"] = 5
        self.assertTrue(self.run_bot(b, fighting=True))

    def test_old_way_stays_on(self):
        bots._STATE["hazard_escape"] = False
        b = self.bot([-2400.0, -83.0, -2000.0], [])
        self.assertFalse(self.run_bot(b, fighting=True, seconds=4.0))


if __name__ == "__main__":
    unittest.main()
