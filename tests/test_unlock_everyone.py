# SPDX-License-Identifier: AGPL-3.0-only
"""progression "unlock_all_accounts": "all" (Dec 27, hosts of their own servers):
everybody owns everything the game shows. Off, and with a list of accounts, all is as before."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress as pg  # noqa: E402


class UnlockEveryone(unittest.TestCase):
    def settings(self, value):
        self.enterContext(mock.patch.object(pg, "settings", lambda ms=None: dict(pg.DEFAULTS, unlock_all_accounts=value)))

    def test_the_setting_reads_all_or_a_list(self):
        self.assertEqual(pg._setting("unlock_all_accounts", "all"), "all")
        self.assertEqual(pg._setting("unlock_all_accounts", [3]), [3])
        for wrong in ("yes", True, 5, None, {}):
            self.assertEqual(pg._setting("unlock_all_accounts", wrong), pg.DEFAULTS["unlock_all_accounts"])

    def test_off_nobody_has_it(self):
        self.settings([])
        self.assertFalse(pg.everything_unlocked({"aid": 7}))
        self.assertFalse(lf.unlock_all_account(7))

    def test_a_list_only_those(self):
        self.settings([7])
        self.assertTrue(pg.everything_unlocked({"aid": 7}) and lf.unlock_all_account(7))
        self.assertFalse(pg.everything_unlocked({"aid": 8}) or lf.unlock_all_account(8))

    def test_all_is_everybody(self):
        self.settings("all")
        for aid in (7, 8):
            self.assertTrue(pg.everything_unlocked({"aid": aid}) and lf.unlock_all_account(aid))
        self.assertFalse(pg.everything_unlocked(None) or lf.unlock_all_account(None))
        st = {"aid": 7, "owned": []}
        self.assertGreater(len(pg.owned_items(st)), 5000)
        self.assertTrue(pg.attachment_allowed(st, 106, 3006))

    def test_what_is_hidden_stays_hidden(self):
        self.settings([7])
        self.assertTrue(lf.locked_uids() - lf.locked_for(7))      # a test account is shown some of it
        self.settings("all")
        with mock.patch.object(lf, "progress_state", lambda *a, **k: {"owned": []}):
            self.assertLessEqual(lf.locked_uids(), lf.locked_for(7))

    def test_a_hidden_item_of_the_games_boxes_only_for_who_drew_it(self):
        """The Specter 6517, the backpack 15136 (a rental only) and the unfinished 30034 come out of the game's own boxes."""
        self.settings("all")
        uid = {i: lf._uid_of_item(i) for i in (6517, 15136, 30034)}
        with mock.patch.object(pg, "box_only_items", lambda: {6517, 15136}), \
                mock.patch.object(lf, "progress_state", lambda *a, **k: {"owned": [6517]}):
            self.assertNotIn(uid[6517], lf.locked_for(7))
            self.assertTrue({uid[15136], uid[30034]} <= lf.locked_for(7))
        with mock.patch.object(lf, "progress_state", lambda *a, **k: None):
            self.assertTrue(set(uid.values()) <= lf.locked_for(8))

    def test_no_part_waits_for_the_guns_level(self):
        """The game itself holds a part back until the gun has its level: it is told the top one, after a match too."""
        self.settings([])
        self.assertEqual(pg.shown_weapon(1, 0)[1], 1)
        self.settings("all")
        for gun in pg.data()["weapon_levels"]:
            exp, level = pg.shown_weapon(int(gun), 0)
            self.assertEqual((level, pg.weapon_level_for(int(gun), exp)), (100, 100), gun)
            self.assertLess(exp, 2_000_000)
        self.assertGreater(pg.shown_weapon(1, 1_900_000)[0], 1_800_000)
        import struct
        frame, = lf.weapon_stat_frames({"1": {"exp": 500, "level": 1}})
        self.assertEqual(struct.unpack_from("<BHih", frame, 1)[3], 100)


if __name__ == "__main__":
    unittest.main()
