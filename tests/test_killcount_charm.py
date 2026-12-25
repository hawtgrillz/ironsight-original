# SPDX-License-Identifier: AGPL-3.0-only
"""Killcount Charm (Oct 29; officially it kept going).

The two Killcount Charms (items 32150 and 32977, attachment 232
"charms_func", charm slot 11: "Displays the total kill count for the weapon
it's attached to") carry no counter of their own: in the official
recordings their in-match ref always has uid 0 and no AddCharacterItem B7
was ever sent for them. At every EnterGame the client (0x140273e70, from
0x14030d27e) adds up the kill field (item +0xa0 = the B7 record's u32 16)
of all its weapon items (itemtype 0, itemslot 0-1) of the gun, keyed by the
gun's base index, then counts each KillPlayer of its own on top. The
official server sent the guns used again after every match with the new
totals (a player's recordings: the gun carrying charm 32977, item 33056 of gun
242, 815 -> 1,390 kills over 33 recordings).
"""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, weaponrec as wr, login_flow as lf  # noqa: E402

AID = 7311
LAUNCH = b"K" * 16
AK = 1                                  # AK-12 (gun 1, item 101): not in the starter kit
KILLCOUNT_CHARMS = (32150, 32977)


class Client:
    """The game's inventory and its charm count (0x140273e70)."""

    def __init__(self):
        self.items = {}

    def feed(self, frames):
        for f in frames:
            if f[:1] == b"\xb7":
                for o in range(1, len(f) - 125, 126):
                    self.items[struct.unpack_from("<Q", f, o)[0]] = f[o + 16:o + 112]

    def charm(self, gun):
        total = 0
        for uid, blk in self.items.items():
            info = lf._item_info(uid)
            if info and info[0] == lf.WEAPON_TYPE and info[1] <= 1 and info[3] == gun:
                total += struct.unpack_from("<H", blk, 16 * 4)[0]
        return total


class Session:
    launch_id, account_id = LAUNCH, AID

    def __init__(self):
        self.pushed = []
        self.push = self.pushed.append
        self.session = self


class KillcountCharm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pg.Store(os.path.join(self.tmp.name, "progress.json"))
        saved = (pg.STORE, pg.settings, lf.match_settings, lf.EQUIP_PATH)
        self.addCleanup(lambda: (setattr(pg, "STORE", saved[0]), setattr(pg, "settings", saved[1]),
                                 setattr(lf, "match_settings", saved[2]), setattr(lf, "EQUIP_PATH", saved[3])))
        pg.STORE = self.store
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[AID])
        lf.match_settings = lambda: {"progression": {"accounts": [AID]}}
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf._OWNED_CACHE.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        lf._SENT_ITEMS.pop(LAUNCH, None)
        self.addCleanup(lf._SENT_ITEMS.pop, LAUNCH, None)
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)
        self.client = Client()
        self.client.feed(lf.items_for(AID, LAUNCH))          # the login

    def match(self, gun, kills):
        """A finished match: its kills go into the record, then what the
        game gets after it and in the results lobby."""
        for _ in range(kills):
            wr.kill(AID, gun)
        stats = wr.take(AID)
        out = pg.update(AID, lambda st: pg.apply_match(st, {"mode": 1, "score": 100 * kills, "kills": kills,
                                                            "weapon_stats": stats}))
        self.client.feed(lf.weapon_record_frames(AID, out["weapon_rec_guns"], LAUNCH))
        self.client.feed(lf.new_items_for(AID, LAUNCH))

    def test_the_charms_are_attachments_of_the_charm_slot(self):
        slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        rows = [s for s in slots if len(s) == 4 and s[2] in KILLCOUNT_CHARMS]
        self.assertEqual(sorted(r[2] for r in rows), list(KILLCOUNT_CHARMS))
        self.assertTrue(all(r[0] == lf.ATTACHMENT_TYPE and r[3] == 232 for r in rows))
        self.assertEqual(lf._load_json_cached(lf.ATTACH_SLOTS_PATH, {})["slots"]["232"], 11)

    def test_every_account_has_both_charms(self):
        # Nov 1: package items nobody could get; the owner: free for all
        self.assertTrue(set(KILLCOUNT_CHARMS) <= pg.owned_items(self.store.get(AID)))
        sent = lf._SENT_ITEMS[LAUNCH]
        for item in KILLCOUNT_CHARMS:
            self.assertIn(lf._uid_of_item(item), sent)
            self.assertIn(lf._uid_of_item(item), self.client.items)     # in the login inventory
        # and the Daily Store stops offering what everyone has
        st = self.store.get(AID)
        for row in pg._roll_daily(st, "seed", ()):
            self.assertNotIn(int(next(r[1] for r in pg.data()["daily_shop"] if int(r[0]) == row[0])),
                             KILLCOUNT_CHARMS)

    def test_a_starter_gun_keeps_counting(self):
        gun = pg.data()["weapons"]
        starter = next(int(g) for g, w in gun.items()
                       if lf._uid_of_item(w.get("base")) in lf._SENT_ITEMS[LAUNCH]
                       and (lf._item_info(lf._uid_of_item(w["base"])) or (9, 9))[:2] == (0, 0))
        self.match(starter, 5)
        self.assertEqual(self.client.charm(starter), 5)
        self.match(starter, 3)
        self.assertEqual(self.client.charm(starter), 8)          # not counted twice either

    def test_a_gun_bought_after_the_login_keeps_counting(self):
        pg.update(AID, lambda st: st.__setitem__("gp", 10 ** 6))
        lf._OWNED_CACHE.clear()
        s = Session()
        self.client.feed(lf.purchase(s, b"\x58\x00" + struct.pack("<I", pg.data()["weapons"][str(AK)]["goods"])))
        self.assertIn(lf._uid_of_item(pg.data()["weapons"][str(AK)]["base"]), self.client.items)
        self.assertEqual(self.client.charm(AK), 0)
        self.match(AK, 5)
        self.assertEqual(self.client.charm(AK), 5)               # was 0: wiped at the next match
        self.match(AK, 4)
        self.assertEqual(self.client.charm(AK), 9)
        self.assertEqual(self.store.get(AID)["weapon_rec"][str(AK)]["kills"], 9)


if __name__ == "__main__":
    unittest.main()
