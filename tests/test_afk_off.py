# SPDX-License-Identifier: AGPL-3.0-only
"""No AFK kick on the test server (Nov 21, the owner): StartGame's second u32 after the
port is 1 with match setting "afk_off", else 0 (the launcher's patched exe
skips its AFK check when that byte isn't 0)."""
import unittest

from sightline_dev import login_flow


class AfkOff(unittest.TestCase):
    def setUp(self):
        self.saved = login_flow.match_settings
        self.settings = {}
        login_flow.match_settings = lambda: dict(self.saved(), **self.settings)

    def tearDown(self):
        login_flow.match_settings = self.saved

    def test_off_by_default(self):
        self.settings["afk_off"] = False
        self.assertEqual(login_flow.start_game_afk_off(), 0)

    def test_bug_hunters(self):
        self.settings["afk_off"] = True
        self.assertEqual(login_flow.start_game_afk_off(), 1)

    def test_only_true_counts(self):
        self.settings["afk_off"] = "yes"
        self.assertEqual(login_flow.start_game_afk_off(), 0)


if __name__ == "__main__":
    unittest.main()
