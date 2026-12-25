# SPDX-License-Identifier: AGPL-3.0-only
"""Jump layers in the bots' paths (bots.prune_air_layer, map_nav.json
"airborne" from tools/nav_air_layer.py): Nov 12, a player, on Dam a bot
stood in the air beside a box truck. Where the official players hopped a
lot, their mid-jump positions made a second layer of path points ~85 cm
over the floor; those points go at load."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, sight3d  # noqa: E402

NAV = Path(__file__).resolve().parent.parent / "sightline_dev" / "map_nav.json"


class AirLayer(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))
        had = "nav_air_prune" in bots._STATE
        old = bots._STATE.get("nav_air_prune")
        self.addCleanup(lambda: bots._STATE.__setitem__("nav_air_prune", old) if had
                        else bots._STATE.pop("nav_air_prune", None))
        bots._STATE["nav_air_prune"] = True

    def test_listed_points_go_and_the_numbering_follows(self):
        # a floor line 0-1-2-3, a jump layer 4-5 over 1 and 2, and 6 only
        # reached through the jump layer
        nodes = [[0, 0, 0], [200, 0, 0], [400, 0, 0], [600, 0, 0], [200, 85, 0], [400, 85, 0], [400, 85, 300]]
        edges = [[1], [0, 2, 4], [1, 3, 5], [2], [1, 5], [2, 4, 6], [5]]
        graph = {"nodes": nodes, "edges": edges, "airborne": [4, 5], "grounded": [3, 6]}
        bots.set_nav(graph)
        self.assertEqual(bots.prune_air_layer(), 3)          # 4, 5 and 6 (cut off with them)
        self.assertEqual(bots._NAV["nodes"], [[0, 0, 0], [200, 0, 0], [400, 0, 0], [600, 0, 0]])
        self.assertEqual(bots._NAV["edges"], [[1], [0, 2], [1, 3], [2]])
        self.assertEqual(bots._NAV["grounded"], [3])
        self.assertEqual(bots.prune_air_layer(), 0)          # done once
        # the loaded graph stays as it was
        self.assertEqual(len(graph["nodes"]), 7)
        self.assertEqual(graph["airborne"], [4, 5])

    def test_a_part_of_its_own_stays(self):
        # 0-1-2 with 3 listed in the middle of 2-3-4; 5-6 a part of its own
        # in the file (Oceanfront's ship deck): it stays
        nodes = [[0, 0, 0], [200, 0, 0], [400, 0, 0], [600, 85, 0], [800, 0, 0], [0, 0, 900], [200, 0, 900]]
        edges = [[1], [0, 2], [1, 3], [2, 4], [3], [6], [5]]
        bots.set_nav({"nodes": nodes, "edges": edges, "airborne": [3]})
        self.assertEqual(bots.prune_air_layer(), 2)          # 3, and 4 cut off with it
        self.assertEqual(bots._NAV["nodes"], [[0, 0, 0], [200, 0, 0], [400, 0, 0], [0, 0, 900], [200, 0, 900]])
        self.assertEqual(bots._NAV["edges"], [[1], [0, 2], [1], [4], [3]])

    def test_setting_off_keeps_them(self):
        bots._STATE["nav_air_prune"] = False
        bots.set_nav({"nodes": [[0, 0, 0], [0, 85, 0]], "edges": [[1], [0]], "airborne": [1]})
        self.assertEqual(bots.prune_air_layer(), 0)
        self.assertEqual(len(bots._NAV["nodes"]), 2)

    def test_dams_truck_layer_goes(self):
        with open(NAV, encoding="utf-8") as fh:
            nav = json.load(fh)["dam"]
        before = len(nav["nodes"])
        self.assertGreater(len(nav.get("airborne") or ()), 400)
        bots.set_nav(nav)
        removed = bots.prune_air_layer()
        # only they go: the points that were the only way to a part of the
        # map stayed off the list (tools/nav_air_layer.keep_bridges)
        self.assertEqual(removed, len(nav["airborne"]))
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        self.assertEqual(len(nodes), before - removed)
        self.assertTrue(all(0 <= v < len(nodes) for es in edges for v in es))
        # the layer by the box truck on the NAF side where [BOT] Bear floated
        # (the clip: 483-488 over a road at ~400)
        for x, y, z in ((78, 486, 3705), (40, 468, 3868), (-129, 486, 3891), (-297, 484, 3898)):
            self.assertFalse([n for n in nodes if abs(n[0] - x) < 30 and abs(n[2] - z) < 30 and abs(n[1] - y) < 30],
                             (x, y, z))
        # the road under it stays
        self.assertTrue(any(abs(n[0] + 125) < 60 and abs(n[2] - 3883) < 60 and abs(n[1] - 399) < 20 for n in nodes))
        # and the rest still prunes as before
        g = sight3d.grid_for("dam")
        self.assertGreater(bots.prune_floating(g), 0)

    def test_maps_without_a_layer_untouched(self):
        with open(NAV, encoding="utf-8") as fh:
            allnav = json.load(fh)
        for name in ("airport", "rust", "station", "tower", "mart"):
            self.assertFalse(allnav[name].get("airborne"), name)
            bots.set_nav(allnav[name])
            self.assertEqual(bots.prune_air_layer(), 0, name)


if __name__ == "__main__":
    unittest.main()
