# SPDX-License-Identifier: AGPL-3.0-only
"""Re-equipping a weapon brings its saved attachments back (Oct 21)."""

import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 77
    launch_id = b"r" * 8


def first(kind):
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    i = next(i for i, x in enumerate(slots) if len(x) == 4 and x[0] == kind)
    return lf._ITEM_UID_BASE + i


class Reequip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        self.tmp.cleanup()

    def test_attachments_come_back(self):
        weapon, att = first(lf.WEAPON_TYPE), first(lf.ATTACHMENT_TYPE)
        # EquipAttachItem (as the client sends it): u8 0, u64 attachment, u8, u8 slot, u64 weapon
        lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", att, 0, 2, weapon))
        out = lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", weapon, 0, 0xFF, 0))
        self.assertEqual(out[0][:2], b"\x55\x00")
        atts = [m for m in out if m[0] == 0x56]
        self.assertEqual(len(atts), 1)
        self.assertEqual(struct.unpack_from("<QBQ", atts[0], 1), (weapon, 2, att))

    def test_copy_loadout_puts_the_parts_on_the_copied_gun(self):
        """Oct 25, a player: copying a CheyTac loadout over an AUG loadout,
        the game sends the CheyTac, then its scope still for the AUG; the
        scope went on the AUG and came back with it later."""
        slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
        guns = [lf._ITEM_UID_BASE + i for i, x in enumerate(slots) if len(x) == 4 and x[0] == lf.WEAPON_TYPE][:2]
        aug, cheytac = guns
        scope = first(lf.ATTACHMENT_TYPE)
        lf._SWAPPED.clear()
        lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", aug, 0, 0, 0))          # loadout 1: the AUG
        lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", cheytac, 0, 0, 0))      # the copy: CheyTac in
        out = lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", scope, 0, 0, aug))  # its scope, "for the AUG"
        self.assertEqual(struct.unpack_from("<QBQ", out[0], 1), (cheytac, 0, scope))
        back = lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", aug, 0, 0, 0))   # the AUG again
        self.assertFalse([m for m in back if m[0] == 0x56])                             # no CheyTac scope on it

    def test_other_items_unchanged(self):
        other = first(7)
        out = lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", other, 0, 0xFF, 0))
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
