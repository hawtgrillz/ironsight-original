# SPDX-License-Identifier: AGPL-3.0-only
"""A custom character wears only parts made for it in the lobby too (Dec 9: the male-only Long Hair on the customizable female)."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 79
    launch_id = b"g" * 8


def uid(item):
    return lf._ITEM_UID_BASE + int(lf.progress.data()["positions"][str(item)])


MALE, FEMALE = 6500, 6501
LONG_HAIR, BUN_HAIR, TWO_BLOCK = 16173, 16001, 15014    # male-only, their basic hair, male-only


def equip(item, lo, slot):
    return lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", uid(item), lo, slot, 0))


class GearGender(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        self.ms = lf.match_settings
        lf.match_settings = lambda: {}
        self.owned = lf._owned_uids
        lf._owned_uids = lambda aid: None

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        lf.match_settings = self.ms
        lf._owned_uids = self.owned
        self.tmp.cleanup()

    def test_the_female_cannot_put_on_male_hair(self):
        equip(FEMALE, 1, 0xFF)
        self.assertEqual(equip(LONG_HAIR, 1, 1), [])
        mine = lf._load_json(lf.EQUIP_PATH, {}).get(str(S.account_id), {})
        held = mine.get("1:8:1")
        self.assertTrue(held is None or struct.unpack_from("<Q", bytes.fromhex(held), 4)[0] != uid(LONG_HAIR))
        # their own hair still goes on, and the male character takes the long hair
        self.assertTrue(equip(BUN_HAIR, 1, 1))
        equip(MALE, 2, 0xFF)
        self.assertTrue(equip(LONG_HAIR, 2, 1))

    def test_a_saved_loadout_gets_her_basic_hair(self):
        frames = [lf._equip_reply(0, 3, 0xFF, uid(FEMALE)), lf._equip_reply(0, 3, 1, uid(LONG_HAIR)),
                  lf._equip_reply(0, 4, 0xFF, uid(MALE)), lf._equip_reply(0, 4, 1, uid(TWO_BLOCK))]
        out = lf._gender_fit_frames(frames)
        self.assertNotIn(lf._equip_reply(0, 3, 1, uid(LONG_HAIR)), out)
        self.assertIn(lf._equip_reply(0, 3, 1, uid(BUN_HAIR)), out)
        self.assertIn(lf._equip_reply(0, 4, 1, uid(TWO_BLOCK)), out)       # theirs stays

    def test_a_fixed_character_takes_no_gear(self):
        kalli, cyclops, on = 6507, 15137, {"gear_fixed_char_refused": True}
        lf.match_settings = lambda: on
        for char, worn in ((kalli, False), (MALE, True), (FEMALE, True)):
            equip(char, 1, 0xFF)
            self.assertEqual(bool(equip(cyclops, 1, 1)), worn, char)
            held = lf._load_json(lf.EQUIP_PATH, {})[str(S.account_id)].get("1:8:1")
            self.assertEqual(bool(held) and struct.unpack_from("<Q", bytes.fromhex(held), 4)[0] == uid(cyclops), worn)
        equip(kalli, 2, 0xFF)
        self.assertTrue(equip(cyclops, 3, 1))                   # another loadout, no character picked yet: the male one's
        on["equip_settle_seconds"] = 0.5                        # a Copy Loadout: its pieces in any order
        equip(kalli, 2, 0xFF)
        self.assertTrue(equip(cyclops, 2, 1))
        lf.match_settings = lambda: {}                          # off: taken as before
        equip(kalli, 4, 0xFF)
        self.assertTrue(equip(cyclops, 4, 1))

    def test_switched_off(self):
        lf.match_settings = lambda: {"gear_gender_check": False}
        equip(FEMALE, 1, 0xFF)
        self.assertTrue(equip(LONG_HAIR, 1, 1))


if __name__ == "__main__":
    unittest.main()
