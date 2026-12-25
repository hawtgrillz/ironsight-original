# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point bots go to the zone's own floor (Dec 12, Cloud9: bots didn't go into the underpass and took
the main doors into the middle building instead). 4 of the 5 nodes around Cloud9's zone a are on the street above it."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, scp  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
NODES = json.loads((DEV / "map_nav.json").read_text())["skypark"]["nodes"]


class ZoneFloor(unittest.TestCase):
    def setUp(self):
        self.old_map = scp.S.get("map")
        self.old_box = bots._STATE.get("zone_in_box", True)
        scp.S["map"] = 1005
        self.zone = list(scp.map_data()["zones"]["a"]["pos"])

    def tearDown(self):
        scp.S["map"] = self.old_map
        bots._STATE["zone_in_box"] = self.old_box

    def test_cloud9_underpass_nodes_only(self):
        bots._STATE["zone_in_box"] = True
        got = bots._zone_nodes(self.zone, NODES, bots.OBJECTIVE_RADIUS)
        self.assertTrue(got)
        for i in got:
            self.assertLessEqual(abs(NODES[i][1] - self.zone[1]), 225.0)

    def test_setting_off_is_as_before(self):
        bots._STATE["zone_in_box"] = False
        got = bots._zone_nodes(self.zone, NODES, bots.OBJECTIVE_RADIUS)
        self.assertGreater(len(got), 1)
        self.assertTrue(any(NODES[i][1] > 400 for i in got))

    def test_not_a_zone_keeps_300(self):
        obj = [self.zone[0] + 1.5, self.zone[1], self.zone[2]]   # not a zone centre: per-bot objectives as before
        bots._STATE["zone_in_box"] = True
        got = bots._zone_nodes(obj, NODES, bots.OBJECTIVE_RADIUS)
        self.assertTrue(any(NODES[i][1] > 400 for i in got))

    def test_every_zone_keeps_nodes(self):
        bots._STATE["zone_in_box"] = True
        for z in scp.map_data()["zones"].values():
            self.assertTrue(bots._zone_nodes(list(z["pos"]), NODES, bots.OBJECTIVE_RADIUS))


if __name__ == "__main__":
    unittest.main()
