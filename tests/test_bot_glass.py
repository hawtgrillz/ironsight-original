# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' bullets break the windows they go through (Oct 30)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class BotShotGlass(unittest.TestCase):
    def setUp(self):
        self.saved_map = lf.current_map()
        lf.set_map(1027)
        self.addCleanup(lf.set_map, self.saved_map)
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        row = lf._glass_boxes(1027)[0]
        self.key = bytes.fromhex(row[0])
        b = [float(v) for v in row[1:7]]
        self.centre = ((b[0] + b[1]) / 2, (b[2] + b[3]) / 2, (b[4] + b[5]) / 2)

    def shot(self, dx):
        c = self.centre
        return lf.bot_shot_glass(0x2001, (c[0] - dx, c[1], c[2] - dx), (c[0] + dx, c[1], c[2] + dx), 10)

    def test_a_shot_through_a_window_hits_it_until_it_breaks(self):
        out = self.shot(800.0)
        mine = [m for m in out if m[1:9] == self.key]
        self.assertEqual(len(mine), 1)
        hp = struct.unpack_from("<f", mine[0], 9)[0]
        self.assertLess(hp, lf.static_start_hp(self.key))
        for _ in range(40):
            self.shot(800.0)
        self.assertLessEqual(lf._STATIC.get(self.key), 0.0)
        self.assertFalse([m for m in self.shot(800.0) if m[1:9] == self.key])    # broken: nothing more

    def test_a_shot_elsewhere_leaves_it(self):
        c = self.centre
        out = lf.bot_shot_glass(0x2001, (c[0] + 5000, c[1], c[2]), (c[0] + 6000, c[1], c[2]), 10)
        self.assertFalse([m for m in out if m[1:9] == self.key])

    def test_maps_without_data_do_nothing(self):
        lf.set_map(1019)
        self.assertEqual(lf.bot_shot_glass(0x2001, (0, 0, 0), (100, 0, 0), 10), [])


if __name__ == "__main__":
    unittest.main()
