# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point starts without the per-team bot goals of an earlier match (Nov 22: on Cruise one team's
bots ran to the far side of the map, the goal a Search and Destroy match had left them). Trial "scp_clear_bot_roles"."""
import unittest

from sightline_dev import bots, login_flow


class ScpClearBotRoles(unittest.TestCase):
    def setUp(self):
        saved_obj = bots._STATE.get("objectives")
        saved_ms = login_flow.match_settings
        self.addCleanup(lambda: bots._STATE.__setitem__("objectives", saved_obj))
        self.addCleanup(lambda: setattr(login_flow, "match_settings", saved_ms))
        self.ms = saved_ms
        bots._STATE["objectives"] = {1: {"pos": [5000.0, 0.0, 5000.0], "bias": 0.9, "radius": 400.0}}

    def test_on_clears(self):
        login_flow.match_settings = lambda: dict(self.ms(), scp_clear_bot_roles=True)
        login_flow._scp_clear_bot_roles()
        self.assertEqual(bots._STATE["objectives"], {})
        bot = {"team": 1}
        self.assertEqual(bots._objective_for(bot)[0], bots._STATE.get("objective"))

    def test_off_keeps(self):
        login_flow.match_settings = lambda: dict(self.ms(), scp_clear_bot_roles=False)
        login_flow._scp_clear_bot_roles()
        self.assertEqual(list(bots._STATE["objectives"]), [1])


if __name__ == "__main__":
    unittest.main()
