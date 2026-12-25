# SPDX-License-Identifier: AGPL-3.0-only
"""_watch_tick on a server whose lanes module predates WATCH_ACCOUNTS (hot-reloaded login_flow, Nov 22: 424
snd_thread errors in 18 min on one server) puts the set there instead of raising."""
import unittest

from sightline_dev import lanes, login_flow


class WatchTickOldLanes(unittest.TestCase):
    def test_no_attribute_no_error(self):
        saved = lanes.__dict__.pop("WATCH_ACCOUNTS", None)
        self.addCleanup(lambda: setattr(lanes, "WATCH_ACCOUNTS", saved if saved is not None else frozenset()))
        saved_ms = login_flow.match_settings
        self.addCleanup(lambda: setattr(login_flow, "match_settings", saved_ms))
        login_flow.match_settings = lambda: dict(saved_ms(), watch_accounts=[12345])
        login_flow._watch_at[0] = -1e9
        login_flow._watch_tick(now=1e9)
        self.assertEqual(lanes.WATCH_ACCOUNTS, frozenset({12345}))


if __name__ == "__main__":
    unittest.main()
