# SPDX-License-Identifier: AGPL-3.0-only
"""The box page's Try Again (Dec 22). The game sends PurchaseItem 58 00 <goods>, and on 58 01 <uid> opens that box at
once (b7 <uid>). Too few chips, a full Storage and a doubled click must never charge without a box or pay a prize twice."""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402


class S:
    account_id = 7
    launch_id = b"s" * 8


def chip_box():
    for g in sorted(int(k) for k in pg.data()["boxes"]) if "boxes" in pg.data() else ():
        bp = pg.box_price(g)
        if bp and bp[1] == "chips" and bp[0] > 0 and pg.crate_open({}, g):
            return g, bp[0]
    return 90014025, pg.box_price(90014025)[0]


class TryAgain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.store.get(7)
        for obj, name, val in ((pg, "STORE", self.store),
                               (lf, "progress_state", lambda aid, cached_only=False: pg.peek(7, self.store))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, val)
        self.box, self.price = chip_box()

    def set(self, **kw):
        pg.update(7, lambda st: st.update(**kw), store=self.store)

    def state(self):
        return pg.peek(7, self.store)

    def buy(self):
        return lf.purchase(S(), b"\x58\x00" + struct.pack("<I", self.box))

    def open(self, suid):
        return lf.receive_storage(S(), b"\xb7" + struct.pack("<Q", suid))

    def test_too_few_chips(self):
        self.set(chips=self.price - 1, storage=[])
        out = self.buy()
        self.assertIn(lf.game_message(lf.STORE_FAILED), out)
        self.assertFalse(any(m[:2] == b"\x58\x01" for m in out))
        self.assertEqual((self.state()["chips"], self.state()["storage"]), (self.price - 1, []))

    def test_storage_full_charges_nothing_and_says_so(self):
        full = [{"suid": i, "goods": self.box, "source": 0, "t": 0} for i in range(1, pg.STORAGE_MAX + 1)]
        self.set(chips=self.price * 3, storage=full)
        out = self.buy()
        self.assertFalse(any(m[:2] == b"\x58\x01" for m in out))
        self.assertEqual(self.state()["chips"], self.price * 3)
        self.assertEqual(len(self.state()["storage"]), pg.STORAGE_MAX)
        self.assertTrue(any("Storage is full" in m[2:].decode("utf-16le", "ignore") for m in out if m[:1] == b"\x2b"))

    def test_a_doubled_click(self):
        """The page drops a second click while one is on its way. If two came all the same: two boxes for two
        prices, or one and a refusal; nothing is lost."""
        self.set(chips=self.price * 2 - 1, storage=[])
        a, b = self.buy(), self.buy()
        self.assertEqual(a[-1][:2], b"\x58\x01")
        self.assertFalse(any(m[:2] == b"\x58\x01" for m in b))
        self.assertEqual((self.state()["chips"], len(self.state()["storage"])), (self.price - 1, 1))

    def test_a_box_opened_twice_pays_once(self):
        self.set(chips=self.price, storage=[])
        suid = struct.unpack_from("<Q", self.buy()[-1], 2)[0]
        first = self.open(suid)
        self.assertTrue(any(m[:2] == b"\xac\x0f" for m in first))
        before = {k: v for k, v in self.state().items() if k != "rev"}
        second = self.open(suid)
        self.assertFalse(any(m[:2] == b"\xac\x0f" for m in second))
        self.assertEqual({k: v for k, v in self.state().items() if k != "rev"}, before)     # rev counts the writes


if __name__ == "__main__":
    unittest.main()
