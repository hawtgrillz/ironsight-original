# SPDX-License-Identifier: AGPL-3.0-only
"""A custom character's outfit follows the character, and taking a piece off
works in any loadout (Nov 8)."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 78
    launch_id = b"c" * 8


def uid(item):
    return lf._ITEM_UID_BASE + int(lf.progress.data()["positions"][str(item)])


MALE, FEMALE, ROBOT, HAWK = 6500, 6501, 6531, 6510
F_HAIR, F_TOP, F_PANTS, GLOVES = 16001, 16002, 16003, 15018      # the female basic set; gloves are anyone's
R_HEAD, R_BODY, R_HANDS, R_LEGS = 16205, 16206, 16208, 16207
F_FACE = 16019                         # their basic face, put on with them
HER = {0: F_FACE, 1: F_HAIR, 4: F_TOP, 5: GLOVES, 8: F_PANTS}


def equip(item, lo, slot):
    return lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", uid(item), lo, slot, 0))


def gear(lo):
    mine = lf._load_json(lf.EQUIP_PATH, {}).get(str(S.account_id), {})
    out = {}
    for k, v in mine.items():
        parts = k.split(":")
        if len(parts) == 3 and parts[0] == str(lo) and parts[1] == "8":
            out[int(parts[2])] = lf._item_info(struct.unpack_from("<Q", bytes.fromhex(v), 4)[0])[2]
    return out


class Follow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        self.ms = lf.match_settings
        lf.match_settings = lambda: {}

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        lf.match_settings = self.ms
        self.tmp.cleanup()

    def female_in(self, lo):
        equip(FEMALE, lo, 0xFF)
        for item, slot in ((F_HAIR, 1), (F_TOP, 4), (GLOVES, 5), (F_PANTS, 8)):
            equip(item, lo, slot)

    def test_robot_takes_its_own_parts(self):
        self.female_in(1)
        out = equip(ROBOT, 1, 0xFF)
        g = gear(1)
        self.assertEqual(g.get(0), R_HEAD)
        self.assertEqual(g.get(4), R_BODY)
        self.assertEqual(g.get(8), R_LEGS)
        # anyone's gloves no longer: the robot's own hands (Nov 9)
        self.assertEqual(g.get(5), R_HANDS)
        self.assertNotIn(1, g)                                  # the female hair: off
        # the game is told: the hair off (57), the robot parts on (55, loadout 1)
        self.assertIn(b"\x57" + struct.pack("<QB", uid(F_HAIR), 1), out)
        self.assertIn(lf._equip_reply(0, 1, 4, uid(R_BODY)), out)

    def test_back_to_the_female_restores_her_outfit(self):
        self.female_in(1)
        equip(ROBOT, 1, 0xFF)
        equip(R_HANDS, 1, 5)                                    # the robot gets robot hands
        equip(FEMALE, 1, 0xFF)
        self.assertEqual(gear(1), HER)
        equip(ROBOT, 1, 0xFF)
        self.assertEqual(gear(1).get(5), R_HANDS)                # and the robot's back

    def test_a_robot_outfit_saved_with_her_parts_is_cleaned(self):
        # an outfit kept from before Nov 8 can hold another character's
        # parts (a player, Nov 9)
        self.female_in(1)
        equip(ROBOT, 1, 0xFF)
        equips = lf._load_json(lf.EQUIP_PATH, {})
        equips["_costumes"][str(S.account_id)][f"1:{lf._item_info(uid(ROBOT))[3]}"] = {
            "0": uid(F_FACE), "1": uid(F_HAIR), "4": uid(R_BODY), "8": uid(R_LEGS)}
        lf._write_json_atomic(lf.EQUIP_PATH, equips)
        equip(FEMALE, 1, 0xFF)
        equip(ROBOT, 1, 0xFF)
        g = gear(1)
        self.assertEqual(g.get(0), R_HEAD)                      # their face off, the robot's head on
        self.assertNotIn(1, g)
        self.assertEqual((g.get(4), g.get(8)), (R_BODY, R_LEGS))

    def test_a_fixed_character_wears_none(self):
        self.female_in(2)
        equip(HAWK, 2, 0xFF)
        self.assertEqual(gear(2), {})
        equip(FEMALE, 2, 0xFF)
        self.assertEqual(gear(2), HER)

    def test_other_loadouts_untouched(self):
        self.female_in(0)
        self.female_in(1)
        equip(ROBOT, 1, 0xFF)
        self.assertEqual(gear(0), HER)

    def test_switched_off(self):
        lf.match_settings = lambda: {"costume_follows_character": False}
        self.female_in(1)
        equip(ROBOT, 1, 0xFF)
        self.assertEqual(gear(1).get(1), F_HAIR)


class TakeOff(unittest.TestCase):
    """The game's RemoveEquipItem 57 answer has no loadout: it clears the
    first loadout holding the piece."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        self.tmp.cleanup()

    def test_off_in_a_later_loadout(self):
        for lo in (0, 1, 3):
            equip(F_HAIR, lo, 1)
        out = lf.remove_equip(S(), b"\x57\x08" + struct.pack("<QBB", uid(F_HAIR), 3, 1))
        off = b"\x57" + struct.pack("<QB", uid(F_HAIR), 1)
        self.assertEqual(out[:3], [off, off, off])               # loadouts 0, 1, then 3
        self.assertEqual(out[3:], [lf._equip_reply(0, 0, 1, uid(F_HAIR)), lf._equip_reply(0, 1, 1, uid(F_HAIR))])
        self.assertEqual(gear(3), {})
        self.assertEqual(gear(0), {1: F_HAIR})

    def test_off_in_the_first_loadout_is_one_message(self):
        equip(F_HAIR, 0, 1)
        equip(F_HAIR, 2, 1)
        out = lf.remove_equip(S(), b"\x57\x08" + struct.pack("<QBB", uid(F_HAIR), 0, 1))
        self.assertEqual(out, [b"\x57" + struct.pack("<QB", uid(F_HAIR), 1)])


if __name__ == "__main__":
    unittest.main()
