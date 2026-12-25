# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 11, a player (Station Resource Takeover): a bomber whose spawn no player passed stood there all match.
With nobody in sight a bomber now heads for the nearest living enemy player."""
import unittest

from sightline_dev import bots


class BomberHunt(unittest.TestCase):
    def setUp(self):
        self.saved_players = dict(bots._PLAYERS)
        self.saved = bots._STATE.get("bomber_hunt")
        self.addCleanup(self.restore)
        bots._PLAYERS.clear()

    def restore(self):
        bots._PLAYERS.clear()
        bots._PLAYERS.update(self.saved_players)
        bots._STATE["bomber_hunt"] = self.saved

    def test_nearest_enemy_player(self):
        bots._STATE["bomber_hunt"] = True
        bots._PLAYERS[1] = {"pos": [1000.0, 0.0, 0.0], "team": 1}
        bots._PLAYERS[2] = {"pos": [300.0, 0.0, 0.0], "team": 1}
        bots._PLAYERS[3] = {"pos": [100.0, 0.0, 0.0], "team": 0}               # a teammate
        bots._PLAYERS[4] = {"pos": [50.0, 0.0, 0.0], "team": 1, "dead": True}   # dead
        bomber = {"pos": [0.0, 0.0, 0.0], "team": 0, "bomber": True}
        self.assertEqual(bots._bomber_hunt(bomber), [300.0, 0.0, 0.0])

    def test_off_or_nobody(self):
        bomber = {"pos": [0.0, 0.0, 0.0], "team": 0, "bomber": True}
        bots._STATE["bomber_hunt"] = True
        self.assertIsNone(bots._bomber_hunt(bomber))
        bots._PLAYERS[1] = {"pos": [1000.0, 0.0, 0.0], "team": 1}
        bots._STATE["bomber_hunt"] = False
        self.assertIsNone(bots._bomber_hunt(bomber))


if __name__ == "__main__":
    unittest.main()
