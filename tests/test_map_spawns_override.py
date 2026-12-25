# SPDX-License-Identifier: AGPL-3.0-only
"""match_settings "map_spawns_override" (Nov 19, outside-map test): a map slot's spawns from the settings."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

OV = {"1018": {"team_a": [[0, 578, -1000], [100, 578, -1000]], "team_b": [[0, 578, 1000], [100, 578, 1000]],
               "all": [[0, 578, -1000], [0, 578, 1000]], "bounds_cm": [-2000, 0, -2000, 2000, 1500, 2000]}}


class Override(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)

    def use(self, settings):
        lf.match_settings = lambda: dict(settings)

    def test_off_by_default(self):
        self.use({})
        sp = lf._map_spawns(1018, mode=1)
        self.assertNotEqual(sp and sp.get("team_a"), OV["1018"]["team_a"])

    def test_the_slot_spawns_there_in_every_mode(self):
        self.use({"map_spawns_override": OV})
        for mode in (1, 2, 3, 5, 7, 42):
            sp = lf._map_spawns(1018, mode=mode)
            self.assertEqual(sp["team_a"], [[0.0, 578.0, -1000.0], [100.0, 578.0, -1000.0]])
            self.assertEqual(sp["team_b"][0], [0.0, 578.0, 1000.0])
            self.assertNotIn("bounds_cm", sp)

    def test_other_maps_untouched(self):
        self.use({"map_spawns_override": OV})
        self.use({})
        a = lf._map_spawns(1012, mode=1)
        self.use({"map_spawns_override": OV})
        self.assertEqual(lf._map_spawns(1012, mode=1), a)

    def test_needs_both_teams(self):
        self.use({"map_spawns_override": {"1018": {"team_a": [[0, 0, 0]]}}})
        sp = lf._map_spawns(1018, mode=1)
        self.assertNotEqual(sp and sp.get("team_a"), [[0.0, 0.0, 0.0]])


if __name__ == "__main__":
    unittest.main()
