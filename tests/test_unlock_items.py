# SPDX-License-Identifier: AGPL-3.0-only
"""Items hidden from inventories and loadouts."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class RentalOnlyGear(unittest.TestCase):
    """Oct 31, a player: entering a match with the Pumpkin Head (only ever a
    rental, goods 151652001) left them unable to use guns or sprint. Hidden for
    everyone, and dropped from saved loadouts."""

    def test_pumpkin_head_is_locked_for_everyone(self):
        import json, os
        from sightline_dev import login_flow as lf
        goods = json.load(open(os.path.join(os.path.dirname(lf.__file__), "unlock_goods.json")))["goods"]
        uid = lf._ITEM_UID_BASE + goods.index(151652001)
        self.assertIn(uid, lf.locked_uids())
        self.assertIn(uid, lf.rental_gear_uids())
        frame = b"\x55\x00" + bytes(2) + uid.to_bytes(8, "little") + bytes(4)
        self.assertEqual(lf._equip_filter(987654, [frame]), [])


class NobodysGear(unittest.TestCase):
    """Nov 10, a player: a report (10512; 10511 / 10513 neither)."""

    def uid(self, item):
        import json, os
        from sightline_dev import login_flow as lf
        slots = json.load(open(os.path.join(os.path.dirname(lf.__file__), "unlock_slots.json")))["slots"]
        i = next((i for i, s in enumerate(slots) if len(s) == 4 and s[2] == item), None)
        return None if i is None else lf._ITEM_UID_BASE + i

    def test_hidden_for_everyone_and_dropped_from_loadouts(self):
        from sightline_dev import login_flow as lf, progress
        for item in (15110, 10511, 10512, 10513):
            self.assertIn(item, progress.NOBODYS_ITEMS)
            uid = self.uid(item)
            if uid is None:
                continue                                       # 10511 / 10513: never in our item list
            self.assertIn(uid, lf.locked_uids())
            self.assertIn(uid, lf.rental_gear_uids())          # the accounts that own everything too
            self.assertIn(item, progress.NOBODYS_ITEMS)
            frame = b"\x55\x00" + bytes(2) + uid.to_bytes(8, "little") + bytes(4)
            self.assertEqual(lf._equip_filter(987654, [frame]), [])
        self.assertNotIn(self.uid(10549), lf.locked_uids())   # the Threatening with its icon stays

    def test_a_custom_character_gets_its_usual_top_back(self):
        from sightline_dev import login_flow as lf
        d = {"char": (1001, 6500, 1), "gear": [None] * 10}
        lf._fit_custom_gear(d)
        self.assertIsNotNone(d["gear"][4])                   # body_bf, as in the official loadouts

    def test_a_character_of_its_own_wears_no_gear(self):
        # Nov 14, a player: ACE-01 with gear kept from a custom loadout
        # (Male Face F, a beanie, a vest) had no body in the match
        from sightline_dev import login_flow as lf
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: dict(saved(), fixed_char_no_gear=True)
        face = (1, 15316, 0x100004EA)
        d = {"char": (39, 6527, 0x100000E2), "gear": [face, (1005, 15091, 2), None, None, None, None,
                                                       (6001, 15064, 3), None, None, None]}
        lf._fit_custom_gear(d)
        self.assertEqual(d["gear"], [None] * 10)
        lf.match_settings = lambda: dict(saved(), fixed_char_no_gear=False)
        d = {"char": (39, 6527, 0x100000E2), "gear": [face] + [None] * 9}
        lf._fit_custom_gear(d)
        self.assertEqual(d["gear"][0], face)

    def test_no_bot_look_with_gear_on_a_character_of_its_own(self):
        from sightline_dev import login_flow as lf
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: dict(saved(), bot_looks=True, fixed_char_no_gear=True)
        lf._LOOK_CACHE.clear()
        self.addCleanup(lf._LOOK_CACHE.clear)
        genders = lf._load_json_cached(lf.CUSTOM_GEAR_PATH, {})["genders"]
        pool = lf._look_pool()
        self.assertTrue(pool)
        for r in pool:
            if str(r[0][0]) not in genders:
                self.assertFalse(any(r[1]), r)


class UnhideItems(unittest.TestCase):
    """Nov 14, the owner: Specter (item 6517) and SPS-01 (6529), hidden
    from everyone since Oct 24, can be taken off the hidden list on one
    server ("unhide_items", the test server for now; a player, Nov 12)."""

    def test_unhidden_on_the_server_that_lists_them(self):
        from sightline_dev import login_flow as lf
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        uid = NobodysGear.uid
        specter, sps = uid(self, 6517), uid(self, 6529)
        lf.match_settings = lambda: dict(saved(), unhide_items=[])
        self.assertIn(specter, lf.locked_uids())
        self.assertIn(sps, lf.locked_uids())
        lf.match_settings = lambda: dict(saved(), unhide_items=[6517, 6529])
        self.assertNotIn(specter, lf.locked_uids())
        self.assertNotIn(sps, lf.locked_uids())
        self.assertIn(uid(self, 6514), lf.locked_uids())              # the GM character stays hidden
        self.assertIn(6517, lf.LOCKED_ITEMS)                          # boxes keep leaving them out
        lf.match_settings = lambda: dict(saved(), unhide_items=["x"])
        self.assertIn(specter, lf.locked_uids())
