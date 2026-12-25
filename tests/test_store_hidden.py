# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 18: the server refuses a store buy or a gift of goods the Store never shows
(sightline_dev/store_hidden.json, tools/build_store_hidden.py; match settings store_hidden_refused, store_hidden_allow).
On every server. What we sell on purpose keeps selling: shown packages, the showcase's, seasonal ones, the 10+1
bundles, the Collection Box 10, the CHIP Store's boxes, GP packs, skins."""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

AID = 7
MAIN = {"progression": {"accounts": "all"}, "uniform_skin_prices": True, "packages_all_year": True}
ARMORY_S2_PACK = 91063001          # hidden: 4 x Armory S2 Box (Comm.), a box with no drop table
SARAH_7D_HIDDEN = 92293001         # hidden: the character rental pack's hidden twin
COLLECTION_BOX_10 = 95803001       # hidden, but kept on sale (Dec 1)
SUMMER_PACKAGE = 96103001          # seasonal
SHOWN_PACKAGE = 93323001           # Kawaii Killer: shown and sold


class S:
    account_id = AID
    launch_id = b"sh" * 4


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.doc = json.loads(json.dumps(MAIN))
        for obj, name, value in ((pg, "STORE", self.store),
                                 (pg, "_match_settings", lambda: self.doc),
                                 (lf, "match_settings", lambda: dict(self.doc)),
                                 (lf, "progress_state", lambda aid, cached_only=False, fresh=False:
                                  pg.peek(aid, self.store))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        self.addCleanup(lambda: pg._SETTINGS_KEPT.__setitem__(slice(None), [None, None, None]))
        pg._SETTINGS_KEPT[:] = [None, None, None]
        self.addCleanup(lf._KEEP.__setitem__, "progress_remote", lf._KEEP.get("progress_remote"))
        lf._KEEP["progress_remote"] = None
        self.store.get(AID)
        pg.update(AID, lambda st: st.update(gp=10 ** 7, chips=10 ** 6), store=self.store)

    def buy(self, goods):
        return lf.purchase(S(), b"\x58\x00" + struct.pack("<I", goods))

    def wallet(self):
        w = struct.unpack_from("<IHIIII", lf.wallet_msg(AID), 1)
        return w[3], w[4]

    def sold(self, goods):
        return self.buy(goods)[-1][:2] == b"\x58\x01"


class Refused(Base):
    def test_a_hidden_pack_is_refused_and_nothing_is_charged(self):
        before = self.wallet()
        out = self.buy(ARMORY_S2_PACK)
        self.assertIn(lf.game_message(lf.STORE_CONDITIONS), out)
        self.assertEqual(self.wallet(), before)
        self.assertEqual(pg.peek(AID, self.store)["storage"], [])
        self.assertFalse(self.sold(SARAH_7D_HIDDEN))

    def test_a_hidden_pack_as_a_gift_is_refused(self):
        res = lf.progress_change(AID, "gift_charge", {"goods": ARMORY_S2_PACK})["result"]
        self.assertEqual(res, {"ok": False, "reason": "not for sale"})

    def test_setting_off_or_allowed_as_before(self):
        self.doc["store_hidden_refused"] = False
        self.assertTrue(self.sold(ARMORY_S2_PACK))
        self.doc.pop("store_hidden_refused")
        self.doc["store_hidden_allow"] = [SARAH_7D_HIDDEN]
        self.assertTrue(self.sold(SARAH_7D_HIDDEN))


class StillSold(Base):
    def test_what_we_sell_on_purpose(self):
        for goods in (SHOWN_PACKAGE, SUMMER_PACKAGE, COLLECTION_BOX_10):
            self.assertTrue(self.sold(goods), goods)
        bundle = sorted(pg.box_bundles())[0]
        self.assertTrue(self.sold(bundle), bundle)
        for table in ("box_shop", "gp_packs"):
            g = int(sorted(pg.data()[table])[0])
            self.assertFalse(pg.store_refused(g), (table, g))
        hidden = pg.store_hidden()
        self.assertFalse(hidden & {int(g) for g in pg.data()["box_shop"]})
        self.assertFalse(hidden & {int(g) for g in pg.data()["gp_packs"]})
        self.assertFalse(hidden & {int(g) for g in pg.data()["chip_shop"]})
        shown_skin = next(int(g) for g in pg.data()["shop"] if int(g) not in hidden)
        self.assertFalse(pg.store_refused(shown_skin))


class TheList(unittest.TestCase):
    def test_what_it_holds(self):
        doc = json.loads((ROOT / "sightline_dev" / "store_hidden.json").read_text(encoding="utf-8"))
        goods = set(doc["goods"])
        d = pg.data()
        self.assertIn(ARMORY_S2_PACK, goods)
        self.assertNotIn(COLLECTION_BOX_10, goods)
        self.assertIn(str(COLLECTION_BOX_10), doc["allowed"])
        covered = ({int(g) for g in d["package_shop"]} | {int(g) for g in d["shop"]} | {int(g) for g in d["chip_shop"]}
                   | {int(w["goods"]) for w in d["weapons"].values() if w.get("goods")})
        self.assertTrue(goods <= covered)
        self.assertFalse(goods & {int(g) for g in d.get("package_seasons") or {}})
        self.assertFalse(goods & set(pg.box_bundles()))


if __name__ == "__main__":
    unittest.main()
