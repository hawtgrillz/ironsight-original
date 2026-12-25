# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 8, a player: the game names the loadout picked on the Equipment
screen (70 05 <u8>), and the store's Use puts a bought gun in that one."""

import os
import struct
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

AID = 42


class SelectedLoadout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (lf.EQUIP_PATH, lf.progress_state, lf._owned_uids, lf.locked_for)
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf._write_json_atomic(lf.EQUIP_PATH, {"_active": {str(AID): 0}})
        self.gun = lf._ITEM_UID_BASE + int(lf.progress.data()["positions"]["1004"])   # AN94
        lf.progress_state = lambda aid, **kw: None
        lf._owned_uids = lambda aid: None
        lf.locked_for = lambda aid: set()
        self.s = types.SimpleNamespace(account_id=AID, push=None)

    def tearDown(self):
        lf.EQUIP_PATH, lf.progress_state, lf._owned_uids, lf.locked_for = self.saved
        self.tmp.cleanup()

    def test_pick_then_use(self):
        self.assertEqual(lf.note_selected_loadout(self.s, bytes.fromhex("700506")), [])
        self.assertEqual(lf._entry_loadout(AID), 6)
        out = lf._use_bought(self.s, [self.gun])
        self.assertTrue(out)
        self.assertEqual(out[0][:2], b"\x55\x00")
        self.assertEqual(out[0][2], 6)                       # 55 00 <lo> <slot> <uid>: loadout 7
        mine = lf._load_json(lf.EQUIP_PATH, {})[str(AID)]
        self.assertTrue(any(k.startswith("6:") for k in mine))
        self.assertFalse(any(k.startswith("0:") for k in mine))

    def test_out_of_range_ignored(self):
        lf.note_selected_loadout(self.s, bytes.fromhex("70050a"))
        lf.note_selected_loadout(self.s, bytes.fromhex("7005"))
        self.assertEqual(lf._entry_loadout(AID), 0)


if __name__ == "__main__":
    unittest.main()
