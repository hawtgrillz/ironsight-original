# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (our sweep): Pistol Match Random (66) draws what the game's gamemode_info.xml says,
<random_mode>64,67</random_mode>, when match_settings "pistol_random_modes" says so (the original copy: [64, 67]);
unset keeps our servers' (64, 67, 68)."""
import json
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import login_flow as lf  # noqa: E402


class PistolRandom(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        saved = lf.match_settings
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)
        random.seed(17)

    def draws(self, n=200):
        return {lf._draw_random_mode(66) for _ in range(n)}

    def test_unset_is_as_before(self):
        self.assertEqual(self.draws(), {64, 67, 68})

    def test_the_games_own_draw(self):
        self.settings["pistol_random_modes"] = [64, 67]
        self.assertEqual(self.draws(), {64, 67})
        self.assertIn(lf.custom_room_mode({"c": 66}), (64, 67))
        self.assertTrue({lf.pick_quick_mode([66]) for _ in range(60)} <= {64, 67})

    def test_nothing_usable_falls_back(self):
        for bad in ([], [5, 14], "64,67", [True]):
            self.settings["pistol_random_modes"] = bad
            self.assertTrue(self.draws(60) <= {64, 67, 68}, bad)

    def test_other_modes_untouched(self):
        self.settings["pistol_random_modes"] = [64]
        self.assertEqual(lf._draw_random_mode(14), 14)

    def test_original_copy_says_so(self):
        with open(ROOT / "sightline_dev" / "original_settings.json", encoding="utf-8") as fh:
            self.assertEqual(json.load(fh).get("pistol_random_modes"), [64, 67])


if __name__ == "__main__":
    unittest.main()
