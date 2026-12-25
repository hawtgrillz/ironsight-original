# SPDX-License-Identifier: AGPL-3.0-only
"""Bot nav points in the open air (bots.prune_floating): the official players
stood there only riding Dam's crane platforms over the water, and bots walked
the swing in the air (Oct 30)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, sight3d  # noqa: E402

NAV = Path(__file__).resolve().parent.parent / "sightline_dev" / "map_nav.json"


class Floating(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))
        with open(NAV, encoding="utf-8") as fh:
            self.nav = json.load(fh)

    def test_dams_crane_rides_go(self):
        g = sight3d.grid_for("dam")
        before = len(self.nav["dam"]["nodes"])
        bots.set_nav(self.nav["dam"])
        removed = bots.prune_floating(g)
        self.assertGreater(removed, 80)
        self.assertLess(removed, 200)
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        self.assertEqual(len(nodes), before - removed)
        self.assertFalse(any(bots._floating(g, n) for n in nodes))
        self.assertTrue(all(0 <= v < len(nodes) for es in edges for v in es))
        # one connected whole
        seen, queue = {0}, [0]
        for u in queue:
            for v in edges[u]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        self.assertEqual(len(seen), len(nodes))
        # the file as loaded stays as it was (the next match prunes again)
        self.assertEqual(len(self.nav["dam"]["nodes"]), before)
        # the points along the swing over the water (-4500, 200, -1300)
        self.assertFalse(any(abs(n[0] + 4537) < 100 and abs(n[2] + 1300) < 100 and n[1] < 400 for n in nodes))

    def test_other_maps_untouched(self):
        for name in ("ironwork", "station", "oceanfront", "tower", "paloo"):
            bots.set_nav(self.nav[name])
            self.assertEqual(bots.prune_floating(sight3d.grid_for(name)), 0, name)


if __name__ == "__main__":
    unittest.main()
