# SPDX-License-Identifier: AGPL-3.0-only
"""The first spawn by the match's own mode (Nov 22: Custom S&D on Island, EDEN started in the NAF base in
round 1 only). EnterGame's spawn took the spawn rules of the latest Quick Play (Team Deathmatch's bases); with "spawn_mode_of_match" it takes the match's mode (Search and Destroy's official round-start points)."""
import unittest

from sightline_dev import login_flow, matchstate


class SpawnModeOfMatch(unittest.TestCase):
    def setUp(self):
        saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        saved_last, saved_map, saved_ms = login_flow._last_quick_mode, login_flow.current_map, login_flow.match_settings
        self.addCleanup(lambda: setattr(login_flow, "_last_quick_mode", saved_last))
        self.addCleanup(lambda: setattr(login_flow, "current_map", saved_map))
        self.addCleanup(lambda: setattr(login_flow, "match_settings", saved_ms))
        login_flow._last_quick_mode = 1          # a Team Deathmatch queue just before
        login_flow.current_map = lambda: 1014    # Island
        self.saved_ms = saved_ms

    def _with(self, on):
        login_flow.match_settings = lambda: dict(self.saved_ms(), spawn_mode_of_match=on)

    def test_snd_round_one_eden_south(self):
        self._with(True)
        sp = login_flow._entry_spawns(5)
        snd_eden = login_flow.snd.SND_MAPS["1014"]["spawns"]["0"]["1"]
        self.assertEqual([list(p) for p in sp["team_a"]], [list(p) for p in snd_eden])
        self.assertTrue(all(p[2] < 0 for p in sp["team_a"]))       # EDEN's side 0 start: the south

    def test_off_as_before(self):
        self._with(False)
        self.assertEqual(login_flow._entry_spawns(5), login_flow.map_spawns())

    def test_no_mode_as_before(self):
        self._with(True)
        self.assertEqual(login_flow._entry_spawns(None), login_flow.map_spawns())


if __name__ == "__main__":
    unittest.main()
