# SPDX-License-Identifier: AGPL-3.0-only
"""Rust's rocky hill for the bots (Nov 10). tools/rust_hill_nav.py added path points where official
players stood on the hill and its slope, the launch up its south-west end,
and the climbs and kept links the server's own pruning needs to keep them."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, sight3d  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"


def load(name):
    with open(SD / name, encoding="utf-8") as fh:
        return json.load(fh)


class RustHill(unittest.TestCase):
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
        self.nav = load("map_nav.json")["rust"]
        climbs = load("map_climbs.json")["maps"]["rust"]
        bots.set_nav(self.nav)
        bots._STATE["climbs"] = {(tuple(r[0:3]), tuple(r[3:6])) for r in climbs}
        bots.set_walkgrid(load("map_walkgrid.json").get("rust"))
        bots.set_sight("rust")

    def test_the_hill_is_on_the_bots_paths(self):
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        top = [i for i, n in enumerate(nodes) if n[1] > 1600 and -700 < n[0] < 1700 and -4900 < n[2] < -1300]
        self.assertGreater(len(top), 80)
        # reachable from the yard and back: one strongly connected graph
        yard = next(i for i, n in enumerate(nodes) if abs(n[1] - 700) < 100)
        seen, queue = {yard}, [yard]
        for u in queue:
            for v in edges[u]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        self.assertTrue(set(top) <= seen)
        back = [[] for _ in nodes]
        for u, es in enumerate(edges):
            for v in es:
                back[v].append(u)
        seen, queue = {yard}, [yard]
        for u in queue:
            for v in back[u]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        self.assertTrue(set(top) <= seen)

    def test_up_by_the_launch_only(self):
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        ups = [(nodes[a], nodes[b]) for a, es in enumerate(edges) for b in es if nodes[b][1] - nodes[a][1] > 400]
        self.assertTrue(ups)
        for a, b in ups:          # all from the launch at the south-west end
            self.assertLess(abs(a[0] + 120), 60)
            self.assertLess(abs(a[2] + 4555), 60)

    def test_r0361_air_points_go_with_the_setting(self):
        # [BOT] Mason's spots in a player's video: the launch's top (yard floor
        # 1,175 under it) and the ridge where they shot from (floor 1,400)
        grid = sight3d.grid_for("rust")
        if grid is None:
            self.skipTest("no sight grid for rust")
        had = "grounded_max_drop" in bots._STATE
        old = bots._STATE.get("grounded_max_drop")
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))
        self.addCleanup(lambda: bots._STATE.__setitem__("grounded_max_drop", old) if had
                        else bots._STATE.pop("grounded_max_drop", None))
        bots._STATE["grounded_max_drop"] = 200.0
        bots.set_nav(json.loads(json.dumps(self.nav)))
        bots.prune_air_layer()
        bots.prune_floating(grid)
        nodes = bots._NAV["nodes"]
        near = lambda x, z: [n for n in nodes if abs(n[0] - x) < 120 and abs(n[2] - z) < 120 and n[1] > 1600]
        self.assertEqual(near(-148, -4347), [])
        self.assertEqual(near(541, -4094), [])
        self.assertGreater(len(nodes), 700)                    # the rest of the map stays

    def test_other_points_unchanged(self):
        old = self.nav["rust_hill"]["first"]
        self.assertEqual(old, 671)
        self.assertEqual(self.nav["grounded"], list(range(old, len(self.nav["nodes"]))))


class PruneOptions(unittest.TestCase):
    class Grid:
        """solid everywhere between y 200 and 300, floor at 0"""
        v, k, ox, oy, oz = 12.5, 8, -1000.0, -1000.0, -1000.0

        def floor_below(self, x, y, z, drop):
            return 0.0 if 0 <= y <= drop else None

        def clear(self, a, b, *r):
            return not (min(a[1], b[1]) < 300 and max(a[1], b[1]) > 200)

        def solid_at(self, p):
            return 200 < p[1] < 300

        def block_solid(self, *a):
            return False

    def setUp(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))

    def test_grounded_points_are_not_floating(self):
        g = self.Grid()
        graph = {"nodes": [[0, 0, 0], [100, 0, 0], [200, 900, 0]], "edges": [[1], [0, 2], [1]]}
        bots.set_nav(dict(graph))
        with unittest.mock.patch.object(bots, "_floating", lambda grid, n: n[1] > 500):
            self.assertEqual(bots.prune_floating(g), 1)
            bots.set_nav(dict(graph, grounded=[2]))
            self.assertEqual(bots.prune_floating(g), 0)

    def test_high_grounded_points_go(self):
        # Nov 26, a player: a bot on a hill point 5.8 m over the grid's
        # floor stood in the open air. "nav_grounded_max_drop" takes such
        # points out, even with something solid near them.
        g = self.Grid()
        graph = {"nodes": [[0, 0, 0], [100, 0, 0], [200, 150, 0], [300, 900, 0]],
                 "edges": [[1], [0, 2], [1, 3], [2]], "grounded": [2, 3]}
        had = "grounded_max_drop" in bots._STATE
        old = bots._STATE.get("grounded_max_drop")
        self.addCleanup(lambda: bots._STATE.__setitem__("grounded_max_drop", old) if had
                        else bots._STATE.pop("grounded_max_drop", None))
        with unittest.mock.patch.object(bots, "_floating", lambda grid, n: False):
            bots._STATE["grounded_max_drop"] = 0.0
            bots.set_nav(json.loads(json.dumps(graph)))
            self.assertEqual(bots.prune_floating(g), 0)            # as before
            bots._STATE["grounded_max_drop"] = 200.0
            bots.set_nav(json.loads(json.dumps(graph)))
            self.assertEqual(bots.prune_floating(g), 1)
            self.assertEqual(bots._NAV["nodes"], [[0, 0, 0], [100, 0, 0], [200, 150, 0]])

    def test_settings_reach_the_bots(self):
        had = "grounded_max_drop" in bots._STATE
        old = bots._STATE.get("grounded_max_drop")
        self.addCleanup(lambda: bots._STATE.__setitem__("grounded_max_drop", old) if had
                        else bots._STATE.pop("grounded_max_drop", None))
        saved, extras = dict(bots._STATE), dict(bots.EXTRAS)

        def restore():
            bots.EXTRAS.clear(); bots.EXTRAS.update(extras)
            for k in list(bots._STATE):
                if k not in saved:
                    bots._STATE.pop(k)
            bots._STATE.update(saved)
        self.addCleanup(restore)
        bots.set_extras({"nav_grounded_max_drop": 200})
        self.assertEqual(bots._STATE["grounded_max_drop"], 200.0)
        bots.set_extras({})
        self.assertEqual(bots._STATE["grounded_max_drop"], 0.0)

    def test_kept_links_survive_the_wall_check(self):
        g = self.Grid()
        graph = {"nodes": [[0, 0, 0], [0, 500, 50], [400, 0, 0], [400, 500, 50]],
                 "edges": [[1, 2], [0, 3], [0, 3], [1, 2]]}
        bots.set_nav(dict(graph))
        bots.prune_nav(g)
        self.assertNotIn(1, bots._NAV["edges"][0])          # through the solid layer, another way round
        bots.set_nav(dict(graph, keep_links=[[0, 0, 0, 0, 500, 50]]))
        bots.prune_nav(g)
        self.assertIn(1, bots._NAV["edges"][0])


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
