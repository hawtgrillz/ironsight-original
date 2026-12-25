# SPDX-License-Identifier: AGPL-3.0-only
"""The S&D planter gets its own plant reward only, not the team's report too (Dec 17)."""
import threading
import unittest
from unittest import mock

from sightline_dev import bots, snd


class PlanterReward(unittest.TestCase):
    def test_planter_own_reward_mates_team_reward(self):
        shown = []
        state = {"lock": threading.RLock(), "bots": {}, "capture_reward_hook": lambda e, m: shown.append((e, m))}
        players = {1: {"team": 0}, 2: {"team": 0}, 3: {"team": 1}}
        with mock.patch.object(bots, "_STATE", state), mock.patch.object(bots, "_PLAYERS", players), \
                mock.patch.object(bots, "_PIDS", {1: 101, 2: 102, 3: 103}), \
                mock.patch.object(bots, "_STATS", {}), \
                mock.patch.object(bots, "_stat_key", lambda e: e), \
                mock.patch.object(bots, "reward_msg", lambda kr, pts: (kr, pts)), \
                mock.patch.object(bots, "contribution", lambda e: []), \
                mock.patch.object(snd, "_setting", lambda k, d=None: True):
            snd._team_points(0, snd.REWARD_TEAM_PLANT, 101)
            stats = dict(bots._STATS)
        self.assertEqual(sorted(shown), [(1, (snd.REWARD_PLANTER, snd.PLANTER_POINTS)),
                                         (2, (snd.REWARD_TEAM_PLANT, snd.TEAM_POINTS))])
        self.assertEqual(stats[1]["score"], snd.PLANTER_POINTS)
        self.assertEqual(stats[2]["score"], snd.TEAM_POINTS)
        self.assertNotIn(3, stats)


if __name__ == "__main__":
    unittest.main()
