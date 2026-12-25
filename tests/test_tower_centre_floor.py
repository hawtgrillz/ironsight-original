# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: Tower's turning centre takes its floor 221 cm down. The bots' 11 points on that
floor follow it (hazards.centre_node_heights, through the bots' nav_heights_hook), and while it is down their links
that climb or drop more than CENTRE_LINK_RISE close (centre_floor_links): no bot walks out over the shaft in the air,
and the points join the lowered floor's. On the real map's paths."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, login_flow as lf  # noqa: E402

TOWER = 1019


class TowerCentreFloor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("tower")
        cls.base = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]

    def at(self, state):
        """(nodes at that state's heights, every link closed for that state)"""
        nodes = [list(n) for n in self.base]
        with mock.patch.object(hazards, "centre_state", lambda m, now=None: state):
            hazards._CENTRE_NODES.clear()
            for i, y in hazards.centre_node_heights(TOWER, nodes).items():
                nodes[i][1] = y
            hazards._bar_links_cache.clear()
            closed = hazards.centre_blocked_links(TOWER, nodes, self.edges) \
                | hazards.centre_floor_links(TOWER, nodes, self.edges)
            floor = set(hazards._centre_floor_nodes(TOWER, nodes))
        hazards._CENTRE_NODES.clear()
        return nodes, closed, floor

    def main_network(self, nodes, closed):
        def reach(s):
            seen, todo = {s}, [s]
            while todo:
                u = todo.pop()
                for v in self.edges[u]:
                    if v < len(nodes) and v not in seen and (u, v) not in closed:
                        seen.add(v)
                        todo.append(v)
            return seen
        return max((reach(s) for s in range(0, len(nodes), 53)), key=len)

    def test_finds_the_eleven_floor_points_and_no_lowered_floor_point(self):
        _, _, floor = self.at("up")
        self.assertEqual(len(floor), len(hazards.CENTRE_FLOORS[TOWER]["points"]))
        for i in floor:
            self.assertGreater(self.base[i][1], 60, self.base[i])

    def test_up_leaves_them_where_they_are(self):
        nodes, closed, floor = self.at("up")
        for i in floor:
            self.assertEqual(nodes[i][1], self.base[i][1])
        self.assertTrue(floor <= self.main_network(nodes, closed))
        with mock.patch.object(hazards, "centre_state", lambda m, now=None: "up"):
            self.assertEqual(hazards.centre_floor_links(TOWER, nodes, self.edges), set())
        hazards._CENTRE_NODES.clear()

    def test_down_they_go_down_and_no_link_climbs_to_them(self):
        nodes, closed, floor = self.at("down")
        drop = hazards.CENTRE_FLOORS[TOWER]["drop"]
        for i in floor:
            self.assertAlmostEqual(nodes[i][1], self.base[i][1] - drop)
        for i in floor:
            for v in self.edges[i]:
                if (i, v) not in closed:
                    self.assertLessEqual(abs(nodes[v][1] - nodes[i][1]), hazards.CENTRE_LINK_RISE, (i, v))
        net = self.main_network(nodes, closed)
        self.assertTrue(floor <= net)                       # still reachable: through the lowered floor
        before = self.main_network(self.base, set())
        lost = before - net
        self.assertFalse(lost - floor - {i for i in lost if self.base[i][1] < -100}, "nothing else cut off")

    def test_the_link_out_to_the_bridges_closes_while_down(self):
        nodes, closed, floor = self.at("down")
        out = [(i, v) for i in floor for v in self.edges[i] if v not in floor and self.base[v][1] > 30]
        self.assertTrue(out)
        self.assertTrue(all((i, v) in closed and (v, i) in closed for i, v in out))

    def test_other_maps_nothing(self):
        self.assertEqual(hazards.centre_node_heights(1020, self.base), {})
        self.assertEqual(hazards.centre_floor_links(1020, self.base, self.edges), set())

    def test_the_hooks_use_it_and_the_setting_turns_it_off(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: bots.set_nav(saved or None))
        nodes, closed, floor = self.at("down")
        bots.set_nav({"nodes": nodes, "edges": self.edges})
        self.addCleanup(hazards._CENTRE_NODES.clear)
        with mock.patch.object(lf, "current_map", lambda: TOWER), \
                mock.patch.object(hazards, "centre_state", lambda m, now=None: "down"):
            floor_links = hazards.centre_floor_links(TOWER, nodes, self.edges)
            self.assertTrue(floor_links)
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertTrue(floor_links <= lf._links_through_whole_glass())
                self.assertTrue(floor <= set(lf._nav_heights_now()))
            with mock.patch.object(lf, "match_settings", lambda: {"bot_centre_floor": False}):
                self.assertFalse(floor_links <= lf._links_through_whole_glass())
                self.assertFalse(floor & set(lf._nav_heights_now()))


if __name__ == "__main__":
    unittest.main()
