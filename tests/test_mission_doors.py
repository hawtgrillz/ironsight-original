# SPDX-License-Identifier: AGPL-3.0-only
"""Mission: Demolition's closed doors (Nov 13, a player's test round): on Mart the mission shows its
door panels (gamemode_mis2.lua, mis_obj_*), so the bots' paths may not go
through them while that mode plays there."""
import json
import os
import unittest
from unittest import mock

from sightline_dev import bots
from sightline_dev import login_flow as lf

MART = 1006
HERE = os.path.dirname(os.path.abspath(__file__))


class MissionDoors(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)
        with open(os.path.join(HERE, "..", "sightline_dev", "map_nav.json"), encoding="utf-8") as fh:
            self.nav = json.load(fh)["mart"]

    def test_marts_doors(self):
        doors = lf._mission_doors(32, MART)
        self.assertEqual([d[0] for d in doors], [f"mis_obj_{i:02d}" for i in range(7, 24)])
        for name, x0, x1, y0, y1, z0, z1 in doors:
            self.assertLessEqual(min(x1 - x0, z1 - z0), 10.0, name)          # a panel, 5 cm thick
            self.assertTrue(80.0 <= max(x1 - x0, z1 - z0) <= 220.0, name)    # a door's width
            self.assertTrue(230.0 <= y1 - y0 <= 300.0, name)                 # and height
            self.assertTrue(300.0 <= y0 <= 620.0, name)                       # standing on a floor

    def test_only_that_mission_on_its_map(self):
        self.assertEqual(lf._mission_doors(18, MART), [])        # AI Team Deathmatch on Mart: open
        self.assertEqual(lf._mission_doors(32, 1017), [])
        self.assertEqual(lf._mission_doors(None, MART), [])
        self.settings["mission_doors"] = False
        self.assertEqual(lf._mission_doors(32, MART), [])

    def test_links_through_them_are_closed(self):
        nodes, edges = self.nav["nodes"], self.nav["edges"]
        doors = lf._mission_doors(32, MART)
        links = lf.mission_door_links(doors, nodes, edges)
        self.assertTrue(links)
        self.assertTrue(all((v, u) in links for u, v in links))
        # the shop's double door at x 1303 (mis_obj_07 / 08, z 1409-1668):
        # every link across it on the ground floor is closed
        across = [(u, v) for u, es in enumerate(edges) for v in es
                  if (nodes[u][0] - 1303) * (nodes[v][0] - 1303) < 0
                  and all(1420 <= nodes[n][2] <= 1660 and abs(nodes[n][1] - 303) < 40 for n in (u, v))]
        self.assertTrue(across)
        self.assertTrue(all(link in links for link in across))
        # and the bots' hook closes them only while the doors are on
        nodes_patch = mock.patch.dict(bots._NAV, {"nodes": nodes, "edges": edges})
        nodes_patch.start()
        self.addCleanup(nodes_patch.stop)
        saved = bots._STATE.get("mission_doors")
        self.addCleanup(lambda: bots._STATE.__setitem__("mission_doors", saved))
        with mock.patch.object(lf, "current_map", lambda: MART), \
                mock.patch.object(lf, "glass_links", lambda *a: {}):
            bots._STATE["mission_doors"] = doors
            self.assertTrue(set(across) <= lf._links_through_whole_glass())
            bots._STATE["mission_doors"] = []
            self.assertFalse(set(across) & lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
