# SPDX-License-Identifier: AGPL-3.0-only
"""Robot achievements count every robot a player can be (Nov 5:
killing a player as ACE-01 gave no Robot Destruction progress)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class RobotCharacters(unittest.TestCase):
    def test_the_custom_gm_and_supporters_robots(self):
        self.assertEqual(lf.ROBOT_CHARACTERS, {3001, 1002, 1003, 39, 40, 11, 12, 10007, 10008, 10009, 10010, 10015})
        self.assertEqual(lf.GM_ROBOT_CHARACTERS, {1002, 1003})
        for char, robot in ((3001, True), (39, True), (40, True), (1002, True), (1003, True),   # 39 ACE-01, 40 RCE-01
                            (1001, False), (2001, False), (None, False)):
            with mock.patch.object(lf, "_character_of", return_value=char):
                self.assertEqual(lf._is_robot_entity(0x401), robot, char)

    def test_no_entity_no_character(self):
        self.assertIsNone(lf._character_of(None))
        self.assertIsNone(lf._character_of(0x7FFFFFF0))       # nobody


if __name__ == "__main__":
    unittest.main()
