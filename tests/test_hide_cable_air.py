# SPDX-License-Identifier: AGPL-3.0-only
"""Hide (Discovery)'s cable cars and the bots (Dec 17, the 100% list "Hide: bots and the cable cars": "Bots avoid
floating over empty air"). The players' tracks (map_nav_extra.json) rode both cars: 211 links of Hide's file graph
cross open air along the cables. The load's checks (bots.prune_floating, Dec 15: added points with no floor within
1.5 m and links to them over open air) take every one out, so no bot path leads off a platform along a cable, car
there or not. This keeps it that way, on both versions' settings: no loaded point over open air, and no loaded link
over open air within 4 m of where a cable line met the ground (the two links over open air left on Hide are 4-6 m
from any, at the map's south edge)."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
DROP = 150.0            # bots.EXTRA_FLOAT_DROP
NEAR = 400.0            # cm from a cable line's ground end


def _air_link(grid, a, b) -> bool:
    L = math.dist(a[:3], b[:3])
    s = 40.0
    while s <= L - 40.0:
        f = s / L
        if bots._no_floor(grid, *(a[i] + f * (b[i] - a[i]) for i in range(3)), DROP):
            return True
        s += 50.0
    return False


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "hide.bin").exists(), "no Hide data")
class HideCableAir(unittest.TestCase):
    def tearDown(self):
        lf._NAV_MERGED.clear()
        bots.set_walkgrid(None)
        bots.set_nav(None)
        bots._STATE["climbs"] = None
        bots._STATE["map_name"] = None
        bots.set_extras({})

    def load(self, settings):
        s = dict(settings, nav_prune_cache=False)
        lf._NAV_MERGED.clear()
        with mock.patch.object(lf, "match_settings", lambda: s):
            bots.set_extras(s)
            raw = lf.map_nav("hide")
            bots.set_nav(raw)
            bots._STATE["climbs"] = lf.map_climbs("hide")
            bots._STATE["map_name"] = "hide"
            bots.set_walkgrid(json.loads((ROOT / "map_walkgrid.json").read_text()).get("hide"))
            bots.set_sight("hide")
        return raw, bots._NAV["nodes"], bots._NAV["edges"], bots._STATE["sight3d"]

    def check(self, settings):
        raw, nodes, edges, grid = self.load(settings)
        self.assertIsNotNone(grid)
        rn, re_ = raw["nodes"], raw["edges"]
        air = {i for i, n in enumerate(rn) if bots._no_floor(grid, *n[:3], DROP)}
        self.assertGreater(len(air), 100)                       # the cars' rides are in the file
        und = [set() for _ in rn]
        for u, es in enumerate(re_):
            for v in es:
                und[u].add(v)
                und[v].add(u)
        ends = [rn[v] for i in air for v in und[i] if v not in air]
        self.assertTrue(ends)
        self.assertFalse([i for i, n in enumerate(nodes) if bots._no_floor(grid, *n[:3], DROP)])
        bad = []
        for u, es in enumerate(edges):
            for v in es:
                if v <= u:
                    continue
                a, b = nodes[u], nodes[v]
                if (min(math.dist(p[:3], e[:3]) for p in (a, b) for e in ends) < NEAR
                        and _air_link(grid, a, b)):
                    bad.append((u, v))
        self.assertFalse(bad)

    def test_original_copy(self):
        self.check(json.loads((ROOT / "original_settings.json").read_text()))

    def test_our_servers(self):
        self.check({})

    def test_the_old_rule_would_not_hold(self):
        # with the Dec 15 check off ("nav_extra_float_drop": 0) cable points stay: the test above can fail
        raw, nodes, edges, grid = self.load({"nav_extra_float_drop": 0})
        self.assertTrue([i for i, n in enumerate(nodes) if bots._no_floor(grid, *n[:3], DROP)]
                        or any(_air_link(grid, nodes[u], nodes[v]) for u, es in enumerate(edges) for v in es if v > u))


if __name__ == "__main__":
    unittest.main()
