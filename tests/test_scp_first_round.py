# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point starts in the team bases from the first round (Nov 2); respawns still pick from all the points."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, scp  # noqa: E402

IRONWORK = 1020


class FirstRound(unittest.TestCase):
    def setUp(self):
        self.starts = scp.SCP_MAPS[str(IRONWORK)]["starts"]

    def test_both_teams_start_in_their_base(self):
        sp = lf.map_spawns(IRONWORK, mode=scp.MODE)
        self.assertEqual(sp["team_a"], [list(p) for p in self.starts["1"]])     # EDEN
        self.assertEqual(sp["team_b"], [list(p) for p in self.starts["0"]])     # NAF

    def test_respawns_keep_every_point(self):
        sp = lf.map_spawns(IRONWORK, mode=scp.MODE)
        self.assertGreater(len(sp["all"]), 12)
        base = {tuple(p) for t in ("0", "1") for p in self.starts[t]}
        self.assertTrue(any(tuple(p) not in base for p in sp["all"]))

    def test_the_rounds_after_use_the_same_points(self):
        sp = lf.map_spawns(IRONWORK, mode=scp.MODE)
        with mock.patch.object(scp, "map_data", lambda: scp.SCP_MAPS[str(IRONWORK)]):
            self.assertEqual(scp._start_for(1, 0), sp["team_a"][0])
            self.assertEqual(scp._start_for(0, 0), sp["team_b"][0])

    def test_team_deathmatch_is_unchanged(self):
        tdm = lf.map_spawns(IRONWORK, mode=61)
        self.assertNotEqual(tdm["team_a"], [list(p) for p in self.starts["1"]])

    def test_the_setting_turns_it_off(self):
        with mock.patch.object(lf, "match_settings", lambda: {"scp_base_start": False}):
            sp = lf.map_spawns(IRONWORK, mode=scp.MODE)
        self.assertNotEqual(sp["team_a"], [list(p) for p in self.starts["1"]])
