# SPDX-License-Identifier: AGPL-3.0-only
"""A level's water as a grid (Nov 21, Riverside's developers' layout): <map>_water.json replaces the map's hazard
boxes with one always-on water hazard; without the file the boxes stay."""
import base64
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import hazards as hz  # noqa: E402

RIVERSIDE = 1012


def grid_file(d):
    nx, nz = 8, 6                     # 1 m cells from (-400, -300): water in the column i == 2 and the row k == 4
    bits = bytearray((nx * nz + 7) // 8)
    for k in range(nz):
        for i in range(nx):
            if i == 2 or k == 4:
                n = k * nx + i
                bits[n >> 3] |= 1 << (n & 7)
    p = os.path.join(d, 'riverside_water.json')
    json.dump({'x0': -400, 'z0': -300, 'cell': 100, 'nx': nx, 'nz': nz, 'feet_max': -50,
               'bits': base64.b64encode(bytes(bits)).decode()}, open(p, 'w'))
    return p


class WaterGrid(unittest.TestCase):
    def setUp(self):
        self.saved = list(hz.HAZARDS[RIVERSIDE])
        self.addCleanup(hz.HAZARDS.__setitem__, RIVERSIDE, self.saved)
        hz.HAZARDS[RIVERSIDE] = list(hz.BOX_HAZARDS[RIVERSIDE])      # as with no water file beside hazards.py
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_no_file_keeps_the_boxes(self):
        self.assertFalse(hz.load_water(RIVERSIDE, os.path.join(self.tmp.name, 'none.json')))
        self.assertIn('static', hz.HAZARDS[RIVERSIDE][0])

    def test_the_grid_kills_only_in_the_water(self):
        self.assertTrue(hz.load_water(RIVERSIDE, grid_file(self.tmp.name)))
        self.assertEqual(len(hz.HAZARDS[RIVERSIDE]), 1)
        hz.reset(RIVERSIDE)
        self.assertEqual(hz.due(RIVERSIDE, 100.0), [0])
        self.assertTrue(hz.inside(RIVERSIDE, (-150, -120, 0), 0, 100.0))       # column 2, in the water
        self.assertTrue(hz.inside(RIVERSIDE, (300, -200, 150), 0, 100.0))      # row 4
        self.assertFalse(hz.inside(RIVERSIDE, (-150, 0, 0), 0, 100.0))         # over it, on a quay or a bridge
        self.assertFalse(hz.inside(RIVERSIDE, (50, -120, 0), 0, 100.0))        # dry cell
        self.assertFalse(hz.inside(RIVERSIDE, (5000, -120, 0), 0, 100.0))      # off the grid
        self.assertIsNone(hz.event(RIVERSIDE, 1, 0))
        self.assertEqual(hz.kill_flag(RIVERSIDE, 0), 0x40)

    def test_the_bus_bridge_span_after_its_collapse(self):
        p = grid_file(self.tmp.name)
        w = json.load(open(p))
        w['collapse'] = {'c': [-1675.0, 600.0, -435.0], 'yaw': -67.0, 'half': [535.0, 200.0, 1250.0]}
        json.dump(w, open(p, 'w'))
        self.assertTrue(hz.load_water(RIVERSIDE, p))
        self.assertEqual(len(hz.HAZARDS[RIVERSIDE]), 2)
        hz.reset(RIVERSIDE)
        hz.due(RIVERSIDE, 100.0)
        on_deck = (-1675.0 + 0.92 * 1000.0, 505.0, -435.0 + 0.39 * 1000.0)      # 10 m along the deck
        beside = (-1675.0 + 0.39 * 800.0, 505.0, -435.0 - 0.92 * 800.0)          # 8 m to its side
        self.assertFalse(hz.inside(RIVERSIDE, on_deck, 1, 100.0))                  # standing: no collapse yet
        nodes = [list(on_deck), list(beside), [-1675.0, 500.0, -435.0]]
        edges = [[2], [], [0]]
        self.assertEqual(hz.zone_blocked_links(RIVERSIDE, nodes, edges), set())
        hz.on_sent(RIVERSIDE, [b"\x98" + bytes([len(hz.COLLAPSE_EVENT)]) + hz.COLLAPSE_EVENT + bytes(42)], now=101.0)
        self.assertTrue(hz.inside(RIVERSIDE, on_deck, 1, 101.1))
        self.assertFalse(hz.inside(RIVERSIDE, beside, 1, 101.1))
        self.assertFalse(hz.inside(RIVERSIDE, (on_deck[0], 0.0, on_deck[2]), 1, 101.1))   # the bank far under it
        self.assertEqual(hz.zone_blocked_links(RIVERSIDE, nodes, edges), {(0, 2), (2, 0)})
        self.assertIn(1, hz.due(RIVERSIDE, 101.2))

    def test_a_short_file_is_refused(self):
        p = os.path.join(self.tmp.name, 'bad.json')
        json.dump({'x0': 0, 'z0': 0, 'cell': 100, 'nx': 100, 'nz': 100, 'feet_max': 0, 'bits': 'AA=='}, open(p, 'w'))
        self.assertFalse(hz.load_water(RIVERSIDE, p))
        self.assertIn('static', hz.HAZARDS[RIVERSIDE][0])


if __name__ == '__main__':
    unittest.main()
