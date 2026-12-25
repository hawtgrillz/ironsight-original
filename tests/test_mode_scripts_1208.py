# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 8: the server's mode rules against the original mode scripts (script\\mode\\gamemode_*.lua)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow  # noqa: E402


class ModeScripts(unittest.TestCase):
    def tearDown(self):
        bots.apply_rules(login_flow.mode_rule(1))

    def test_front_line_respawns_after_five_seconds(self):
        """gamemode_frn.lua: respawn_delay = force_respawn = DEF_VALUE_RESPAWN_BASE_TIME 5000."""
        rule = login_flow.mode_rule(3)
        self.assertEqual((rule["respawn_delay"], rule["force_respawn"]), (5000, 5000))

    def test_a_mode_without_timers_does_not_keep_the_last_ones(self):
        bots.apply_rules({"rule": "gamemode_gg", "respawn_delay": 1000})
        self.assertEqual(bots.PLAYER_RESPAWN_SECONDS, 1.0)
        bots.apply_rules({"rule": "gamemode_x"})
        self.assertEqual((bots.PLAYER_RESPAWN_SECONDS, bots.RESPAWN_DELAY_SECONDS, bots.SPAWN_PROTECT_SECONDS),
                         (5.0, 1.0, 3.0))


if __name__ == "__main__":
    unittest.main()
