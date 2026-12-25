# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 25, a player (a report, Mart): enemy bots respawned
on their side. With "scp_side_respawns" Secure Point respawns each team on its own base's half, as TDM does, and the
flip / half swap apply."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

MART = 1006


class ScpSides(unittest.TestCase):
    def spawns(self, settings, mode=14):
        with mock.patch.object(lf, "match_settings", lambda: settings):
            return lf.map_spawns(MART, mode=mode)

    def test_off_respawns_anywhere(self):
        sp = self.spawns({})
        self.assertTrue(sp.get("all"))
        self.assertNotIn("re_a", sp)

    def test_on_each_team_its_own_half(self):
        sp = self.spawns({"scp_side_respawns": True})
        self.assertNotIn("all", sp)
        self.assertGreaterEqual(len(sp["re_a"]), 3)
        self.assertGreaterEqual(len(sp["re_b"]), 3)

        def centre(ps):
            return (sum(p[0] for p in ps) / len(ps), sum(p[2] for p in ps) / len(ps))
        ca, cb = centre(sp["team_a"]), centre(sp["team_b"])
        for p in sp["re_a"]:
            self.assertLessEqual((p[0] - ca[0]) ** 2 + (p[2] - ca[1]) ** 2, (p[0] - cb[0]) ** 2 + (p[2] - cb[1]) ** 2)

    def test_side_mode(self):
        with mock.patch.object(lf, "match_settings", lambda: {"scp_side_respawns": True}):
            self.assertTrue(lf._side_mode(14))
            self.assertFalse(lf._side_mode(lf.FRN_MODE))       # Front Line keeps its fixed sets
            self.assertFalse(lf._side_mode(1))                 # TDM follows tdm_side_respawns
        with mock.patch.object(lf, "match_settings", lambda: {"tdm_side_respawns": True}):
            self.assertTrue(lf._side_mode(1))
            self.assertFalse(lf._side_mode(14))


if __name__ == "__main__":
    unittest.main()
