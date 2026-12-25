# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 6: the bots' paths (map_nav.json, the game's own AI mesh)
lacked upper floors and rooftops official players used (Hide's busiest hold spot 3.2 m over the nearest path
point). map_nav_extra.json (tools/nav_extra_from_replays.py) adds the players' own track cells there; login_flow.
map_nav appends them after the map's points (which keep their numbers), and the load checks treat them so that the
map's own graph comes out as it did without them."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..", "sightline_dev")


class Saved(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in ("climbs", "ramp_floor_check")}

        def restore():
            bots.set_nav(saved_nav or None)
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        bots._STATE["ramp_floor_check"] = False


class MapNav(Saved):
    def files(self, base, extra):
        def cached(path, default):
            return {lf.NAV_PATH: {"m": base}, lf.NAV_EXTRA_PATH: {"maps": {"m": extra}}}.get(path, default)
        return mock.patch.object(lf, "_load_json_cached", cached)

    def test_appended_after_the_maps_points(self):
        base = {"nodes": [[0, 0, 0], [100, 0, 0]], "edges": [[1], [0]], "grounded": [1]}
        extra = {"base": 2, "nodes": [[100, 300, 0]], "links": [[1, 2], [2, 1]]}
        lf._NAV_MERGED.clear()
        with self.files(base, extra), mock.patch.object(lf, "match_settings", lambda: {}):
            g = lf.map_nav("m")
            self.assertIs(lf.map_nav("m"), g)                       # the same object: the checked graph is reused
        self.assertEqual(g["nodes"], [[0, 0, 0], [100, 0, 0], [100, 300, 0]])
        self.assertEqual(g["edges"], [[1], [0, 2], [1]])
        self.assertEqual(g["extra_base"], 2)
        self.assertEqual(g["grounded"], [1])
        self.assertEqual(base["edges"], [[1], [0]])                  # the cached file is left alone

    def test_off_or_made_for_other_paths(self):
        base = {"nodes": [[0, 0, 0]], "edges": [[]]}
        lf._NAV_MERGED.clear()
        with self.files(base, {"base": 1, "nodes": [[9, 9, 9]], "links": []}), \
                mock.patch.object(lf, "match_settings", lambda: {"nav_replay_extra": False}):
            self.assertIs(lf.map_nav("m"), base)
        with self.files(base, {"base": 5, "nodes": [[9, 9, 9]], "links": []}), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertIs(lf.map_nav("m"), base)

    def test_the_data_file(self):
        ex = json.load(open(os.path.join(HERE, "map_nav_extra.json")))["maps"]
        nav = json.load(open(os.path.join(HERE, "map_nav.json")))
        self.assertNotIn("station", ex)                   # players stood on its trains (Dec 6)
        for name in ("hide", "rust", "skypark"):
            e = ex[name]
            self.assertEqual(e["base"], len(nav[name]["nodes"]), name)
            n = e["base"] + len(e["nodes"])
            self.assertTrue(e["nodes"])
            self.assertTrue(all(0 <= a < n and 0 <= b < n and a != b for a, b in e["links"]), name)
            self.assertTrue(all(a >= e["base"] or b >= e["base"] for a, b in e["links"]), name)


class FloatingAdded(Saved):
    """A floating added point goes alone; the map's own graph (here two separate parts, as Titan's) stays."""

    def test_only_added_points_float(self):
        nodes = [[0, 0, 0], [100, 0, 0], [5000, 0, 0], [5100, 0, 0], [100, 900, 0], [200, 900, 0]]
        edges = [[1], [0, 4], [3], [2], [1, 5], [4]]
        bots.set_nav({"nodes": nodes, "edges": edges, "extra_base": 4})
        with mock.patch.object(bots, "_floating", lambda grid, n: n == [100, 900, 0]):
            gone = bots.prune_floating(object())
        self.assertEqual(gone, 2)                                    # 4 floats, 5 is cut off with it
        self.assertEqual(bots._NAV["nodes"], nodes[:4])              # both of the map's own parts stay
        self.assertEqual(bots._NAV["edges"], [[1], [0], [3], [2]])
        self.assertEqual(bots._NAV["extra_base"], 4)

    def test_a_maps_own_point_floating_renumbers_and_moves_the_base(self):
        nodes = [[0, 0, 0], [100, 0, 0], [200, 0, 0], [200, 300, 0]]
        edges = [[1], [0, 2], [1, 3], [2]]
        bots.set_nav({"nodes": nodes, "edges": edges, "extra_base": 3})
        with mock.patch.object(bots, "_floating", lambda grid, n: n == [0, 0, 0]):
            bots.prune_floating(object())
        self.assertEqual(bots._NAV["nodes"], nodes[1:])
        self.assertEqual(bots._NAV["extra_base"], 2)


class ClimbsAdded(Saved):
    """map_climbs.json knows only the mesh's points: a climb up to or from an added point is one player made."""

    def graph(self, extra_base):
        # 0-1 ground, 2 a ledge 3 m up reached from 1 (a mesh climb nobody listed), 3 an added point on the
        # ledge reached from 0 (a climb players made); both ledge points drop back down
        nodes = [[0, 0, 0], [400, 0, 0], [400, 300, 100], [0, 300, 100]]
        edges = [[1, 3], [0, 2], [3, 1], [2, 0]]
        g = {"nodes": nodes, "edges": edges}
        if extra_base is not None:
            g["extra_base"] = extra_base
        return g

    def test_an_added_climb_stays(self):
        bots._STATE["climbs"] = set()
        bots.set_nav(self.graph(3))
        bots.one_way_drops()
        self.assertIn(3, bots._NAV["edges"][0])                      # up to the added point
        self.assertNotIn(2, bots._NAV["edges"][1])                   # the mesh's unlisted climb still goes
        self.assertEqual(len(bots._NAV["nodes"]), 4)                 # and nothing is cut off

    def test_without_added_points_as_before(self):
        bots._STATE["climbs"] = set()
        bots.set_nav(self.graph(None))
        bots.one_way_drops()
        self.assertTrue(all(3 not in e for e in bots._NAV["edges"][:2] if e))


class AddedWallClimb(Saved):
    """Dec 15 (Skypark): a link from an added point straight up a wall (a big jump in the floor along
    it) is a climb like the mesh's: kept only where players climbed it."""

    def graph(self):
        nodes = [[0, 0, 0], [400, 0, 0], [400, 300, 100], [0, 300, 100]]
        edges = [[1, 3], [0, 2], [3, 1], [2, 0]]
        return {"nodes": nodes, "edges": edges, "extra_base": 3}

    def test_a_wall_up_to_an_added_point_goes(self):
        bots._STATE["climbs"] = set()
        bots._STATE["nav_extra_wall_check"] = True
        bots.set_nav(self.graph())
        with mock.patch.object(bots, "_floor_step", lambda a, b: 350.0 if b[1] > a[1] else 0.0):
            bots.one_way_drops()
        self.assertTrue(all(3 not in e for e in bots._NAV["edges"][:2] if e))

    def test_a_slope_up_to_an_added_point_stays(self):
        bots._STATE["climbs"] = set()
        bots._STATE["nav_extra_wall_check"] = True
        bots.set_nav(self.graph())
        with mock.patch.object(bots, "_floor_step", lambda a, b: 40.0):
            bots.one_way_drops()
        self.assertIn(3, bots._NAV["edges"][0])

    def test_a_listed_climb_stays(self):
        bots._STATE["nav_extra_wall_check"] = True
        g = self.graph()
        bots._STATE["climbs"] = {(bots.nav_cell(g["nodes"][0]), bots.nav_cell(g["nodes"][3]))}
        bots.set_nav(g)
        with mock.patch.object(bots, "_floor_step", lambda a, b: 450.0 if b[1] > a[1] else 0.0):
            bots.one_way_drops()
        self.assertIn(3, bots._NAV["edges"][0])

    def test_setting_off_as_before(self):
        bots._STATE["climbs"] = set()
        bots._STATE["nav_extra_wall_check"] = False
        bots.set_nav(self.graph())
        with mock.patch.object(bots, "_floor_step", lambda a, b: 450.0 if b[1] > a[1] else 0.0):
            bots.one_way_drops()
        self.assertIn(3, bots._NAV["edges"][0])

    def tearDown(self):
        bots._STATE.pop("nav_extra_wall_check", None)
        super().tearDown()


class RealMaps(Saved):
    def test_the_maps_own_points_come_out_the_same(self):
        """At map load (set_sight's checks) with and without the added points: the map's own points and their
        numbers are the same; Hide's hold spots all get a path point within 3 m."""
        name = "hide"
        holds = json.load(open(os.path.join(HERE, "map_holds.json")))["maps"][name]
        out = {}
        for on in (False, True):
            lf._NAV_MERGED.clear()
            with mock.patch.object(lf, "match_settings", lambda on=on: {"nav_replay_extra": on}):
                g = lf.map_nav(name)
                bots._STATE["map_name"] = name
                bots._STATE["climbs"] = lf.map_climbs(name)
                bots._STATE["heat"] = lf.map_heat(name)
                bots.set_nav(g)
                bots.set_sight(name)
            out[on] = [list(n) for n in bots._NAV["nodes"]]
        self.assertEqual(out[True][:len(out[False])], out[False])
        self.assertGreater(len(out[True]), len(out[False]) + 50)       # (Dec 15: 67, the cable cars' points gone)
        import math
        tot = sum(s[4] for s in holds)
        near = sum(s[4] for s in holds if any(math.hypot(n[0] - s[0], n[2] - s[2]) <= 300 and abs(n[1] - s[1]) <= 150
                                               for n in out[True]))
        self.assertGreaterEqual(near / tot, 0.95)


if __name__ == "__main__":
    unittest.main()


class NoClimbsBotsCantMake(unittest.TestCase):
    """Dec 8 (a player: bots float on Cruise; a player): no added link
    climbs more than a jump (120 cm) unless it is a slope bots can walk (rise <= across)."""

    def test_shipped_links(self):
        import json, math, os
        here = os.path.join(os.path.dirname(__file__), "..", "sightline_dev")
        nav = json.load(open(os.path.join(here, "map_nav.json")))
        extra = json.load(open(os.path.join(here, "map_nav_extra.json")))["maps"]
        for m, e in extra.items():
            allp = list(nav[m]["nodes"]) + e["nodes"]
            for a, b in e["links"]:
                pa, pb = allp[a], allp[b]
                rise = pb[1] - pa[1]
                self.assertTrue(rise <= 120 or rise <= math.hypot(pb[0] - pa[0], pb[2] - pa[2]), (m, a, b, pa, pb))
