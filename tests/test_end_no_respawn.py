# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 11, a player (Station Team Deathmatch): a bot killed 5 s before the end came back 10 ms after the end
screen (3b 0e) went out, and their game stayed on its respawn after the highlight. Once the match is decided, no bot
or player respawn timer brings anyone back."""
import time
import unittest

from sightline_dev import bots, login_flow  # noqa: F401  (login_flow sets the hook)


class EndNoRespawn(unittest.TestCase):
    def setUp(self):
        keys = ("finished", "timers", "match_over_hook")
        self.saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(bots._STATE.update, self.saved)
        self.addCleanup(bots._PLAYERS.pop, 0x7123, None)
        bots._STATE["timers"] = []
        bots._STATE["match_over_hook"] = login_flow._no_respawn_now

    def test_player_timer_does_nothing_once_decided(self):
        called = []
        bots._PLAYERS[0x7123] = {"dead": True}
        once = bots.arm_respawn(0x7123, lambda: called.append(1))
        bots._STATE["finished"] = True
        once()
        self.assertEqual(called, [])
        bots._STATE["finished"] = False
        once()
        self.assertEqual(called, [1])

    def test_hook_follows_the_finished_flag(self):
        bots._STATE["finished"] = False
        self.assertFalse(bots._no_respawn_now())
        bots._STATE["finished"] = True
        self.assertTrue(bots._no_respawn_now())

    def test_setting_off(self):
        bots._STATE["finished"] = True
        saved = login_flow.match_settings
        login_flow.match_settings = lambda: {"end_no_respawn": False}
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        self.assertFalse(bots._no_respawn_now())


if __name__ == "__main__":
    unittest.main()
