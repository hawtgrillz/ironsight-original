# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 4: the Mission menu plays the scripted missions (29 EMP, 32 Demolition) with "quick_missions" on."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class QuickMissions(unittest.TestCase):
    def settings(self, **kw):
        return mock.patch.object(lf, "match_settings", lambda: dict(kw))

    def test_stand_in_by_default(self):
        with self.settings(mission_scripts=True):
            self.assertEqual(lf._quick_playable([29]), [])
            self.assertEqual(lf.pick_quick_mode([29]), lf.STAND_IN_MODES[29])

    def test_the_mission_itself_when_on(self):
        with self.settings(mission_scripts=True, quick_missions=True):
            self.assertEqual(lf._quick_playable([29]), [29])
            self.assertEqual(lf._quick_playable([32]), [32])
            self.assertEqual(lf.pick_quick_mode([32]), 32)

    def test_needs_the_scripts(self):
        with self.settings(quick_missions=True):
            self.assertEqual(lf._quick_playable([29]), [])

    def test_other_hidden_modes_stay_hidden(self):
        with self.settings(mission_scripts=True, quick_missions=True):
            self.assertEqual(lf._quick_playable([23, 54, 45, 48]), [])

    def test_takeover_and_cyborg_when_listed_and_on(self):
        with self.settings(quick_raw_modes=[23, 54], takeover_waves=True, cyborg_infection=True):
            self.assertEqual(lf._quick_playable([23, 54]), [23, 54])
        with self.settings(quick_raw_modes=[23], takeover_waves=True, cyborg_infection=True):
            self.assertEqual(lf._quick_playable([23, 54]), [23])
        with self.settings(quick_raw_modes=[23, 54]):
            self.assertEqual(lf._quick_playable([23, 54]), [])
        with self.settings(quick_raw_modes=[45, 48], takeover_waves=True):
            self.assertEqual(lf._quick_playable([45, 48]), [])           # Battle Royale needs brm_royale
        with self.settings(quick_raw_modes=[45, 48], brm_royale=True):
            self.assertEqual(lf._quick_playable([45, 48]), [45])         # Ranked Match never


if __name__ == "__main__":
    unittest.main()
