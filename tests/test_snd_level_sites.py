# SPDX-License-Identifier: AGPL-3.0-only
"""S&D plant spots for Cloud 9, Bio Lab and Hide inside their levels' plant areas (Dec 18).
Each site's bombsite trigger box (skypark.bsn, farm.bsn, hide.bsn: 3.6 x 4 m, centred on the site's desk, its floor at
the desk's base) is where the game takes a plant; the bots plant exactly at the stored spot. No official plant was
recorded on these maps; the desk stand-in lay outside the box on all six sites."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import snd, login_flow as lf  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
# bombsite box from the .bsn: centre (x, floor y, z), yaw, half extents across / along
BOXES = {"1005": {"a": ((-1455.0, 402.0, -900.0), 0.0), "b": ((1391.2, 605.0, -2841.1), 0.0)},
         "1015": {"a": ((-3092.0, 21.0, -3006.0), -180.0), "b": ((830.0, 300.0, -2391.0), -90.0)},
         "1016": {"a": ((-2381.0, 800.0, 5931.0), 90.0), "b": ((3785.5, 499.0, 1841.9), -100.0)}}
HALF = (180.0, 200.0)
NAMES = {"1005": "skypark", "1015": "farm", "1016": "hide"}


def local(p, centre, yaw):
    a = math.radians(yaw)
    dx, dz = p[0] - centre[0], p[2] - centre[2]
    return dx * math.cos(a) - dz * math.sin(a), dx * math.sin(a) + dz * math.cos(a)


class LevelSites(unittest.TestCase):
    def test_inside_the_plant_area_beside_the_desk(self):
        for m, boxes in BOXES.items():
            sites = snd.SND_MAPS[m]["sites"]
            for k, (centre, yaw) in boxes.items():
                p = sites[k]
                lx, lz = local(p, centre, yaw)
                self.assertLessEqual(abs(lx), HALF[0], (m, k))
                self.assertLessEqual(abs(lz), HALF[1], (m, k))
                self.assertEqual(p[1], centre[1], (m, k))                                  # on the site's floor
                self.assertTrue(140 <= math.hypot(p[0] - centre[0], p[2] - centre[2]) <= 230, (m, k))
                desk = lf.hazards.desks(m, snd.DESK_SITE_GROW)["ab".index(k)]
                self.assertFalse(desk.inside((p[0], p[1] + 50, p[2])), (m, k))

    def test_bots_reach_them(self):
        for m, name in NAMES.items():
            nodes = lf.map_nav(name)["nodes"]          # the bots' graph (map_nav.json plus the players' extra points)
            for k, p in snd.SND_MAPS[m]["sites"].items():
                d = min(math.hypot(n[0] - p[0], n[2] - p[2]) for n in nodes if abs(n[1] - p[1]) <= 150)
                self.assertLessEqual(d, snd.BOT_PLANT_RADIUS - 25, (m, k))     # a bot on it is in plant range

    def test_stored_spots_come_first(self):
        for m in BOXES:
            with mock.patch.dict(snd.S, {"map": m}):
                self.assertEqual(snd._sites(), snd.SND_MAPS[m]["sites"])


if __name__ == "__main__":
    unittest.main()
