# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's containers where the game hangs them (Dec 17; map_oceanfront.wpg from the
game's install).

oceanship.b3d hangs each of its twelve containers on a NAMED bone (con_01 ... con_12), and the bones in oceanship.msh
are not in that order. tools/oceanfront_ship.py took them in file order, so most bones got another container's mesh:
- bone con_01 (x -211..39 once docked) got ocean_con03, a closed box, where the game hangs ocean_con01, which is open.
  Official players stood inside it at deck height after docking (two ship_decks.json cells wholly inside it, heat
  277-295); our grid had it closed. It has a doorway in each end.
- con_07 at the stern got ocean_con02 (6 m along x) where the game has ocean_con03 (6 m along z): the "closed box" at
  about (-2700, 516, -350) was the overlap of two wrong meshes; nothing stands there.

The ship's three grids (map_sight/oceanfront_ship*.bin) are rebuilt with each container on its own bone; the bots'
path points inside the open container and at the stern are joined to the deck (hazards.SHIP_DECK_JOINS), closed until
the ship docks, like the bow's."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
START = 1000.0


def _docked_walls(t):
    hazards._S.clear()
    hazards._ship_sent(1007, {hazards.SHIPS[1007]["start"]}, START)
    return hazards.ship_walls(1007, START + t)


@unittest.skipUnless((ROOT / "map_sight" / "oceanfront_ship_fixed.bin").exists(), "no Oceanfront ship grids")
class OpenContainer(unittest.TestCase):
    def tearDown(self):
        hazards._S.clear()

    def test_the_open_container_is_open_at_both_ends(self):
        # ocean_con01 has a doorway in each end wall: the west end's (z -648) at x -196..-92, the east end's (z -47) at
        # x -76..20 (the grid's slices); the bots' points are inside it on both sides (x -162..-129 and -36..-21)
        for t in (100.0, 200.0):
            walls = _docked_walls(t)
            for h in (25.0, 60.0, 120.0):
                y = 524.0 + h
                west, east = (-140.0, y, -360.0), (-30.0, y, -360.0)
                self.assertTrue(all(w.clear(west, (-140.0, y, -720.0), 0.0, 0.0) for w in walls), (t, h))
                self.assertTrue(all(w.clear(east, (-30.0, y, 30.0), 0.0, 0.0) for w in walls), (t, h))
                # beside each doorway the end wall stands
                self.assertFalse(all(w.clear(east, (-30.0, y, -720.0), 0.0, 0.0) for w in walls), (t, h))
                self.assertFalse(all(w.clear(west, (-140.0, y, 30.0), 0.0, 0.0) for w in walls), (t, h))

    def test_its_floor_and_roof(self):
        walls = _docked_walls(200.0)
        floors = [w.floor_below(-80.0, 600.0, -360.0, 200.0) for w in walls]
        self.assertTrue(any(f is not None and 500.0 <= f <= 540.0 for f in floors), floors)     # walkable floor
        over = [w.floor_below(-80.0, 800.0, -360.0, 60.0) for w in walls]
        self.assertTrue(any(f is not None for f in over))                                        # and a roof

    def test_nothing_closed_at_the_stern_points(self):
        walls = _docked_walls(200.0)
        for h in (60.0, 120.0):
            a, b = (-2700.0, 516.0 + h, -350.0), (-2550.0, 516.0 + h, -350.0)
            self.assertTrue(all(w.clear(a, b, 0.0, 0.0) for w in walls), h)


@unittest.skipUnless((ROOT / "map_nav.json").exists(), "no path data")
class JoinsInsideAndAtTheStern(unittest.TestCase):
    def test_joins_listed(self):
        ends = [a for a, _b in hazards.SHIP_DECK_JOINS[1007]]
        self.assertTrue(any(-170 < p[0] < -15 and -600 < p[2] < -140 for p in ends))      # inside the open container
        self.assertEqual(sum(1 for p in ends if -2730 < p[0] < -2640), 3)                  # the stern's
        for a, b in hazards.SHIP_DECK_JOINS[1007]:
            self.assertLess(((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5, 400.0)
            self.assertLessEqual(abs(a[1] - b[1]), bots.NAV_LOW_RISE)


if __name__ == "__main__":
    unittest.main()
