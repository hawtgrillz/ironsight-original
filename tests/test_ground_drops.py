# SPDX-License-Identifier: AGPL-3.0-only
"""A drop's low end recorded mid-jump (Dec 18; bots.ground_drop_ends, match setting
"nav_ground_drops", off by default). The one bot_air in 17 main-server bot matches on 13 maps (two servers, Dec 17-18)
was on Mart at (692, 554, -3592), 267 cm up, on the drop from the ledge point (482, 612, -3632) to (793, 433, -3541),
which hangs 146 cm over its floor (287.5): players jumping down were caught in the air. With the setting on, that end
goes onto the floor and a bot on the drop comes down onto it past the ledge."""
from pathlib import Path
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
HAVE = (ROOT / "map_nav.json").exists() and (ROOT / "map_sight").is_dir()
import json  # noqa: E402
# the original copy's settings carry the main servers' path settings (its recorded routes hold this drop)
ORIGINAL = json.loads((ROOT / "original_settings.json").read_text()) if (ROOT / "original_settings.json").exists() else {}
LEDGE, LOW, SPOT = (482, 612, -3632), (793, 433, -3541), (692.0, 554.0, -3592.0)


def load(name, settings):
    s = dict(settings, nav_prune_cache=False)
    lf._NAV_MERGED.clear()
    with mock.patch.object(lf, "match_settings", lambda: s):
        bots.set_extras(s)
        bots.set_nav(lf.map_nav(name))
        bots._STATE["climbs"] = lf.map_climbs(name)
        bots._STATE["map_name"] = name
        bots.set_walkgrid(lf._load_json_cached(lf.WALKGRID_PATH, {}).get(name))
        bots.set_sight(name)
    return ([list(n) for n in bots._NAV["nodes"]], [list(e) for e in bots._NAV["edges"]], bots._STATE["sight3d"],
            list(bots._STATE.get("nav_ground_dropped") or []))


def near(nodes, p, tol=30.0):
    return next((i for i, n in enumerate(nodes) if math.dist(n[:3], p) <= tol), None)


@unittest.skipUnless(HAVE, "no path or sight data here")
class GroundDrops(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.on = load("mart", dict(ORIGINAL, nav_ground_drops=True))
        cls.off = load("mart", dict(ORIGINAL, nav_ground_drops=False))   # main and the original copy have it on
        lf._NAV_MERGED.clear()
        bots.set_walkgrid(None)
        bots.set_nav(None)
        bots._STATE["climbs"] = None
        bots._STATE["map_name"] = None
        bots.set_extras({})

    def test_off_as_before(self):
        nodes, _edges, _grid, dropped = self.off
        self.assertEqual(dropped, [])
        self.assertIsNotNone(near(nodes, LOW))

    def test_on_the_drops_low_end_is_on_its_floor(self):
        nodes, edges, grid, dropped = self.on
        self.assertIsNone(near(nodes, LOW))
        v = near(nodes, (LOW[0], 287.5, LOW[2]))
        u = near(nodes, LEDGE)
        self.assertIsNotNone(v)
        self.assertIn(v, dropped)
        self.assertIn(v, edges[u])                                    # still the drop from the ledge
        self.assertTrue(edges[v])                                     # and a way on from it
        for w in edges[v]:
            self.assertLessEqual(nodes[w][1] - nodes[v][1], bots.CLIMB_MAX_RISE)
        # a bot on the drop at the logged spot's x, z stands on the floor
        with mock.patch.dict(bots._STATE, {"sight3d": grid}):
            y = bots._grounded(SPOT[0], SPOT[1], SPOT[2], nodes[u][1], nodes[v][1])
            self.assertLessEqual(y - bots._audit_floor(grid, [], SPOT[0], SPOT[1], SPOT[2]), 1.0)

    def test_only_the_mid_jump_end_moves(self):
        on, off = self.on[0], self.off[0]
        self.assertEqual(len(on), len(off))
        moved = [i for i in range(len(on)) if on[i][:3] != off[i][:3]]
        self.assertEqual(moved, self.on[3])


if __name__ == "__main__":
    unittest.main()
