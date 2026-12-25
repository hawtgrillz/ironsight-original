# SPDX-License-Identifier: AGPL-3.0-only
"""The modes each map runs, against the game's own lists (Dec 18, Titan, Observatory, Ironwork, Outpost). mode_rules.json "maps" is each mode's random_map from the game's
gamemode_info.xml (the Steam install's script.wpg; no Revival package overrides it). Every mode the game lists a map
under must be one our rooms and Quick Play accept there (mode_maps, map_fits_mode: a room on a map that doesn't fit
is refused with "can't be played on ... yet"). The counts are the game's: Titan 27 modes, Observatory 29, Ironwork
19, Outpost 24."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

RULES = json.loads((Path(__file__).resolve().parents[1] / "sightline_dev" / "mode_rules.json").read_text(encoding="utf-8"))
GAME_COUNT = {1001: 27, 1004: 29, 1008: 19, 1011: 24}


def listed(map_id):
    return sorted(int(k) for k, v in RULES.items() if k.isdigit() and map_id in (v.get("maps") or []))


class MapModeLists(unittest.TestCase):
    def test_the_games_counts(self):
        for m, n in GAME_COUNT.items():
            self.assertEqual(len(listed(m)), n, m)

    def test_every_listed_mode_is_accepted(self):
        for settings in ({}, {"tdm_map_modes": []}):
            with mock.patch.object(lf, "match_settings", lambda s=settings: s):
                for m in GAME_COUNT:
                    for mode in listed(m):
                        self.assertIn(m, lf.mode_maps(mode), (m, mode, settings))
                        self.assertTrue(lf.map_fits_mode(mode, m), (m, mode, settings))

    def test_only_the_one_gun_widening_adds_modes(self):
        """Beyond the game's lists only the one-gun modes (the owner's pick) and the raw
        Ranked Match on Search and Destroy's maps add these maps; with "tdm_map_modes": [] the one-gun ones go."""
        modes = [int(k) for k in RULES if k.isdigit()]
        with mock.patch.object(lf, "match_settings", lambda: {"tdm_map_modes": []}):
            for m in GAME_COUNT:
                extra = {mode for mode in modes if m in lf.mode_maps(mode)} - set(listed(m))
                self.assertLessEqual(extra, {48}, m)


if __name__ == "__main__":
    unittest.main()
