# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23, Revival: packages of ten or more of one box out of the store (progression "sell_box_packs": 0, or a list of the
ones that stay): not sold, not given as a gift, not on the list the server sends for the store. Who has one opens it."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, progress as pg  # noqa: E402

COSTUME_10, COLLECTION_10, KAWAII, PINK, HONEY, L96A1 = 95343001, 95803001, 95643001, 95743001, 95783001, 95713001
COSTUME = 95333001


def row(goods, place):
    r = bytearray(lf.SHOWCASE_ROW)
    struct.pack_into("<I", r, 0, goods)
    r[lf.SHOWCASE_PLACE] = place
    return bytes(r)


class BoxPacks(unittest.TestCase):
    def setUp(self):
        self.doc = {"progression": {"accounts": "all", "sell_box_packs": 0}}
        for obj, name in ((pg, "_match_settings"), (lf, "match_settings")):
            p = mock.patch.object(obj, name, lambda: self.doc)
            p.start()
            self.addCleanup(p.stop)

    def test_which(self):
        packs = pg.box_packs_off()
        self.assertEqual(len(packs), 14)
        self.assertLessEqual({COSTUME_10, COLLECTION_10, KAWAII, PINK, HONEY, L96A1}, packs)
        self.assertNotIn(COSTUME, packs)

    def test_not_sold_not_given(self):
        for g in pg.box_packs_off():
            self.assertTrue(pg.store_refused(g))
            self.assertFalse(pg.sold_here(g))
        self.assertTrue(pg.sold_here(COSTUME))

    def test_a_list_of_the_ones_that_stay(self):
        """Revival: the Costume Box Package and the Collection Box 10"""
        self.doc["progression"]["sell_box_packs"] = [COSTUME_10, COLLECTION_10]
        packs = pg.box_packs_off()
        self.assertEqual(len(packs), 12)
        self.assertFalse(packs & {COSTUME_10, COLLECTION_10})
        for g in (COSTUME_10, COLLECTION_10):
            self.assertTrue(pg.sold_here(g))
            st = {"chips": 1000}
            self.assertTrue(pg.buy_package(st, g)[0])
        self.assertTrue(pg.store_refused(KAWAII))
        self.doc["progression"]["sell_box_packs"] = []
        self.assertEqual(len(pg.box_packs_off()), 14)

    def test_off_the_stores_list(self):
        msg = b"\x71\x00" + row(COSTUME, 1) + row(KAWAII, 2) + row(95573001, 3) + row(PINK, 4) + row(95763001, 5)
        out = lf.shop_showcase_msg(msg)
        rows = [out[i:i + lf.SHOWCASE_ROW] for i in range(2, len(out), lf.SHOWCASE_ROW)]
        self.assertEqual([(struct.unpack_from("<I", r)[0], r[lf.SHOWCASE_PLACE]) for r in rows],
                         [(COSTUME, 1), (95573001, 2), (95763001, 3)])
        self.doc["progression"]["sell_box_packs"] = 1
        pg._SETTINGS_KEPT[:] = [None, None, None]
        self.assertEqual(lf.shop_showcase_msg(msg), msg)

    def test_who_has_one_opens_it(self):
        st = {"gp": 0, "chips": 0, "owned": [], "storage": []}
        e = pg.to_storage(st, COSTUME_10, 0)
        out = pg.receive(st, e["suid"])
        self.assertTrue(out["ok"])
        self.assertEqual([x["goods"] for x in st["storage"]], [COSTUME] * 10)

    def test_the_original_keeps_them(self):
        self.doc = {"progression": {"accounts": "all"}}
        self.assertEqual(pg.box_packs_off(), frozenset())
        self.assertTrue(pg.sold_here(COSTUME_10))


if __name__ == "__main__":
    unittest.main()
