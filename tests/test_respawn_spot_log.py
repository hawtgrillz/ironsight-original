# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 16, a player ("TDM Spawn Points", Mart): they respawned among enemies. Each player respawn is logged
(player_respawn) with the nearest living enemy's distance and how many stood within the safe distance."""
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf  # noqa: E402


class RespawnSpotLog(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))
        bots._PLAYERS.clear()
        res = dict(bots._RESERVED)
        self.addCleanup(lambda: (bots._RESERVED.clear(), bots._RESERVED.update(res)))
        bots._RESERVED.clear()
        self.addCleanup(bots._STATE.__setitem__, "bots", bots._STATE.get("bots", {}))
        bots._STATE["bots"] = {}
        self.addCleanup(bots._STATE.__setitem__, "spawn_avoid_drones", bots._STATE.get("spawn_avoid_drones", True))
        bots._STATE["spawn_avoid_drones"] = False
        self.events = []
        log = lf._log_event
        self.addCleanup(setattr, lf, "_log_event", log)
        lf._log_event = lambda ev, **kw: self.events.append((ev, kw))
        self.player = types.SimpleNamespace(launch_id=0x7301, account_id=55, entity=0x7301)

    def test_nearest_enemy_and_count_within_the_safe_distance(self):
        bots._PLAYERS[0x7302] = {"team": 0, "pos": [300.0, 0.0, 400.0]}       # an enemy 5 m away
        bots._PLAYERS[0x7303] = {"team": 0, "pos": [4000.0, 0.0, 0.0]}        # one 40 m away
        bots._PLAYERS[0x7304] = {"team": 1, "pos": [10.0, 0.0, 0.0]}          # a teammate: not counted
        with mock.patch.object(lf, "player_team", return_value=1), mock.patch.object(lf, "current_map", return_value=1022):
            lf._log_respawn_spot(self.player, 0x7301, (0.0, 0.0, 0.0))
        ev = [kw for e, kw in self.events if e == "player_respawn"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["near_cm"], 500)
        self.assertEqual(ev[0]["enemies"], 2)
        self.assertEqual(ev[0]["within_safe"], 1)
        self.assertEqual(ev[0]["pos"], [0, 0, 0])

    def test_off(self):
        with mock.patch.object(lf, "match_settings", return_value={"respawn_log": False}):
            lf._log_respawn_spot(self.player, 0x7301, (0.0, 0.0, 0.0))
        self.assertFalse(self.events)


if __name__ == "__main__":
    unittest.main()
