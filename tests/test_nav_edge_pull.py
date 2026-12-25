# SPDX-License-Identifier: AGPL-3.0-only
"""Path points past a ledge's edge (Dec 17; bots.pull_edge_points, match setting
"nav_edge_pull"). The bot check of every map found 28 of the maps' own path points 2-6 m over the grid's floor, almost
all 0.5-2.5 m out past the edge of a floor at their own height (Dam's two catwalks, Mart, Observatory, Hide,
Broadcast): a bot sent there stood in the air (bot_air). The load now moves them back onto the floor (or takes out
the dead ends and chain points over the drop that have nowhere to go).

One test per map: no linked path point stands more than bots.AUDIT_AIR_CM (the bot check's own test) over the grid's
floor, except where the game's own data has something the static grid doesn't: points on or within AUDIT_MOVING_CM
of a moving part (login_flow._nav_moving_points: Dam's lifts, Ironwork's press, Tower's centre, Oceanfront's deck,
gangways and bridge), map_nav.json's "grounded" points (Rust's hill: players stood on ground the grid lacks; with
"nav_grounded_max_drop" 0, our code default, all of them stay), and points at a grid
hole's edge (a linked point with no floor under it at all: Cruise's bar, left for the PC). Each map's graph stays one
strongly connected part. On our code's defaults and the original copy's settings (the main servers' path settings).
Each map is loaded once per settings in a run (loaded()), so the file adds only a few seconds to the full run."""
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
HAVE = (ROOT / "map_nav.json").exists() and (ROOT / "map_sight").is_dir()
MAPS = sorted(k for k, v in json.loads((ROOT / "map_nav.json").read_text()).items()
              if isinstance(v, dict) and v.get("nodes")) if HAVE else []
ORIGINAL = json.loads((ROOT / "original_settings.json").read_text()) if (ROOT / "original_settings.json").exists() else {}
# our code's defaults, and the original copy's (its path settings are the main servers': routes, Dam's air-up
# climbs, Rust's pocket and grounded drop)
SETTINGS = {"ours": {}, "original": ORIGINAL}
_LOADED: dict = {}                   # (map, settings label, setting off) -> the load's result, loaded once a run


def loaded(name, label, off=False):
    """load() once per map, settings and on/off in a run (Dec 17: loading every map again and again took 20 s of
    the full run, which moved other tests' leftovers past a 25 s timer): copies of the nodes, links, the grid,
    what was pulled and the "grounded" spots."""
    key = (name, label, off)
    if key not in _LOADED:
        nodes, edges, grid = load(name, dict(SETTINGS[label], nav_edge_pull=False) if off else SETTINGS[label])
        _LOADED[key] = ([list(n) for n in nodes], [list(e) for e in edges], grid,
                        bots._STATE.get("nav_edge_pulled"), set(GROUNDED_AT))
        _reset()
    nodes, edges, grid, pulled, grounded = _LOADED[key]
    GROUNDED_AT.clear()
    GROUNDED_AT.update(grounded)
    return nodes, edges, grid, pulled


def _reset():
    lf._NAV_MERGED.clear()
    bots.set_walkgrid(None)
    bots.set_nav(None)
    bots._STATE["climbs"] = None
    bots._STATE["map_name"] = None
    bots._STATE.pop("nav_edge_pulled", None)
    bots.set_extras({})


def load(name, settings):
    s = dict(settings, nav_prune_cache=False)
    lf._NAV_MERGED.clear()
    bots._STATE.pop("nav_edge_pulled", None)
    with mock.patch.object(lf, "match_settings", lambda: s):
        bots.set_extras(s)
        raw = lf.map_nav(name)
        bots.set_nav(raw)
        bots._STATE["climbs"] = lf.map_climbs(name)
        bots._STATE["map_name"] = name
        bots.set_walkgrid(lf._load_json_cached(lf.WALKGRID_PATH, {}).get(name))
        bots.set_sight(name)
    GROUNDED_AT.clear()
    GROUNDED_AT.update(tuple(round(float(c)) for c in raw["nodes"][i][:3]) for i in (raw.get("grounded") or ())
                       if 0 <= i < len(raw["nodes"]))
    return bots._NAV["nodes"], bots._NAV["edges"], bots._STATE["sight3d"]


GROUNDED_AT: set = set()             # the last load's map_nav.json "grounded" points, by where they stand


def air_points(name, nodes, edges, grid):
    """Linked points more than AUDIT_AIR_CM over the floor that the game's own data doesn't account for."""
    moving = lf._nav_moving_points(name, nodes)
    mpts = [nodes[i] for i in moving if 0 <= i < len(nodes)]
    grounded = {i for i, n in enumerate(nodes) if tuple(round(float(c)) for c in n[:3]) in GROUNDED_AT}
    out = []
    for i, n in enumerate(nodes):
        x, y, z = n[0], n[1], n[2]
        if not edges[i] or i in moving or i in grounded:
            continue
        if any(abs(p[1] - y) <= 300.0 and math.hypot(p[0] - x, p[2] - z) <= bots.AUDIT_MOVING_CM for p in mpts):
            continue
        f = bots._audit_floor(grid, [], x, y, z)
        if f is None or y - f <= bots.AUDIT_AIR_CM:
            continue
        if any(bots._audit_floor(grid, [], *nodes[v][:3]) is None for v in edges[i] if 0 <= v < len(nodes)):
            continue                         # a grid hole's edge
        out.append((i, [round(c) for c in n[:3]], round(y - f)))
    return out


class _Base(unittest.TestCase):
    def tearDown(self):
        _reset()


def _map_test(name):
    def test(self):
        for label in SETTINGS:
            with self.subTest(settings=label):
                nodes, edges, grid, _pulled = loaded(name, label)
                if grid is None:
                    self.skipTest(f"no sight grid for {name}")
                self.assertEqual(air_points(name, nodes, edges, grid), [])
                self.assertEqual(len(bots._strong_parts(edges)), 1)
    return test


@unittest.skipUnless(HAVE, "no map data")
class EdgePullEveryMap(_Base):
    pass


for _m in MAPS:
    setattr(EdgePullEveryMap, f"test_{_m}", _map_test(_m))


@unittest.skipUnless(HAVE and "dam" in MAPS, "no Dam data")
class EdgePullDam(_Base):
    CATWALK = [(738, 857, -885), (831, 851, -880), (858, 851, 943), (842, 926, 1019)]   # heat 36, 19, 12, 1

    def test_catwalk_points_move_onto_the_floor(self):
        nodes, edges, grid, st = loaded("dam", "original")
        self.assertTrue(st and st["moved"] > 0)
        spots = {tuple(a): b for a, b in st["spots"]}
        for p in self.CATWALK:
            self.assertIn(p, spots)
            q = spots[p]
            self.assertLessEqual(math.dist((p[0], p[2]), (q[0], q[2])), bots.EDGE_PULL_MAX + bots.EDGE_PULL_IN + 1)
            self.assertLessEqual(abs(q[1] - p[1]), 60)
            f = bots._audit_floor(grid, [], *q)
            self.assertIsNotNone(f)
            self.assertLessEqual(q[1] - f, bots.AUDIT_AIR_CM)
        self.assertFalse([p for p in self.CATWALK if any(math.dist(p, n[:3]) < 5 for n in nodes)])

    def test_lifts_stay(self):
        # Dam's lift points follow the lifts (hazards.lift_node_heights): never moved, all still there
        off_nodes, _e, _g, _p = loaded("dam", "original", off=True)
        lift_off = sorted(tuple(round(c) for c in off_nodes[i][:3]) for i in lf._nav_moving_points("dam", off_nodes))
        nodes, _e, _g, _p = loaded("dam", "original")
        lift_on = sorted(tuple(round(c) for c in nodes[i][:3]) for i in lf._nav_moving_points("dam", nodes))
        self.assertGreater(len(lift_off), 50)
        self.assertEqual(lift_off, lift_on)

    def test_setting_off_goes_back(self):
        nodes, edges, grid, pulled = loaded("dam", "original", off=True)
        self.assertIsNone(pulled)
        self.assertGreaterEqual(len(air_points("dam", nodes, edges, grid)), 15)   # the test above would fail


@unittest.skipUnless(HAVE, "no map data")
class EdgePullScope(_Base):
    def test_untouched_maps(self):
        # maps with no point past an edge load exactly as before
        for name in ("tower", "ironwork", "oceanfront", "rust", "gas_station"):
            if name not in MAPS:
                continue
            with self.subTest(map=name):
                for label in SETTINGS:
                    a = [list(n[:3]) for n in loaded(name, label, off=True)[0]]
                    b = [list(n[:3]) for n in loaded(name, label)[0]]
                    self.assertEqual(a, b, label)

    def test_cruise_grid_hole_left_alone(self):
        # Cruise's bar swaps grids at run time: its edge point (501, 235, 660) is for the PC, not moved here
        if "cruise" not in MAPS:
            self.skipTest("no Cruise")
        nodes, _e, _g, _p = loaded("cruise", "original")
        self.assertTrue(any(math.dist((501, 235, 660), n[:3]) < 5 for n in nodes))

    def test_hooks(self):
        src = (ROOT / "bots.py").read_text()
        i, j = src.index("prune_nav(grid)\n", src.index("def set_sight")), src.index("pull_edge_points(grid, name, grounded_at)")
        self.assertLess(i, j)
        self.assertLess(j, src.index("one_way_drops()", src.index("def set_sight")))
        self.assertIs(bots._STATE.get("nav_moving_hook"), lf._nav_moving_points)
        load("hide", {})
        bots.set_extras({"nav_edge_pull": False})
        k_off = bots._STATE["nav_edge_pull"], bots._nav_prune_key("hide", None)[0]
        bots.set_extras({})
        k_on = bots._STATE["nav_edge_pull"], bots._nav_prune_key("hide", None)[0]
        self.assertEqual((k_off[0], k_on[0]), (False, True))
        self.assertNotEqual(k_off[1], k_on[1])            # the pruned-graph cache keeps the two apart


def tearDownModule():
    _LOADED.clear()
    GROUNDED_AT.clear()
    _reset()


if __name__ == "__main__":
    unittest.main()
