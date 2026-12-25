# SPDX-License-Identifier: AGPL-3.0-only
"""Team Battle Royal (49) from each map's own files (Dec 18, Tower).

gamemode_rdm.lua keeps the map lua's barrier_max_size and only falls back to 11000 when the map sets none; the TBR
maps' lua (current build) all set 15000. Its two box drops come from the level's sz_box_a / sz_box_b zones (Tower:
(-2990, -225, -25) and (2650, -35, -25)). tools/brm_data.py now writes both for all 16 TBR maps (every size; the zones where the level has them);
login_flow._tbr_drop_spots puts each drop on the path point nearest its zone's centre."""
from pathlib import Path
import json
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import brm, login_flow as lf  # noqa: E402

TOWER = 1019


class LevelData(unittest.TestCase):
    def test_towers_barrier_and_boxes(self):
        info = brm.map_info(TOWER)
        self.assertEqual(info["size"], 15000)
        self.assertEqual(info["boxes"]["a"]["pos"], [-2990.0, -225.0, -25.0])
        self.assertEqual(info["boxes"]["b"]["pos"], [2650.0, -35.0, -25.0])
        self.assertEqual(brm.plan(TOWER, centre=[0.0, 0.0, 0.0], rng=random.Random(1))[0]["r0"], 15000.0)

    def test_the_battle_royale_maps_unchanged(self):
        self.assertEqual(brm.map_info(1021)["size"], 25000)
        self.assertEqual(brm.map_info(1011)["size"], 20000)
        self.assertEqual(brm.map_info(1022)["size"], 20000)

    def test_a_map_off_the_tbr_list_keeps_the_default(self):
        # Paloo (1027) isn't a Team Battle Royal map: no entry, the script's 11000
        self.assertEqual(brm.plan(1027, centre=[0.0, 0.0, 0.0], rng=random.Random(1))[0]["r0"], brm.DEFAULT_SIZE)


class DropSpots(unittest.TestCase):
    def test_on_the_path_point_nearest_each_zone(self):
        nodes = [[-2900.0, -300.0, 0.0], [-2000.0, -300.0, 300.0], [2600.0, -100.0, 50.0], [0.0, 0.0, 0.0]]
        with mock.patch.object(lf, "current_map", lambda: TOWER), \
                mock.patch.object(lf, "_mission_zone_spots", lambda *_a: []):
            got = lf._tbr_drop_spots(nodes, random.Random(1))
        self.assertEqual(got, [[-2900.0, -300.0, 0.0], [2600.0, -100.0, 50.0]])

    def test_without_zones_two_far_points_as_before(self):
        nodes = [[0.0, 0.0, 0.0], [5000.0, 0.0, 0.0], [100.0, 0.0, 0.0]]
        with mock.patch.object(lf, "current_map", lambda: 1027), \
                mock.patch.object(lf, "_mission_zone_spots", lambda *_a: []):
            got = lf._tbr_drop_spots(nodes, random.Random(1))
        self.assertEqual(len(got), 2)
        self.assertGreater(abs(got[0][0] - got[1][0]), 4000.0)


if __name__ == "__main__":
    unittest.main()
