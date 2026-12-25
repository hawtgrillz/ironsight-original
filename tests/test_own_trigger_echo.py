# SPDX-License-Identifier: AGPL-3.0-only
"""Own WeaponTrigger f0 back to the shooter (Nov 10:
the end-of-match highlight played their own shots silent)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class OwnTriggerEcho(unittest.TestCase):
    def setUp(self):
        real = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", real)

    def test_off_by_default(self):
        lf.match_settings = lambda: {}
        self.assertFalse(lf._self_echo(0xF0))
        self.assertTrue(lf._self_echo(0xF3))          # sub-actions as before

    def test_trigger_only(self):
        lf.match_settings = lambda: {"echo_own_trigger": True}
        self.assertTrue(lf._self_echo(0xF0))
        self.assertFalse(lf._self_echo(0xF1))
        lf.match_settings = lambda: {"echo_own_trigger": True, "echo_own_subactions": False}
        self.assertFalse(lf._self_echo(0xF3))


if __name__ == "__main__":
    unittest.main()
