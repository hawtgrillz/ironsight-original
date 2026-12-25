# SPDX-License-Identifier: AGPL-3.0-only
"""Duel (mode 50, Oct 26): one on one on its own two maps, first to 15 kills.
Official (11 replays): d0 with mode 50, FinishGame 15-12 and the like, both
players respawning on the maps' shared points. Ours played it as Free For All."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class DuelRules(unittest.TestCase):
    def test_a_one_on_one_team_deathmatch(self):
        self.assertIn(login_flow.DUEL, login_flow.TDM_VARIANTS)
        self.assertNotIn(login_flow.DUEL, login_flow.STAND_IN_MODES)
        self.assertIn(login_flow.DUEL, login_flow.NO_DRONE_MODES)
        self.assertEqual(login_flow.pick_quick_mode([50]), 50)
        self.assertEqual(login_flow.score_limit(50), 15)
        self.assertEqual(login_flow.bot_match_ms(50), 540000)

    def test_on_its_own_maps(self):
        seen = set()
        for _ in range(20):
            seen.update(login_flow.vote_maps(50, count=2))
        self.assertEqual(seen, {1023, 1026})
        self.assertEqual(login_flow.PVP_MAPS["duel"], 1023)
        tdm = login_flow._tdm_maps()
        for m in ("1023", "1026"):
            self.assertGreaterEqual(len(tdm[m]["spawns"]["0"]), 4)
            self.assertEqual(len(tdm[m]["reset"]), 30)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class DuelBots(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = True
        login_flow.match_settings = lambda: {"map": 1023, "bots_per_team": 4}

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved
        bots.TEAM_BOTS = None

    def test_one_bot_against_a_lone_player(self):
        login_flow.match_opening(5, mode=50)
        teams = sorted(b["team"] for b in bots._STATE["bots"].values())
        self.assertEqual(teams, [0])
        login_flow.match_opening(5, mode=1)                   # Team Deathmatch: 4 a side again
        self.assertEqual(len(bots._STATE["bots"]), 8)


if __name__ == "__main__":
    unittest.main()


class FreeForAllOnDuelMaps(unittest.TestCase):
    """Oct 29 (a player): a custom Free For All on Airport Duel put players on
    the roofs outside the arena; the map's own Duel points are the ones."""

    def test_spawns_stay_in_the_arena(self):
        from sightline_dev import login_flow as lf
        import json, os
        nav = json.load(open(os.path.join(os.path.dirname(lf.__file__), "map_nav.json")))
        saved = lf._last_quick_mode
        self.addCleanup(setattr, lf, "_last_quick_mode", saved)
        lf._last_quick_mode = 2
        for mid, name in ((1026, "airport_duel"), (1023, "duel")):
            sp = lf.map_spawns(mid)
            pts = [p for side in sp.values() for p in side]
            self.assertGreaterEqual(len(pts), 4, name)
            xs = [n[0] for n in nav[name]["nodes"]]
            zs = [n[2] for n in nav[name]["nodes"]]
            for p in pts:
                self.assertTrue(min(xs) - 300 <= p[0] <= max(xs) + 300 and min(zs) - 300 <= p[2] <= max(zs) + 300,
                                (name, p))
