# SPDX-License-Identifier: AGPL-3.0-only
"""Bots and thin cover (Nov 3): a wall within 30 cm
of the player a bot aimed at was left out of the sight check, so bots shot
players hugging thin cover through it. 15 cm now."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, sight3d  # noqa: E402


def grid_with_wall(x0, x1):
    """A 10 m cube of 12.5 cm voxels with a solid wall between x0 and x1 cm."""
    v, n, k = 12.5, 80, 8
    bits = bytearray(n * n * n // 8 + 1)
    for ix in range(n):
        x = ix * v
        if not (x0 <= x < x1):
            continue
        for iy in range(n):
            for iz in range(n):
                i = (ix * n + iy) * n + iz
                bits[i >> 3] |= 0x80 >> (i & 7)
    nb = n // k
    blocks = bytes([0xFF]) * (nb * nb * nb // 8 + 1)
    return sight3d.Grid((0, 0, 0), (n, n, n), v, k, bytes(bits), blocks)


class SightSkip(unittest.TestCase):
    def setUp(self):
        saved = (bots._STATE.get("sight3d"), bots._STATE.get("sight_skip_cm"))
        self.addCleanup(lambda: (bots._STATE.__setitem__("sight3d", saved[0]),
                                 bots._STATE.__setitem__("sight_skip_cm", saved[1])))
        self.movers = bots._movers
        bots._movers = lambda: []
        self.addCleanup(setattr, bots, "_movers", self.movers)
        bots._STATE["sight_skip_cm"] = None

    def test_thin_wall_right_by_the_target_blocks(self):
        # a 12.5 cm wall from 500 to 512.5 cm, the player right behind it (20 cm from its near side)
        bots._STATE["sight3d"] = grid_with_wall(500.0, 512.5)
        bot, player = (100.0, 0.0, 400.0), (520.0, 0.0, 400.0)
        self.assertFalse(bots.line_of_sight(bot, player))
        bots._STATE["sight_skip_cm"] = 30.0          # the old skip saw through it
        self.assertTrue(bots.line_of_sight(bot, player))

    def test_open_ground_still_seen(self):
        bots._STATE["sight3d"] = grid_with_wall(900.0, 912.5)
        self.assertTrue(bots.line_of_sight((100.0, 0.0, 400.0), (532.5, 0.0, 400.0)))


if __name__ == "__main__":
    unittest.main()
