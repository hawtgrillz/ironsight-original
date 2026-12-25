# SPDX-License-Identifier: AGPL-3.0-only
"""Loadout resets by hand (Nov 8, a player through the owner): match_settings
"loadout_resets", once per account, with a backup."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class LoadoutReset(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (lf.EQUIP_PATH, lf.EQUIP_RESET_BACKUP, lf.match_settings)
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.EQUIP_RESET_BACKUP = os.path.join(self.tmp.name, "equips_reset_backup.json")
        lf.match_settings = lambda: {"loadout_resets": [{"id": "rv-1108", "account": 7}]}
        lf._write_json_atomic(lf.EQUIP_PATH, {
            "7": {"1:0:0": "aa", "name:1": "Sniper"}, "8": {"0:0:0": "bb"},
            "_active": {"7": 3, "8": 1}, "_drone_sets": {"7": {"x": 1}}, "_costumes": {"7": {"c": 1}}})

    def tearDown(self):
        lf.EQUIP_PATH, lf.EQUIP_RESET_BACKUP, lf.match_settings = self.saved
        self.tmp.cleanup()

    def test_once_with_backup(self):
        self.assertEqual(lf._apply_loadout_resets(7), ["rv-1108"])
        eq = lf._load_json(lf.EQUIP_PATH, {})
        self.assertNotIn("7", eq)
        self.assertNotIn("7", eq["_active"])
        self.assertNotIn("7", eq["_drone_sets"])
        self.assertEqual(eq["_costumes"]["7"], {"c": 1})          # the outfit stays
        self.assertEqual(eq["8"], {"0:0:0": "bb"})                 # nobody else's
        back = lf._load_json(lf.EQUIP_RESET_BACKUP, {})
        self.assertEqual(back["7"][0]["items"], {"1:0:0": "aa", "name:1": "Sniper"})
        self.assertEqual(back["7"][0]["active"], 3)
        # set up again afterwards: not wiped a second time
        eq["7"] = {"0:0:0": "cc"}
        lf._write_json_atomic(lf.EQUIP_PATH, eq)
        self.assertEqual(lf._apply_loadout_resets(7), [])
        self.assertEqual(lf._load_json(lf.EQUIP_PATH, {})["7"], {"0:0:0": "cc"})

    def test_never_on_a_regional_server(self):
        """Nov 9 (a player): a regional server did their Nov 8 reset again on their
        first sign-in there, and its sync took the starter kit to every
        server. A region only takes the main server's loadouts."""
        saved = lf._KEEP.get("progress_remote")
        self.addCleanup(lf._KEEP.__setitem__, "progress_remote", saved)
        lf._KEEP["progress_remote"] = object()
        self.assertEqual(lf._apply_loadout_resets(7), [])
        self.assertEqual(lf._load_json(lf.EQUIP_PATH, {})["7"], {"1:0:0": "aa", "name:1": "Sniper"})

    def test_a_restore_from_the_backup(self):
        """Nov 9: a player's loadouts back from the backup the redone reset made."""
        lf._apply_loadout_resets(7)
        t = lf._load_json(lf.EQUIP_RESET_BACKUP, {})["7"][0]["t"]
        eq = lf._load_json(lf.EQUIP_PATH, {})
        eq["7"] = {"0:0:0": "new"}                  # set up again meanwhile
        lf._write_json_atomic(lf.EQUIP_PATH, eq)
        lf.match_settings = lambda: {"loadout_restores": [{"id": "rv-back", "account": 7,
                                                           "since": t - 5, "until": t + 5}]}
        self.assertEqual(lf._apply_loadout_restores(8), [])          # someone else's sign-in
        self.assertEqual(lf._apply_loadout_restores(7), ["rv-back"])
        eq = lf._load_json(lf.EQUIP_PATH, {})
        self.assertEqual(eq["7"], {"1:0:0": "aa", "name:1": "Sniper"})
        self.assertEqual(eq["_active"]["7"], 3)
        self.assertEqual(lf._apply_loadout_restores(7), [])          # once
        # a window with no backup entry in it: nothing
        lf.match_settings = lambda: {"loadout_restores": [{"id": "x", "account": 7, "since": 0, "until": 1}]}
        self.assertEqual(lf._apply_loadout_restores(), [])

    def test_others_untouched(self):
        self.assertEqual(lf._apply_loadout_resets(8), [])
        self.assertEqual(lf._apply_loadout_resets_all(), 1)


if __name__ == "__main__":
    unittest.main()
