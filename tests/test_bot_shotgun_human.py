# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' shotguns land as often as players' did ("bot_shotgun_human"), and sidearms on the ground without loose parts."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class Shotguns(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("modifier", "sidearm_drop_bare")}
        self.addCleanup(bots._STATE.update, saved)
        bots._STATE["modifier"] = None

    def test_share_by_distance_and_difficulty(self):
        got = [bots.shotgun_lands(d) for d in (200.0, 400.0, 900.0, 1400.0, 1900.0, 2900.0, 5000.0)]
        self.assertEqual(got, [0.43, 0.51, 0.46, 0.41, 0.22, 0.13, 0.05])
        bots._STATE["modifier"] = "bot_easy"
        self.assertLess(bots.shotgun_lands(400.0), 0.35)
        bots._STATE["modifier"] = "bot_normal"
        self.assertGreater(bots.shotgun_lands(400.0), 0.55)

    def test_a_sidearm_lies_bare_and_is_picked_up_whole(self):
        ref = struct.pack("<HHQ", 44, 32824, 0)
        pistol = struct.pack("<HHQ", 183, 31554, 0) + b"\x01" + ref + b"\xff\xff" * 4
        rifle = struct.pack("<HHQ", 5, 112, 0) + b"\x01" + ref + b"\xff\xff" * 4
        self.assertEqual(bots._ground_entry(pistol), pistol)
        bots._STATE["sidearm_drop_bare"] = True
        self.assertEqual(bots._ground_entry(rifle), rifle)
        msg = bots.lay_weapon(pistol, (0, 0, 0))
        self.assertNotIn(ref, msg)
        obj = struct.unpack_from("<I", msg, 2 + 13)[0]
        self.assertEqual(bots._WEAPON_DROPS[obj], pistol)
        got = bots.pickup_weapon(0x7d01, b"\xb3" + struct.pack("<I", obj))
        self.assertIn(ref, got[0])


if __name__ == "__main__":
    unittest.main()
