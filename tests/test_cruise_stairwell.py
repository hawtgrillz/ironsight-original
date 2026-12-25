# SPDX-License-Identifier: AGPL-3.0-only
"""Cruise's north curved stairwell (Nov 11: a bot on the upper
stairs shot them at the bar, from behind the curved white stairwell wall).
The level meshes have the south stairwell's tiled walls (#opt377, #opt378)
and no north copy, though the north stairs are the south's mirrored about
z = 95; tools/sightgrid.py MIRRORED_WALLS puts the mirrored walls into
map_sight/cruise.bin."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import sight3d  # noqa: E402

MIRROR_Z = 190.0


def mirrored(p):
    return (p[0], p[1], MIRROR_Z - p[2])


class CruiseStairwell(unittest.TestCase):
    def setUp(self):
        self.g = sight3d.grid_for("cruise")
        if self.g is None:
            self.skipTest("no cruise sight grid")

    def test_upper_stairs_to_the_bar_blocked_on_both_sides(self):
        # mid-stairs eyes to a chest at the bar: the stairwell's walls are between
        for eyes, chest in (((345.0, 341.0, 1995.0), (20.0, 81.0, 100.0)),
                            ((275.0, 421.0, 2130.0), (33.0, 81.0, 400.0)),
                            ((345.0, 341.0, 1995.0), (-300.0, 81.0, 753.0))):
            self.assertFalse(self.g.clear(eyes, chest, 15.0, 15.0), (eyes, chest))
            self.assertFalse(self.g.clear(mirrored(eyes), mirrored(chest), 15.0, 15.0), "south")

    def test_official_shots_out_of_the_stairwell_stay_clear(self):
        # official C 90 lines fired from the north stairs, west out of the stairwell
        for eyes, hit in (((417.0, 289.0, 1919.0), (-608.0, 109.0, 1683.0)),
                          ((411.0, 305.0, 1948.0), (-582.0, 161.0, 1689.0)),
                          ((233.0, 208.0, 1846.0), (-552.0, 28.0, 2070.0))):
            self.assertTrue(self.g.clear(eyes, hit, 30.0, 30.0), (eyes, hit))


if __name__ == "__main__":
    unittest.main()
