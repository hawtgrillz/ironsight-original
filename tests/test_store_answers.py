# SPDX-License-Identifier: AGPL-3.0-only
"""The store's answers (Oct 26): a refused buy gets the store's own
popup (GameMessage 1f) instead of hanging on "Purchase in progress" and
saying Time out, and the "Purchase complete" box's Use hands the bought
item over (Storage Receive b7 <the receipt's storage uid>)."""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

SMOKE, SMOKE_DAY = 50080001, 50082001


class S:
    account_id = 7
    launch_id = b"s" * 8


class StoreAnswers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.store.get(7)
        saved = pg.STORE
        pg.STORE = self.store
        self.addCleanup(setattr, pg, "STORE", saved)
        saved_state = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False: pg.peek(7, self.store)
        self.addCleanup(setattr, lf, "progress_state", saved_state)
        pg.update(7, lambda st: st.update(gp=100000), store=self.store)

    def buy(self, goods):
        return lf.purchase(S(), b"\x58\x00" + struct.pack("<I", goods))

    def test_a_rental_is_refused_with_the_stores_popup(self):
        out = self.buy(SMOKE_DAY)
        self.assertIn(lf.game_message(lf.STORE_CONDITIONS), out)
        self.assertTrue(any(b"Permanent".decode() in m[2:].decode("utf-16le", "ignore") for m in out if m[:1] == b"\x2b"))

    def test_buying_twice_says_already_purchased(self):
        first = self.buy(SMOKE)
        self.assertEqual(first[-1][:2], b"\x58\x01")
        again = self.buy(SMOKE)
        self.assertIn(lf.game_message(lf.STORE_ALREADY_OWNED), again)

    def test_use_hands_the_item_over(self):
        out = self.buy(SMOKE)
        suid = struct.unpack_from("<Q", out[-1], 2)[0]
        got = lf.receive_storage(S(), b"\xb7" + struct.pack("<QI", suid, 0) + b"\x00")
        self.assertTrue(any(m[:1] == b"\xb7" for m in got))
        self.assertEqual(got[-1], b"\xac\x06" + struct.pack("<Q", suid))
        self.assertNotIn(suid, lf._RECEIPTS)

    def test_use_puts_a_bought_gun_on_the_loadout(self):
        """Oct 27, a player: Use after buying a gun did nothing; it should put
        the gun on the loadout being edited."""
        saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp, "equips.json")
        self.addCleanup(setattr, lf, "EQUIP_PATH", saved)
        lf._OWNED_CACHE.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        ak = pg.data()["weapons"]["1"]
        out = self.buy(ak["goods"])
        suid = struct.unpack_from("<Q", out[-1], 2)[0]
        got = lf.receive_storage(S(), b"\xb7" + struct.pack("<QI", suid, 0) + b"\x00")
        equips = [m for m in got if m[:2] == b"\x55\x00"]
        self.assertTrue(equips)
        self.assertEqual(struct.unpack_from("<Q", equips[0], 4)[0], lf._uid_of_item(ak["base"]))
        self.assertEqual(got[-1][:2], b"\xac\x06")

    def test_rentals_told_apart(self):
        self.assertTrue(lf._is_rental(SMOKE_DAY))
        self.assertFalse(lf._is_rental(SMOKE))
        self.assertFalse(lf._is_rental(30040001))         # a silencer, not sold at all


if __name__ == "__main__":
    unittest.main()
