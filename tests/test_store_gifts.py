# SPDX-License-Identifier: AGPL-3.0-only
"""The store's Gift (Nov 14, the owner; a player Nov 12): 58 00 <u32 goods>
<u32 recipient> <u16 level> <B1Str ""> (13 bytes). The sender pays the
store's price, the goods goes to the recipient's Storage with source 6 and
the sender's name, the popup gets 5e."""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

D = pg.data()
BOX = 91673001                  # a box the CHIP Store sells for 5 chips
SENDER, FRIEND = 7, 8


def gift(goods, to, level=1):
    return b"\x58\x00" + struct.pack("<IIH", goods, to, level) + b"\x00"


class S:
    account_id = SENDER
    launch_id = b"g" * 8


def a_shop_skin():
    for g, row in (D.get("shop") or {}).items():
        if (pg.gun_for_goods(int(g)) is None and not pg.skin_sale_rule(int(row[0]))
                and int(row[0]) not in pg.owned_items({"owned": []})):
            return int(g), int(row[0]), int(row[1])
    raise AssertionError("no shop skin")


class Gifts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        saved = pg.STORE
        pg.STORE = self.store
        self.addCleanup(setattr, pg, "STORE", saved)
        for name in ("progress_state", "is_banned", "_friend_name", "_push_aid", "match_settings", "_remote_progress"):
            if hasattr(lf, name):
                self.addCleanup(setattr, lf, name, getattr(lf, name))
        lf.progress_state = lambda aid, cached_only=False, fresh=False: pg.peek(aid, self.store)
        lf.is_banned = lambda aid, handle=None, wait=True: False
        lf._friend_name = {SENDER: "Sender", FRIEND: "Friend"}.get
        self.pushed = []
        lf._push_aid = lambda aid, msgs: self.pushed.append((aid, list(msgs)))
        saved_ms = lf.match_settings
        self.settings = {}
        lf.match_settings = lambda: dict(saved_ms(), **self.settings)
        pg.update(SENDER, lambda st: st.update(gp=50000, chips=100), store=self.store)
        pg.update(FRIEND, lambda st: st.update(gp=0, chips=0), store=self.store)

    def st(self, aid):
        return pg.peek(aid, self.store)

    def test_a_box_goes_to_their_storage(self):
        out = lf.purchase(S(), gift(BOX, FRIEND))
        self.assertEqual(out[0], b"\x5e")                                  # "The gift you sent is stored ..."
        self.assertEqual(self.st(SENDER)["chips"], 95)                     # the store's price, in its currency
        store = self.st(FRIEND).get("storage") or []
        self.assertEqual([(e["goods"], e["source"], e["from"]) for e in store], [(BOX, 6, "Sender")])
        self.assertFalse(self.st(SENDER).get("storage"))                  # nothing for the sender
        (aid, msgs), = self.pushed
        self.assertEqual(aid, FRIEND)
        self.assertTrue(any(m[:2] == b"\xdd\x03" and "Sender".encode("utf-16-le") in m for m in msgs))
        # opened from Storage like a bought one
        got = pg.update(FRIEND, lambda st: pg.receive(st, store[0]["suid"]), store=self.store)
        self.assertTrue(got["ok"])

    def test_never_to_yourself(self):
        out = lf.purchase(S(), gift(BOX, SENDER))
        self.assertEqual(out[0][:1], b"\x1f")
        self.assertEqual(self.st(SENDER)["chips"], 100)
        self.assertFalse(self.st(SENDER).get("storage"))
        self.assertEqual(self.pushed, [])

    def test_not_enough_money(self):
        pg.update(SENDER, lambda st: st.update(chips=2), store=self.store)
        out = lf.purchase(S(), gift(BOX, FRIEND))
        self.assertEqual(out[0][:1], b"\x1f")
        self.assertFalse(self.st(FRIEND).get("storage"))

    def test_a_skin_they_have_is_not_sent(self):
        goods, item, price = a_shop_skin()
        pg.update(FRIEND, lambda st: st.setdefault("owned", []).append(item), store=self.store)
        gp = self.st(SENDER)["gp"]
        out = lf.purchase(S(), gift(goods, FRIEND))
        self.assertEqual(out[0][:1], b"\x1f")
        self.assertEqual(self.st(SENDER)["gp"], gp)
        # one they don't have: into Storage, theirs when received
        pg.update(FRIEND, lambda st: st.update(owned=[]), store=self.store)
        out = lf.purchase(S(), gift(goods, FRIEND))
        self.assertEqual(out[0], b"\x5e")
        self.assertEqual(self.st(SENDER)["gp"], gp - price)
        e = self.st(FRIEND)["storage"][0]
        self.assertEqual(e["item"], item)
        self.assertEqual(lf.purchase(S(), gift(goods, FRIEND))[0][:1], b"\x1f")   # already waiting there
        pg.update(FRIEND, lambda st: pg.receive(st, e["suid"]), store=self.store)
        self.assertIn(item, pg.owned_items(self.st(FRIEND)))

    def test_money_back_when_it_cant_be_delivered(self):
        pg.update(FRIEND, lambda st: st.update(storage=[{"suid": i, "goods": BOX, "source": 0, "t": 0}
                                                         for i in range(pg.STORAGE_MAX)]), store=self.store)
        out = lf.purchase(S(), gift(BOX, FRIEND))
        self.assertEqual(out[0][:1], b"\x1f")
        self.assertEqual(self.st(SENDER)["chips"], 100)

    def test_one_time_packages_and_off(self):
        once = sorted(pg.onetime_packages())[0]
        self.assertEqual(pg.gift_offer(once), {"reason": "one per account"})
        self.assertEqual(lf.purchase(S(), gift(once, FRIEND))[0][:1], b"\x1f")
        self.settings["store_gifts"] = False
        self.assertEqual(lf.purchase(S(), gift(BOX, FRIEND))[0][:1], b"\x1f")
        self.assertEqual(self.st(SENDER)["chips"], 100)

    def test_a_plain_buy_still_buys(self):
        out = lf.purchase(S(), b"\x58\x00" + struct.pack("<I", BOX))
        self.assertEqual(out[-1][:2], b"\x58\x01")
        self.assertEqual(self.st(SENDER)["chips"], 95)

    def test_the_record_names_the_sender(self):
        rec = lf.storage_record(BOX, 0x40000001, 0, 6, "Sender")
        plain = lf.storage_record(BOX, 0x40000001, 0, 0)
        self.assertEqual(plain[-2:], b"\x00\x00")
        self.assertEqual(rec[len(plain) - 2:], b"\x0c" + "Sender".encode("utf-16-le") + b"\x00")


if __name__ == "__main__":
    unittest.main()
