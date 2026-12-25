# SPDX-License-Identifier: AGPL-3.0-only
"""Routes start where the bot can walk (Nov 14: on Rust a bot
ran into a stack of cargo boxes): the start point is the nearest nav point
in a clear straight line, and the bot skips it only when the next point is
in a clear straight line too (bots._start_node, bots._from_here)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, sight3d  # noqa: E402

VOX = 25.0


def boxes_grid():
    """1200 x 600 x 1200 cm from (0, -100, 0), a block of boxes at x 200-800,
    z 200-800, from the floor up to 300 cm."""
    sx, sy, sz, k = 48, 24, 48, 8
    fine = bytearray((sx * sy * sz + 7) // 8)
    bx, by, bz = -(-sx // k), -(-sy // k), -(-sz // k)
    blocks = bytearray((bx * by * bz + 7) // 8)
    for ix in range(8, 32):
        for iy in range(4, 16):
            for iz in range(8, 32):
                i = (ix * sy + iy) * sz + iz
                fine[i >> 3] |= 0x80 >> (i & 7)
                c = ((ix // k) * by + iy // k) * bz + iz // k
                blocks[c >> 3] |= 0x80 >> (c & 7)
    return sight3d.Grid((0.0, -100.0, 0.0), (sx, sy, sz), VOX, k, bytes(fine), bytes(blocks))


class RouteStart(unittest.TestCase):
    def setUp(self):
        self.saved_nav = dict(bots._NAV)
        self.saved = {k: bots._STATE.get(k) for k in ("sight3d", "walk_clear_start")}
        bots._STATE["sight3d"] = boxes_grid()
        bots._STATE["walk_clear_start"] = True

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved_nav)
        for k, v in self.saved.items():
            bots._STATE[k] = v

    def test_the_corner_point_is_kept_when_the_shortcut_cuts_through_boxes(self):
        # an L around the boxes: (0, 0) -> (0, 1000) -> (1000, 1000)
        bots.set_nav({"nodes": [[0.0, 0.0, 0.0], [0.0, 0.0, 1000.0], [1000.0, 0.0, 1000.0]],
                      "edges": [[1], [0, 2], [1]]})
        pos = [150.0, 0.0, 600.0]                       # west of the boxes
        here = bots._start_node(pos)
        self.assertEqual(here, 1)
        route = bots._route(here, 2)
        self.assertEqual(route, [1, 2])
        self.assertEqual(bots._from_here(pos, route), [1, 2])     # not straight to 2 through the boxes
        bots._STATE["walk_clear_start"] = False
        self.assertEqual(bots._from_here(pos, route), [2])        # as before

    def test_a_clear_shortcut_still_skips_the_start_point(self):
        bots.set_nav({"nodes": [[0.0, 0.0, 0.0], [0.0, 0.0, 1000.0], [1000.0, 0.0, 1000.0]],
                      "edges": [[1], [0, 2], [1]]})
        pos = [100.0, 0.0, 950.0]                       # by the corner, north-west of the boxes
        self.assertEqual(bots._from_here(pos, [1, 2]), [2])

    def test_the_nearest_point_behind_the_boxes_is_not_the_start(self):
        bots.set_nav({"nodes": [[-600.0, 0.0, -600.0], [500.0, 0.0, 1000.0]], "edges": [[1], [0]]})
        pos = [500.0, 0.0, 150.0]                       # south of the boxes; point 1 is nearer, behind them
        self.assertEqual(bots._nearest(pos), 1)
        self.assertEqual(bots._start_node(pos), 0)

    def test_without_a_grid_as_before(self):
        bots._STATE["sight3d"] = None
        bots.set_nav({"nodes": [[-600.0, 0.0, -600.0], [500.0, 0.0, 1000.0]], "edges": [[1], [0]]})
        pos = [500.0, 0.0, 150.0]
        self.assertEqual(bots._start_node(pos), 1)
        self.assertEqual(bots._from_here(pos, [1, 0]), [0])


if __name__ == "__main__":
    unittest.main()
