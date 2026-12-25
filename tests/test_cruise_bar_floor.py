# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (pugna Cruise TDM, 12 bots: two bot_air, (698, 234, 562) gap 222
and (719, 214, -72) gap 202, both over the lowered bar). The bots' points in the map grid's hole where Cruise's bar
lifts players between the decks stand only where the bar's grid for its state has a floor under them
(hazards.bar_floor_links): the cells of players riding it never do, the raised top only while the bar is up.
On the real map's paths and grids."""

from pathlib import Path
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, sight3d, login_flow as lf  # noqa: E402

CRUISE = 1020
SPOTS = [(698, 234, 562), (719, 214, -72)]


class CruiseBarFloor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("cruise")
        cls.nodes = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]
        cls.grid = sight3d.grid_for("cruise")
        if cls.grid is None:
            raise unittest.SkipTest("no Cruise sight grid here")

    def closed(self, state):
        hazards._bar_floor_cache.clear()
        with mock.patch.object(hazards, "bar_state", lambda m, now=None: state):
            return hazards.bar_floor_links(CRUISE, self.nodes, self.edges, self.grid)

    def hole(self):
        hazards._bar_floor_cache.clear()
        return hazards.bar_hole_points(CRUISE, self.nodes, self.grid)

    def open_from(self, i, closed):
        return [v for v in self.edges[i] if (i, v) not in closed]

    def test_the_logged_spots_points_are_shut_in_every_state(self):
        hole = self.hole()["hole"]
        for spot in SPOTS:
            near = [i for i in hole if math.dist(spot, self.nodes[i][:3]) <= 100.0
                    and abs(self.nodes[i][1] - spot[1]) <= 60.0]
            self.assertTrue(near, spot)
            for st in ("up", "down", "moving"):
                closed = self.closed(st)
                for i in near:
                    self.assertEqual(self.open_from(i, closed), [], (spot, i, st))

    def test_down_nothing_open_over_the_lowered_bar(self):
        """Above 150 cm only the points on the lowered bar's west ledge (x < 560, its grid's floor) stay open."""
        pts = self.hole()
        closed = self.closed("down")
        high = [i for i in pts["hole"] if self.nodes[i][1] > 150.0]
        self.assertGreaterEqual(len(high), 25)
        for i in high:
            if self.open_from(i, closed):
                self.assertIn(i, pts["down"])
                self.assertLess(self.nodes[i][0], 560.0, i)

    def test_the_riding_cells_never_stand(self):
        pts = self.hole()
        ride = [i for i in pts["hole"] if 180.0 <= self.nodes[i][1] <= 260.0]
        self.assertGreaterEqual(len(ride), 15)
        for i in ride:
            self.assertNotIn(i, pts["up"])
            self.assertNotIn(i, pts["down"])

    def test_up_the_top_and_the_floor_keep_their_own_links(self):
        pts = self.hole()
        closed = self.closed("up")
        top = [i for i in pts["up"] if self.nodes[i][1] > 280.0]
        low = [i for i in pts["up"] if self.nodes[i][1] < 80.0]
        self.assertGreaterEqual(len(top), 10)
        self.assertGreaterEqual(len(low), 5)
        self.assertTrue(any(self.open_from(i, closed) for i in top))
        for i in low:
            self.assertTrue(self.open_from(i, closed), i)

    def test_no_link_away_from_the_bar_closes(self):
        hole = self.hole()["hole"]
        for st in ("up", "down", "moving"):
            for u, v in self.closed(st):
                self.assertTrue(u in hole or v in hole, (st, u, v))
            self.assertEqual({(v, u) for u, v in self.closed(st)}, self.closed(st))

    def test_everything_away_from_the_bar_stays_on_one_network(self):
        hole = self.hole()["hole"]
        for st in ("up", "down", "moving"):
            closed = self.closed(st)
            und = {i: set() for i in range(len(self.nodes))}
            for u, es in enumerate(self.edges):
                for v in es:
                    if v < len(self.nodes) and (u, v) not in closed:
                        und[u].add(v); und[v].add(u)
            start = next(i for i in range(len(self.nodes)) if i not in hole and und[i])
            seen = {start}; q = [start]
            while q:
                for w in und[q.pop()]:
                    if w not in seen:
                        seen.add(w); q.append(w)
            had = {i for i in range(len(self.nodes)) if i not in hole and self.edges[i]}
            cut = had - seen
            for i in cut:       # only a point hanging on the bar's top alone (one, while it is down)
                self.assertTrue(all(v in hole or v in cut for v in self.edges[i]), (st, i))
            self.assertLessEqual(len(cut), 1, st)

    def test_other_maps_and_no_grid_nothing(self):
        self.assertEqual(hazards.bar_floor_links(1007, self.nodes, self.edges, self.grid), set())
        hazards._bar_floor_cache.clear()
        with mock.patch.object(hazards, "bar_state", lambda m, now=None: "down"):
            self.assertEqual(hazards.bar_floor_links(CRUISE, self.nodes, self.edges, None), set())

    def test_the_bots_hook_uses_it_and_the_setting_turns_it_off(self):
        saved_nav, saved_grid = dict(bots._NAV), bots._STATE.get("sight3d")
        self.addCleanup(lambda: bots.set_nav(saved_nav or None))
        self.addCleanup(lambda: bots._STATE.__setitem__("sight3d", saved_grid))
        bots.set_nav({"nodes": self.nodes, "edges": self.edges})
        bots._STATE["sight3d"] = self.grid
        ours = self.closed("down")
        self.assertTrue(ours)
        with mock.patch.object(lf, "current_map", lambda: CRUISE), \
                mock.patch.object(hazards, "bar_state", lambda m, now=None: "down"):
            with mock.patch.object(lf, "match_settings", lambda: {"bot_bar_paths": False}):
                hazards._bar_floor_cache.clear()
                self.assertTrue(ours <= lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {"bot_bar_paths": False, "bot_bar_floor": False}):
                self.assertFalse(ours <= lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
