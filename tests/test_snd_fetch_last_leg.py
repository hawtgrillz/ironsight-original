# SPDX-License-Identifier: AGPL-3.0-only
"""Bots take the bomb where it lies off their paths (Dec 21; "snd_fetch_last_leg"): on Oceanfront, Broadcast
and Station the bomb's own spot is 2.5-5 m from every path point, past snd.FETCH_END_RADIUS, so the bot sent for it
stood beside it for the rest of the round."""
from pathlib import Path
import math
import struct
import json
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import snd, bots, sight3d  # noqa: E402
from tests.test_snd_bomb_fetch import Fetch as _Fetch  # noqa: E402
from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

MAPS = {"oceanfront": 1007, "broadcast": 1013, "station": 1024}


class LastLeg(unittest.TestCase):
    def setUp(self):
        _Fetch.setUp(self)
        saved = {k: bots._STATE.get(k) for k in ("snd_fetch_last_leg",)}
        self.addCleanup(bots._STATE.update, saved)
        bots._STATE["snd_bomb_fetch"] = True
        snd._roles()
        self.bot = bots._STATE["bots"][0x2003]
        self.bot.update(pos=[self.pos[0] + 400.0, self.pos[1], self.pos[2]], path=[])

    def plant_tick(self, clear):
        with mock.patch.object(bots, "_knife_leg_ok", lambda a, b: clear):
            snd._bot_plant(time.monotonic())
        return snd.S["carrier"]

    def test_off_it_stands_there(self):
        bots._STATE["snd_fetch_last_leg"] = False
        self.assertIsNone(self.plant_tick(True))
        self.assertIsNone(self.plant_tick(False))

    def test_a_clear_way_is_walked_first(self):
        bots._STATE["snd_fetch_last_leg"] = True
        self.assertIsNone(self.plant_tick(True))              # not from 4 m: it walks on
        self.bot["pos"] = [self.pos[0] + 60.0, self.pos[1], self.pos[2]]
        self.assertEqual(self.plant_tick(True), 0x2003)

    def test_no_clear_way_takes_it_from_the_route_s_end(self):
        bots._STATE["snd_fetch_last_leg"] = True
        self.bot["path"] = [1]
        self.assertIsNone(self.plant_tick(False))             # still on its way
        self.bot["path"] = []
        self.assertEqual(self.plant_tick(False), 0x2003)


class TheThreeMaps(unittest.TestCase):
    def test_from_the_nearest_path_point_to_the_bomb(self):
        """On each of the three the bot ends within a player's reach of the bomb, or has no clear way and takes it."""
        doc = json.loads(Path(snd.__file__).with_name("snd_maps.json").read_text(encoding="utf-8"))
        doc = doc.get("maps", doc)
        saved = {k: bots._STATE.get(k) for k in ("sight3d", "snd_fetch_last_leg")}
        self.addCleanup(bots._STATE.update, saved)
        for name, mid in MAPS.items():
            grid = sight3d.grid_for(name)
            if grid is None:
                self.skipTest("no sight grid here")
            bots._STATE["sight3d"] = grid
            bomb = [float(v) for v in struct.unpack("<hhh", bytes.fromhex(doc[str(mid)]["bomb"][:12]))]
            near = min((n for n in lf.map_nav(name)["nodes"] if abs(n[1] - bomb[1]) <= 250.0),
                       key=lambda n: math.hypot(n[0] - bomb[0], n[2] - bomb[2]))
            bot = {"pos": list(near[:3]), "path": [], "focus": bomb, "focus_radius": snd.FETCH_GOAL_RADIUS}
            gap = math.hypot(near[0] - bomb[0], near[2] - bomb[2])
            self.assertGreater(gap, snd.FETCH_END_RADIUS, name)
            self.assertLessEqual(gap, snd.FETCH_BLOCKED_RADIUS, name)
            if bots.bomb_leg_ok(bot):
                for _ in range(40):
                    bots._knife_leg_step(bot, bomb, 0.1, stop=bots.BOMB_LEG_STOP_CM)
                self.assertLessEqual(snd._dist2(bot["pos"], bomb), snd.FETCH_RADIUS, name)


if __name__ == "__main__":
    unittest.main()
