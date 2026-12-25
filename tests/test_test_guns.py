# SPDX-License-Identifier: AGPL-3.0-only
"""The M60E4 (gun 153), never released by the game: an item (253) only the
test accounts that own everything get, never sold (Oct 27, the owner)."""
import unittest

from sightline_dev import login_flow as lf, progress as pg


class TestGuns(unittest.TestCase):
    def setUp(self):
        self.saved = pg.settings
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1, 3], unlock_all_accounts=[3])
        self.addCleanup(setattr, pg, "settings", self.saved)
        lf._OWNED_CACHE.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        D = pg.data()
        self.uid = lf._ITEM_UID_BASE + D["positions"]["253"]

    def test_the_m60e4_is_an_item_of_gun_153(self):
        self.assertEqual(lf._item_info(self.uid), (0, 0, 253, 153))
        self.assertEqual(pg.data()["weapons"]["153"]["base"], 253)
        self.assertIn("153", pg.data()["weapon_levels"])

    def test_only_the_unlock_all_account_has_it_and_only_with_the_setting(self):
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        self.assertIn(self.uid, lf.locked_uids())
        self.assertIn(self.uid, lf.locked_for(1))
        lf.match_settings = lambda: {}
        self.assertIn(self.uid, lf.locked_for(3))            # the client needs the new launcher first
        self.assertNotIn(self.uid, lf._owned_uids(3) or set())
        lf.match_settings = lambda: {"test_guns": True}
        self.assertNotIn(self.uid, lf.locked_for(3))
        self.assertIn(self.uid, lf._owned_uids(3))
        self.assertIn(self.uid, lf.locked_for(1))

    def test_the_other_unreleased_guns_are_test_items_too(self):
        # Nov 3, the owner: the G3A3, FN FAL and SA80, test accounts first
        D = pg.data()
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        for item, gun, goods in ((31824, 17, 318241001), (31853, 19, 318531001), (263, 13, 2631001)):
            uid = lf._ITEM_UID_BASE + D["positions"][str(item)]
            self.assertEqual(lf._item_info(uid), (0, 0, item, gun))
            self.assertEqual(D["weapons"][str(gun)]["base"], item)
            self.assertIn(str(gun), D["weapon_levels"])
            lf.match_settings = lambda: {}
            self.assertIn(uid, lf.locked_for(3))
            lf.match_settings = lambda: {"test_guns": True}
            self.assertNotIn(uid, lf.locked_for(3))
            self.assertIn(uid, lf._owned_uids(3))
            self.assertIn(uid, lf.locked_for(1))
            lf.match_settings = lambda: {}
            # not sold, or (priced for the release, Dec 1) still refused
            self.assertTrue(pg.gun_for_goods(goods) is None or lf._goods_locked(1, goods))

    def test_it_is_not_sold_until_released(self):
        # Dec 1 (the owner: release them): priced in the data (tools/patch_test_gun_release.py), but the store refuses it
        # while the gun is hidden (match_settings "unhide_items" lets it out)
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: {}
        priced = pg.gun_for_goods(2531001) is not None
        self.assertTrue(not priced or lf._goods_locked(1, 2531001))
        if priced:
            lf.match_settings = lambda: {"unhide_items": [253]}
            self.assertFalse(lf._goods_locked(1, 2531001))


class TestSkins(unittest.TestCase):
    """Nov 3, the owner: DSR-1 skins of our own (Diamond 39001, Radiant 39002),
    tried out on their account first ("test_skins")."""

    def setUp(self):
        self.saved = pg.settings
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1, 3], unlock_all_accounts=[3])
        self.addCleanup(setattr, pg, "settings", self.saved)
        saved_ms = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved_ms)
        lf._OWNED_CACHE.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        D = pg.data()
        self.uids = [lf._ITEM_UID_BASE + D["positions"][str(i)] for i in (39001, 39002)]
        self.m60 = lf._ITEM_UID_BASE + D["positions"]["253"]

    def test_they_are_dsr_1_items(self):
        self.assertEqual(lf._item_info(self.uids[0]), (0, 0, 39001, 112))
        self.assertEqual(lf._item_info(self.uids[1]), (0, 0, 39002, 112))

    def test_only_the_unlock_all_account_with_the_setting(self):
        lf.match_settings = lambda: {}
        for u in self.uids:
            self.assertIn(u, lf.locked_uids())
            self.assertIn(u, lf.locked_for(3))
            self.assertNotIn(u, lf._owned_uids(3) or set())
        lf.match_settings = lambda: {"test_skins": True}
        for u in self.uids:
            self.assertNotIn(u, lf.locked_for(3))
            self.assertIn(u, lf._owned_uids(3))
            self.assertIn(u, lf.locked_for(1))                # everyone else: no
        self.assertIn(self.m60, lf.locked_for(3))            # the guns keep their own switch
        lf.match_settings = lambda: {"test_guns": True}
        self.assertNotIn(self.m60, lf.locked_for(3))
        for u in self.uids:
            self.assertIn(u, lf.locked_for(3))

    def test_nothing_earns_sells_or_drops_them(self):
        st = pg.new_state()
        st["gp"] = st["chips"] = 10 ** 7
        for goods in (390011001, 390021001):
            ok, _why, _new = pg.buy(st, goods)
            self.assertFalse(ok)
        self.assertFalse({39001, 39002} & pg.owned_items(st))
        skins = {sk[0] for w in pg.data()["weapons"].values() for sk in w.get("skins", [])}
        self.assertFalse({39001, 39002} & skins)
        self.assertTrue({39001, 39002} <= lf.LOCKED_ITEMS)        # progress.NO_DROP_ITEMS

    def test_the_whole_list_never_carries_them(self):
        lf.match_settings = lambda: {"unlock_items": "all", "test_skins": True}
        sent = set()
        for f in lf.unlock_all_items():
            for o in range(1, len(f), 126):
                sent.add(int.from_bytes(f[o:o + 8], "little"))
        self.assertTrue(sent)
        self.assertFalse(set(self.uids) & sent)

    def test_bug_hunters_everything_list_has_them_for_the_test_account(self):
        # no progression accounts: the shared list, which kept
        # the test skins away from the owner too (Nov 3: "Unavailable")
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[], unlock_all_accounts=[3])
        lf.match_settings = lambda: {"unlock_items": "all", "test_skins": True}
        lf._OWNED_CACHE.clear()
        self.assertIsNone(lf._owned_uids(3))

        def sent(frames):
            out = set()
            for f in frames:
                for o in range(1, len(f), 126):
                    out.add(int.from_bytes(f[o:o + 8], "little"))
            return out
        self.assertTrue(set(self.uids) <= sent(lf.items_for(3)))
        self.assertFalse(set(self.uids) & sent(lf.items_for(1)))
        lf.match_settings = lambda: {"unlock_items": "all"}
        self.assertFalse(set(self.uids) & sent(lf.items_for(3)))


if __name__ == "__main__":
    unittest.main()
