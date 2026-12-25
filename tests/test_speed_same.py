# SPDX-License-Identifier: AGPL-3.0-only
"""The hot paths made cheaper on Dec 24 answer as before."""
import json
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, hazards, login_flow as lf, sight3d  # noqa: E402

HERE = os.path.dirname(lf.__file__)


class Columns(unittest.TestCase):
    def test_as_the_whole_sight_line(self):
        g = sight3d.part_for(hazards.SHIPS[1007]["sailing"])
        if g is None:
            self.skipTest("no grid here")
        rng, solid = random.Random(3), 0
        for n in range(20000):
            x, y, z = (o + rng.uniform(-60.0, s * g.v + 60.0) for o, s in ((g.ox, g.sx), (g.oy, g.sy), (g.oz, g.sz)))
            if n % 4 == 0:                     # on the voxels' own edges too
                x, y, z = (o + round((v - o) / g.v) * g.v for o, v in ((g.ox, x), (g.oy, y), (g.oz, z)))
            up = rng.choice((120.0, 37.0, 10.0))
            want = g.clear((x, y, z), (x, y + up, z), 0.0, 0.0)
            self.assertEqual(g.column_clear(x, z, y, y + up), want, (x, y, z, up))
            solid += not want
        self.assertGreater(solid, 100)


class ShipLane(unittest.TestCase):
    def test_a_point_is_in_it_as_the_hulls_grid_says(self):
        g = sight3d.part_for(hazards.SHIPS[1007]["sailing"])
        if g is None:
            self.skipTest("no grid here")
        with open(os.path.join(HERE, "map_nav.json"), encoding="utf-8") as fh:
            nav = json.load(fh)
        nodes = next(v for k, v in nav.items() if "ocean" in k.lower())["nodes"]
        m = hazards.SHIP_LANE_MARGIN_CM
        with mock.patch.object(hazards, "ship_time", lambda mp, now=None: now), \
                mock.patch.dict(hazards._ship_links_cache, {}, clear=True):
            for t in (12.0, 30.2, 45.7, 60.1):
                lane = hazards.ship_lane_nodes(1007, nodes, t)
                want = set()
                for k in range(int(hazards.SHIP_LANE_AHEAD_S) + 1):
                    run = hazards.anim_z(hazards.SHIPS[1007]["run"], t + k)
                    if run is None:
                        run = float(hazards.ANIMS[hazards.SHIPS[1007]["run"]]["z"][-1])
                    w = hazards.Shifted(g, run)
                    for i, (x, y, z) in enumerate(nodes):
                        if i not in want and g.oy - 200.0 <= y <= g.oy + g.by * g.v * g.k and any(
                                not w.clear((x + a, y + 40.0, z + b), (x + a, y + 160.0, z + b), 0.0, 0.0)
                                for a, b in ((0, 0), (m, 0), (-m, 0), (0, m), (0, -m))):
                            want.add(i)
                self.assertEqual(lane, want, t)


class LoadoutOnce(unittest.TestCase):
    def setUp(self):
        self.built = 0

        def build(d):
            self.built += 1
            return b"block %d" % self.built
        for p in (mock.patch.object(lf, "build_loadout_block", build), mock.patch.object(lf, "_recorded_block", dict),
                  mock.patch.object(lf, "_life_of", lambda d, aid, lo=None: d)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lf._blocks_once, False)

    def test_once_while_a_hit_is_answered(self):
        lf._blocks_once(True)
        self.assertEqual({lf.loadout_block(1) for _ in range(5)}, {b"block 1"})
        self.assertNotEqual(lf.loadout_block(2), b"block 1")
        self.assertNotEqual(lf.loadout_block(1, 3), b"block 1")
        lf._blocks_once(False)
        self.assertEqual(lf.loadout_block(1), b"block 4")
        self.assertEqual(lf.loadout_block(1), b"block 5")

    def test_a_write_starts_over(self):
        lf._blocks_once(True)
        first = lf.loadout_block(1)
        with mock.patch.object(lf, "_write_json_atomic", lambda *a: None), \
                mock.patch.object(lf, "_json_cache_store", lambda *a: None):
            lf._write_equips({})
        self.assertNotEqual(lf.loadout_block(1), first)


class DropPaths(unittest.TestCase):
    def test_with_the_points_given(self):
        links = {(1, 2), (5, 6)}
        for into in (None, {2, 6}):
            with mock.patch.dict(bots._STATE, {"bots": {1: {"path": [0, 1, 2], "pos": [0, 0, 0]},
                                                       2: {"path": [3, 4], "pos": [0, 0, 0]}}}):
                self.assertEqual(bots.drop_paths_through(links, into), 1)
                self.assertEqual(bots._STATE["bots"][1]["path"], [])


if __name__ == "__main__":
    unittest.main()
