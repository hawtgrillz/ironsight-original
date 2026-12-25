# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (fix-reuse audit of the Cruise bar fix): a bot path link through Tower's turning centre where it is right
now is closed (hazards.centre_blocked_links), on the real map's paths and centre grids. While it is up, only the
lowered floor's points (about 2 m under its top, inside it) are cut off; everything on top stays one network."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, login_flow as lf  # noqa: E402

TOWER = 1019


class TowerCentre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("tower")
        cls.nodes = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]

    def links(self, state):
        hazards._bar_links_cache.clear()
        with mock.patch.object(hazards, "centre_state", lambda m, now=None: state):
            return hazards.centre_blocked_links(TOWER, self.nodes, self.edges)

    def reach(self, blocked):
        seen, todo = {0}, [0]
        while todo:
            u = todo.pop()
            for v in self.edges[u]:
                if v < len(self.nodes) and v not in seen and (u, v) not in blocked:
                    seen.add(v)
                    todo.append(v)
        return seen

    def test_each_state_closes_its_own_links_both_ways(self):
        up, down = self.links("up"), self.links("down")
        for links in (up, down):
            self.assertTrue(links)
            self.assertTrue(all((v, u) in links for u, v in links))
        self.assertNotEqual(up, down)

    def test_up_cuts_off_only_the_lowered_floor(self):
        seen = self.reach(self.links("up"))
        cut = [self.nodes[i] for i in range(len(self.nodes)) if i not in seen]
        self.assertTrue(cut)
        for n in cut:
            self.assertLess(n[1], -100, n)          # the lowered floor (top is at y 84-89)
            self.assertLess(max(abs(n[0]), abs(n[2])), 900, n)

    def test_other_maps_nothing(self):
        self.assertEqual(hazards.centre_blocked_links(1020, self.nodes, self.edges), set())

    def test_the_bots_hook_uses_it_and_the_setting_turns_it_off(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: bots.set_nav(saved or None))
        bots.set_nav({"nodes": self.nodes, "edges": self.edges})
        centre = self.links("up")
        with mock.patch.object(lf, "current_map", lambda: TOWER), \
                mock.patch.object(hazards, "centre_state", lambda m, now=None: "up"):
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertTrue(centre <= lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {"bot_centre_paths": False}):
                self.assertFalse(centre <= lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
