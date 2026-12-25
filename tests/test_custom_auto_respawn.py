# SPDX-License-Identifier: AGPL-3.0-only
"""Custom room matches: back at respawn_delay by themselves (players). In game type 1
the game's F waits for the room settings' +0x58 x 1000 ms (at least 1000 s),
so it never sends 8D there; the players waited for force_respawn."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots
ENT = 0x4C7
AID = 990077


class CustomAutoRespawn(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.saved = (bots.PLAYER_RESPAWN_SECONDS, bots.RESPAWN_DELAY_SECONDS, list(bots._STATE["timers"]),
                      login_flow.match_settings)
        bots._STATE["timers"].clear()
        bots.PLAYER_RESPAWN_SECONDS, bots.RESPAWN_DELAY_SECONDS = 5.0, 1.0
        bots._PLAYERS[ENT] = {"dead": True, "team": 1}
        bots.set_player_id(ENT, AID)
        login_flow.match_settings = lambda: {}

    def tearDown(self):
        bots.PLAYER_RESPAWN_SECONDS, bots.RESPAWN_DELAY_SECONDS = self.saved[0], self.saved[1]
        bots._STATE["timers"][:] = self.saved[2]
        login_flow.match_settings = self.saved[3]
        bots._PLAYERS.pop(ENT, None)
        bots._PIDS.pop(ENT, None)
        login_flow._CUSTOM_MATCH.discard(AID)

    def die(self):
        t0 = time.monotonic()
        once = bots.arm_respawn(ENT, lambda: self.calls.append(1))
        early = [when - t0 for when, fn in bots._STATE["timers"] if fn is once]
        return once, early

    def test_custom_room_player_comes_back_at_respawn_delay(self):
        login_flow._CUSTOM_MATCH.add(AID)
        once, early = self.die()
        self.assertEqual(len(early), 1)
        self.assertAlmostEqual(early[0], 1.0, delta=0.05)
        once()
        once()                                   # the 5 s force timer later: nothing more
        self.assertEqual(self.calls, [1])

    def test_quick_play_unchanged(self):
        _once, early = self.die()
        self.assertEqual(early, [])              # F (8D) or force_respawn, as before

    def test_setting_off(self):
        login_flow._CUSTOM_MATCH.add(AID)
        login_flow.match_settings = lambda: {"custom_auto_respawn": False}
        _once, early = self.die()
        self.assertEqual(early, [])

    def test_not_when_respawn_delay_is_the_force_time(self):
        login_flow._CUSTOM_MATCH.add(AID)
        bots.RESPAWN_DELAY_SECONDS = 5.0         # e.g. Secure Point: 5000 / 5000
        _once, early = self.die()
        self.assertEqual(early, [])


if __name__ == "__main__":
    unittest.main()
