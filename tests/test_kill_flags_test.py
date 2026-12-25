# SPDX-License-Identifier: AGPL-3.0-only
"""kill_flags_test: bits added to every bullet or melee kill's
KillPlayer flags, to see what the kill feed draws for the official bits
(0x2, 0x4, 0x80) whose meaning isn't known (Nov 10)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class KillFlagsTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(bots._STATE.__setitem__, "kill_flags_test", bots._STATE.get("kill_flags_test", 0))
        self.rifle = next(g for g, v in bots.GUNS.items() if v.get("type") == "bullet_ar")
        self.frag = next(g for g, v in bots.GUNS.items() if v.get("type") == "explosive" and g < 9000)

    def test_off_by_default(self):
        bots._STATE["kill_flags_test"] = 0
        self.assertEqual(bots.kill_flags(self.rifle), 0)

    def test_added_to_bullet_kills_only(self):
        bots._STATE["kill_flags_test"] = 0x4
        self.assertEqual(bots.kill_flags(self.rifle), 0x4)
        self.assertEqual(bots.kill_flags(self.frag), bots.KILL_FLAG_EXPLOSION)


if __name__ == "__main__":
    unittest.main()
