# SPDX-License-Identifier: AGPL-3.0-only
"""Every loadout starts with three perks (Nov 9)."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def perks_of(frames, lo):
    out = {}
    for f in frames:
        if f[:2] == b"\x55\x00" and f[2] == lo:
            uid = struct.unpack_from("<Q", f, 4)[0]
            info = lf._item_info(uid)
            if info and info[0] == lf.PERK_TYPE:
                out[info[1]] = info[3]
    return out


class DefaultPerks(unittest.TestCase):
    def setUp(self):
        self.saved = lf.EQUIP_PATH, lf.match_settings, lf.UNLOCK_ALL_ITEMS
        self.tmp = tempfile.TemporaryDirectory()
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        lf.UNLOCK_ALL_ITEMS = True

    def tearDown(self):
        lf.EQUIP_PATH, lf.match_settings, lf.UNLOCK_ALL_ITEMS = self.saved
        self.tmp.cleanup()

    def test_the_official_sets(self):
        frames = lf.default_equips()
        # default_setting.xml weapon_set 0, 1, 2, then weapon_set_default
        self.assertEqual(perks_of(frames, 0), {8: 15, 9: 82, 10: 81})     # quick_reload, fast_walk, blast_proof
        self.assertEqual(perks_of(frames, 1), {8: 15, 9: 40, 10: 91})     # quick_reload, marathone, detect_device
        self.assertEqual(perks_of(frames, 2), {8: 30, 9: 84, 10: 80})     # stability, cloud_walk, assassin
        for lo in range(3, 10):
            self.assertEqual(perks_of(frames, lo), {8: 30, 9: 40, 10: 81})  # stability, marathone, blast_proof

    def test_the_players_own_pick_wins_in_the_match(self):
        acct = 0x7A11
        lf._set_active_loadout(acct, 8)
        stab = lf._perk_uid(10)                     # quick_aim instead of stability
        frames = lf.default_equips(acct) + [lf._equip_reply(0, 8, 0xFF, stab)]
        self.assertEqual(perks_of(frames, 8)[8], 10)

    def test_a_setting_turns_them_off(self):
        self.settings["default_perks"] = False
        self.assertEqual(perks_of(lf.default_equips(), 9), {})


if __name__ == "__main__":
    unittest.main()
