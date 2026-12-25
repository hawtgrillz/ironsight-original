# SPDX-License-Identifier: AGPL-3.0-only
"""login_flow._gil_switch (Nov 12: full lobbies): how often a busy
thread gives way to the socket readers, from match_settings gil_switch_ms."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402


class GilSwitch(unittest.TestCase):
    def setUp(self):
        self.saved = sys.getswitchinterval()

    def tearDown(self):
        sys.setswitchinterval(self.saved)

    def run_with(self, settings):
        with mock.patch.object(login_flow, "match_settings", return_value=settings), \
                mock.patch.object(login_flow, "_log_event"):
            login_flow._gil_switch()
            # read inside: the module's own thread applies the (patched) setting too
            return sys.getswitchinterval()

    def test_one_millisecond_unless_set(self):
        self.assertAlmostEqual(self.run_with({}), 0.001, places=6)

    def test_the_setting_and_its_bounds(self):
        self.assertAlmostEqual(self.run_with({"gil_switch_ms": 2}), 0.002, places=6)
        self.assertAlmostEqual(self.run_with({"gil_switch_ms": 500}), 0.05, places=6)
        self.assertAlmostEqual(self.run_with({"gil_switch_ms": "x"}), 0.001, places=6)

    def test_zero_is_pythons_own(self):
        self.run_with({"gil_switch_ms": 3})
        self.assertAlmostEqual(self.run_with({"gil_switch_ms": 0}), login_flow._GIL_DEFAULT, places=6)


if __name__ == "__main__":
    unittest.main()
