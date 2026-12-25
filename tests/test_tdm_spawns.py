# SPDX-License-Identifier: AGPL-3.0-only
"""Team Deathmatch spawn points come from TDM matches only (Oct 24,
a player spawned outside the play area on Mart: 17 of Mart's points
were Capture the Flag bases, seen only in CTF recordings)."""
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "sightline_dev", "tdm_maps.json")


class TdmSpawns(unittest.TestCase):
    def setUp(self):
        with open(PATH, encoding="utf-8") as fh:
            self.maps = json.load(fh)["maps"]

    def test_mart_has_no_ctf_bases(self):
        pts = {tuple(p) for team in self.maps["1006"]["spawns"].values() for p in team}
        for ctf in ((2898, 99, 4673), (3200, 300, 2345), (-3820, 250, -512), (425, 115, 5285)):
            self.assertNotIn(ctf, pts)
        for team in ("0", "1"):
            self.assertGreaterEqual(len(self.maps["1006"]["spawns"][team]), 8)

    def test_spawn_facing(self):
        """A spawn faces the way the official server faced the nearest of
        its own spawn points (Oct 24: an Outpost defender spawned facing a
        wall)."""
        from sightline_dev import login_flow as lf
        # an official spawn point right there since the Oct 26 replays (-42; -36 from 2.5 m away before)
        self.assertEqual(lf.spawn_yaw(1011, [-2929, 415, -4740]), -42.0)
        self.assertEqual(round(lf.spawn_yaw(1011, [-522, 8, 5663])), -160)  # official point 12 cm off (Oct 26)
        self.assertIsNone(lf.spawn_yaw(1011, [20000, 0, 20000]))     # nothing official near
        self.assertIsNone(lf.spawn_yaw(9999, [0, 0, 0]))

    def test_every_map_has_spawns_for_both_teams(self):
        for mp, m in self.maps.items():
            for team in ("0", "1"):
                self.assertTrue(m["spawns"].get(team), f"{mp} team {team}")


if __name__ == "__main__":
    unittest.main()


class SpawnsFollowTheMatch(unittest.TestCase):
    """Oct 30 (a player, Tower): Gun Game from a custom room respawned players
    at the two team bases, because spawns followed the latest Quick Play
    request (a Team Deathmatch) instead of the match being played."""

    def test_the_matchs_own_mode_decides(self):
        from types import SimpleNamespace
        from unittest import mock
        from sightline_dev import login_flow as lf
        p = SimpleNamespace(launch_id=b"G" * 16)
        saved = lf._last_quick_mode
        self.addCleanup(setattr, lf, "_last_quick_mode", saved)
        lf._last_quick_mode = 1
        with mock.patch.dict(lf._match_mode, {p.launch_id: lf.GUNGAME}), \
                mock.patch.object(lf.matchstate.MATCH, "players", {p.launch_id: p}):
            sp = lf.map_spawns(1019)
            self.assertIn("all", sp)                       # Free For All points, everywhere
            self.assertGreaterEqual(len(sp["all"]), 8)
            tdm = lf.map_spawns(1019, mode=1)
            self.assertNotEqual(sorted(map(tuple, tdm["team_a"])), sorted(map(tuple, sp["team_a"])))
