# SPDX-License-Identifier: AGPL-3.0-only
"""The magazine box 7014 (ingame_item_info.xml ammo_full_box, give_type ammo_full) fills every gun as 7017 does (Dec 21; "ammo_full_box_fills")."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class FullBoxes(unittest.TestCase):
    def test_7014_fills_with_the_setting(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertEqual(lf._loot_full_boxes(), (7017,))
        with mock.patch.object(lf, "match_settings",
                               lambda: {"ammo_full_box_fills": True, "loot_mag_items": [7014, 7016, 7017]}):
            self.assertEqual(set(lf._loot_full_boxes()), {7014, 7017})
            self.assertEqual(lf._loot_mags(), (7014, 7016, 7017))


if __name__ == "__main__":
    unittest.main()
