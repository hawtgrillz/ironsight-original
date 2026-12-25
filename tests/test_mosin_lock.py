# SPDX-License-Identifier: AGPL-3.0-only
"""The Mosin-Nagant is a test gun (Nov 8, the owner): no buying it, and anyone
else's class holding it is wiped."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

PLAYER, TESTER = 211, 1


def uid(item):
    return lf._ITEM_UID_BASE + int(lf.progress.data()["positions"][str(item)])


class MosinLock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (lf.EQUIP_PATH, lf.match_settings, lf.locked_for)
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.match_settings = lambda: {}
        mosin = {uid(i) for i in lf.MOSIN_ITEMS if str(i) in lf.progress.data()["positions"]}
        lf.locked_for = lambda aid: set() if aid == TESTER else set(mosin)

    def tearDown(self):
        lf.EQUIP_PATH, lf.match_settings, lf.locked_for = self.saved
        self.tmp.cleanup()

    def test_buying_it_is_refused_for_others(self):
        self.assertTrue(lf._goods_locked(PLAYER, 10061001))
        self.assertFalse(lf._goods_locked(TESTER, 10061001))
        ak = lf.progress.data()["weapons"]["1"]["goods"]
        self.assertFalse(lf._goods_locked(PLAYER, ak))

    def test_a_class_holding_it_is_wiped(self):
        eq = {str(PLAYER): {
            "1:0:0": lf._equip_reply(0, 1, 0, uid(1006)).hex(),       # the Mosin in loadout 2
            "1:0:1": lf._equip_reply(0, 1, 1, uid(1006)).hex(),
            "att:1:abc:0": "56" + "00" * 17,
            "0:0:0": lf._equip_reply(0, 0, 0, lf.DEFAULT_WEAPONS[0]).hex(),
            "name:1": "Sniper"},
            str(TESTER): {"1:0:0": lf._equip_reply(0, 1, 0, uid(1006)).hex()}}
        lf._write_json_atomic(lf.EQUIP_PATH, eq)
        self.assertEqual(lf._wipe_test_gun_classes(PLAYER), [1])
        self.assertEqual(lf._wipe_test_gun_classes(TESTER), [])
        mine = lf._load_json(lf.EQUIP_PATH, {})
        self.assertEqual(sorted(mine[str(PLAYER)]), ["0:0:0", "name:1"])      # loadout 1 kept
        self.assertIn("1:0:0", mine[str(TESTER)])
        self.assertEqual(lf._wipe_test_gun_classes(PLAYER), [])               # nothing left to wipe

    def test_switched_off(self):
        lf.match_settings = lambda: {"wipe_test_gun_classes": False}
        self.assertEqual(lf._wipe_test_gun_classes(PLAYER), [])


if __name__ == "__main__":
    unittest.main()
