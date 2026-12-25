# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 15 (a player, Cruise TDM):
a bot path link through Cruise's bar where it is right now is closed (hazards.bar_blocked_links), on the real map's
paths and bar grids."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, login_flow as lf  # noqa: E402


class CruiseBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("cruise")
        cls.nodes = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]

    def links(self, state):
        hazards._bar_links_cache.clear()
        with mock.patch.object(hazards, "bar_state", lambda m, now=None: state):
            return hazards.bar_blocked_links(1020, self.nodes, self.edges)

    def test_each_state_closes_its_own_links_both_ways(self):
        got = {st: self.links(st) for st in ("up", "down", "moving")}
        for st, links in got.items():
            self.assertTrue(links, st)
            self.assertTrue(all((v, u) in links for u, v in links), st)
        self.assertNotEqual(got["up"], got["down"])

    def test_other_maps_nothing(self):
        self.assertEqual(hazards.bar_blocked_links(1007, self.nodes, self.edges), set())

    def test_the_bots_hook_uses_it_and_the_setting_turns_it_off(self):
        saved = dict(bots._NAV)
        self.addCleanup(lambda: bots.set_nav(saved or None))
        bots.set_nav({"nodes": self.nodes, "edges": self.edges})
        bar = self.links("down")
        with mock.patch.object(lf, "current_map", lambda: 1020), \
                mock.patch.object(hazards, "bar_state", lambda m, now=None: "down"):
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertTrue(bar <= lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {"bot_bar_paths": False}):
                self.assertFalse(bar <= lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
