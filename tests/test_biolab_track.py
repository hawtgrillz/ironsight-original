# SPDX-License-Identifier: AGPL-3.0-only
"""Bio Lab's railway cutting for the bots (Nov 10).

The sight grid had the map's AI navmesh as a floor flat across the cutting,
level with the platforms, while official players walked its bed 60-100 cm
lower (C7 y -83, -101 by the walls). tools/clear_walked_space.py cleared the
solid from 20 to 150 cm above where they stood there and put the path points
on the track at their height."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, sight3d  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"
CUT = (-2650.0, -2250.0, -4900.0, 950.0)       # the bed between the walls (x, z)


def load(name):
    with open(SD / name, encoding="utf-8") as fh:
        return json.load(fh)


@unittest.skipUnless((SD / "map_sight" / "farm.bin").exists(), "no Bio Lab grid")
class BioLabTrack(unittest.TestCase):
    def setUp(self):
        saved_nav, saved_grid = dict(bots._NAV), dict(bots._GRID)
        keys = ("climbs", "sight3d", "map_name")
        saved = {k: bots._STATE.get(k) for k in keys}

        def restore():
            bots._NAV.clear(); bots._NAV.update(saved_nav)
            bots._GRID.clear(); bots._GRID.update(saved_grid)
            for k, v in saved.items():
                bots._STATE[k] = v
        self.addCleanup(restore)
        self.grid = sight3d.grid_for("farm")

    def inside(self, n):
        x0, x1, z0, z1 = CUT
        return x0 <= n[0] <= x1 and z0 <= n[2] <= z1 and n[1] < 100

    def test_no_floor_in_mid_air_over_the_bed(self):
        for z in (-4400, -3400, -2600, -1850, -1200, -600, 0, 500):
            for x in (-2550, -2450, -2350):
                f = self.grid.floor_below(x, 150, z, 400)
                self.assertTrue(f is None or f < -60, (x, z, f))

    def test_path_points_on_the_bed(self):
        nodes = load("map_nav.json")["farm"]["nodes"]
        bed = [n for n in nodes if self.inside(n)]
        self.assertGreaterEqual(len(bed), 10)
        self.assertTrue(all(n[1] <= -70 for n in bed), [n for n in bed if n[1] > -70])

    def test_bots_keep_them(self):
        nav = load("map_nav.json")["farm"]
        bots.set_nav({"nodes": [list(n) for n in nav["nodes"]], "edges": [list(e) for e in nav["edges"]]})
        bots._STATE["climbs"] = {(tuple(r[0:3]), tuple(r[3:6])) for r in load("map_climbs.json")["maps"]["farm"]}
        bots.set_walkgrid(load("map_walkgrid.json").get("farm"))
        bots.set_sight("farm")
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        bed = [i for i, n in enumerate(nodes) if self.inside(n)]
        self.assertGreaterEqual(len(bed), 10)
        self.assertGreater(len(nodes), 520)
        back = [[] for _ in nodes]
        for u, es in enumerate(edges):
            for v in es:
                back[v].append(u)
        for adj in (edges, back):            # in and out of the cutting from anywhere
            seen, queue = {0}, [0]
            for u in queue:
                for v in adj[u]:
                    if v not in seen:
                        seen.add(v)
                        queue.append(v)
            self.assertEqual(len(seen), len(nodes))


if __name__ == "__main__":
    unittest.main()
