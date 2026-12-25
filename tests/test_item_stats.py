# SPDX-License-Identifier: AGPL-3.0-only
"""ItemStat DB nodes go out at login, before the items (Create a Class crash)."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402


class ItemStats(unittest.TestCase):
    def setUp(self):
        self._ms = login_flow.match_settings
        login_flow.match_settings = lambda: {}

    def tearDown(self):
        login_flow.match_settings = self._ms

    def test_frames(self):
        frames = login_flow.item_stats()
        nodes = sum((len(f) - 1) // 9 for f in frames)
        self.assertEqual(nodes, 1806)
        for f in frames:
            self.assertEqual(f[0], 0xDB)
            self.assertEqual((len(f) - 1) % 9, 0)
            self.assertLessEqual(len(f), 8192)
        t, b, exp, level = struct.unpack_from("<BHih", frames[0], 1)
        self.assertEqual((exp, level), (0, 100))

    def test_level_setting_and_off(self):
        login_flow.match_settings = lambda: {"weapon_level": 7}
        self.assertEqual(struct.unpack_from("<h", login_flow.item_stats()[0], 8)[0], 7)
        login_flow.match_settings = lambda: {"item_stats": False}
        self.assertEqual(login_flow.item_stats(), [])

    def test_test_guns_get_a_node_for_those_who_hold_them(self):
        """Nov 10, a player: the M60E4 showed "LV.-1500119040": no node for its
        base 153 (nor the SA80's 13) in the game's item_list."""
        from unittest import mock

        def bases(frames):
            return {struct.unpack_from("<BH", f, 1 + 9 * i)[1] for f in frames for i in range((len(f) - 1) // 9)
                    if struct.unpack_from("<B", f, 1 + 9 * i)[0] == 0}
        with mock.patch.object(login_flow, "progress_state", lambda aid: None):
            with mock.patch.object(login_flow, "locked_for", lambda aid: set()):     # owns the test guns
                got = bases(login_flow.item_stats(5))
            self.assertTrue({153, 13} <= got)
            got = bases(login_flow.item_stats(6))                                     # everyone else
            self.assertFalse({153, 13} & got)
            self.assertEqual(sum((len(f) - 1) // 9 for f in login_flow.item_stats(6)), 1806)


if __name__ == "__main__":
    unittest.main()
