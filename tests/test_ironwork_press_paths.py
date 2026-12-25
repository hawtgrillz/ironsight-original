# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (the Tower centre rule on Ironwork's press): a bot path link through the press
where it is right now is closed (hazards.press_blocked_links), on the real map's paths and press grids, with the
plate's points at the height that state gives them. Down, only the bed points under the plate (inside the press)
are cut off; up, nothing is."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, login_flow as lf  # noqa: E402

IRONWORK = 1008


class IronworkPress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("ironwork")
        cls.base = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]

    def state(self, walls, points):
        """(nodes at that state's heights, closed links)"""
        nodes = [list(n) for n in self.base]
        with mock.patch.object(hazards, "press_state", lambda m, now=None: (walls, points)):
            hazards._PRESS_NODES.clear()
            for i, y in hazards.press_node_heights(IRONWORK, nodes).items():
                nodes[i][1] = y
            hazards._bar_links_cache.clear()
            links = hazards.press_blocked_links(IRONWORK, nodes, self.edges)
        hazards._PRESS_NODES.clear()
        return nodes, links

    def reach(self, nodes, blocked, start):
        seen, todo = {start}, [start]
        while todo:
            u = todo.pop()
            for v in self.edges[u]:
                if v < len(nodes) and v not in seen and (u, v) not in blocked:
                    seen.add(v)
                    todo.append(v)
        return seen

    def main_network(self, nodes, blocked):
        return max((self.reach(nodes, blocked, s) for s in range(0, len(nodes), 97)), key=len)

    def test_each_state_closes_its_own_links_both_ways(self):
        _, down = self.state("down", "down")
        _, up = self.state("up", "up")
        self.assertTrue(down)
        self.assertTrue(all((v, u) in down for u, v in down))
        self.assertTrue(all((v, u) in up for u, v in up))
        self.assertNotEqual(up, down)

    def test_down_cuts_off_only_the_bed_under_the_plate(self):
        nodes, down = self.state("down", "down")
        everything = self.main_network(nodes, set())
        self.assertEqual(len(everything), len(nodes))          # one network without the rule
        seen = self.main_network(nodes, down)
        cut = [nodes[i] for i in range(len(nodes)) if i not in seen]
        self.assertTrue(cut)
        x0, z0, x1, z1 = hazards.PRESS_BEDS[IRONWORK]["box"]
        top = hazards.PRESS_BEDS[IRONWORK]["top"]
        for n in cut:
            self.assertTrue(x0 <= n[0] <= x1 and z0 <= n[2] <= z1, n)    # in the press's bed
            self.assertLess(n[1], top - 100, n)                          # under the plate's top
        plate = hazards.press_node_heights(IRONWORK, nodes)
        hazards._PRESS_NODES.clear()
        self.assertTrue(set(plate) <= seen)                              # the plate's points stay reachable

    def test_up_and_moving_cut_off_nothing(self):
        for walls, points in (("up", "up"), ("up", "moving"), ("down", "moving")):
            nodes, links = self.state(walls, points)
            seen = self.main_network(nodes, links)
            if walls == "up":
                self.assertEqual(len(seen), len(nodes), (walls, points))

    def test_other_maps_nothing(self):
        self.assertEqual(hazards.press_blocked_links(1019, self.base, self.edges), set())

    def test_the_bots_hook_uses_it_and_the_setting_turns_it_off(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: bots.set_nav(saved or None))
        nodes, down = self.state("down", "down")
        bots.set_nav({"nodes": nodes, "edges": self.edges})
        with mock.patch.object(lf, "current_map", lambda: IRONWORK), \
                mock.patch.object(hazards, "press_state", lambda m, now=None: ("down", "down")):
            hazards._bar_links_cache.clear()
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertTrue(down <= lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {"bot_press_paths": False}):
                self.assertFalse(down <= lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
