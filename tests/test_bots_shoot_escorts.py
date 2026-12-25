# SPDX-License-Identifier: AGPL-3.0-only
"""Bots see an enemy Escort Drone as a target in the air, like the Observer (Nov 22). Trial
"bots_shoot_escorts"."""
import struct
import unittest

from sightline_dev import bots, drones


class BotsShootEscorts(unittest.TestCase):
    OBJ = 0x7FFF0013

    def setUp(self):
        saved = bots._STATE.get("shoot_escorts")
        self.addCleanup(lambda: bots._STATE.__setitem__("shoot_escorts", saved))
        players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(players)))
        with drones._lock:
            drones._OBJ[self.OBJ] = {"drone": 13, "owner": 0x4B1, "called": True, "hp": 300,
                                     "last12": struct.pack("<3h3h", 100, 200, 300, 0, 0, 0)}
        self.addCleanup(lambda: drones._OBJ.pop(self.OBJ, None))
        bots._PLAYERS[0x4B1] = {"team": 1}
        self.bot = {"team": 0, "pos": [0.0, 0.0, 0.0]}

    def test_on(self):
        bots._STATE["shoot_escorts"] = True
        got = [t for t in bots._ground_targets(self.bot) if t[0] == self.OBJ]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][2], bots.AIR_TARGET_HEIGHTS)
        self.assertEqual(bots._drone_aim_height(self.OBJ), bots.AIR_AIM_HEIGHT)

    def test_off(self):
        bots._STATE["shoot_escorts"] = False
        self.assertFalse([t for t in bots._ground_targets(self.bot) if t[0] == self.OBJ])

    def test_own_side_not_a_target(self):
        bots._STATE["shoot_escorts"] = True
        self.assertFalse([t for t in bots._ground_targets({"team": 1, "pos": [0.0, 0.0, 0.0]}) if t[0] == self.OBJ])


if __name__ == "__main__":
    unittest.main()
