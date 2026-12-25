# SPDX-License-Identifier: AGPL-3.0-only
"""Loot that needs F (Nov 15: Cyborg loot and the bombers' EMP
Grenades): bots.place_item's pickup field, 5 as the kill drops, or 4 as the
official Cyborg loot (login_flow "loot_pick_kind")."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402


class LootPick(unittest.TestCase):
    def tail(self, msg):
        return struct.unpack_from("<IIHI", msg, len(msg) - 14)

    def test_the_field(self):
        m = bots.place_item(5012, (0.0, 0.0, 0.0))
        self.addCleanup(bots.pickup_drop, 1, b"\xb3" + m[14:18])
        self.assertEqual(self.tail(m), (2, 5, 0, 0))
        m = bots.place_item(5012, (0.0, 0.0, 0.0), 4)
        self.addCleanup(bots.pickup_drop, 1, b"\xb3" + m[14:18])
        self.assertEqual(self.tail(m), (2, 4, 0, 0))

    def test_the_setting(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertEqual(lf._loot_pick_kind(), 5)
        with mock.patch.object(lf, "match_settings", lambda: {"loot_pick_kind": 4}):
            self.assertEqual(lf._loot_pick_kind(), 4)


if __name__ == "__main__":
    unittest.main()
