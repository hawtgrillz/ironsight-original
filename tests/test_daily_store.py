# SPDX-License-Identifier: AGPL-3.0-only
"""The Daily Store (Oct 26, the owner, the
Daily Store with its Refresh button)."""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

DAY = 86400
T0 = 1793000000          # Oct 26 2026,


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.saved = pg.settings
        self.rules = dict(pg.DEFAULTS, accounts="all")
        pg.settings = lambda ms=None: dict(self.rules)
        self.addCleanup(setattr, pg, "settings", self.saved)
        self.st = self.store.get(7)


class Store(Base):
    def test_two_items_a_day_the_same_all_day(self):
        a = pg.daily_store(self.st, T0)
        self.assertEqual(len(a["items"]), 2)
        self.assertNotEqual(a["items"][0][0], a["items"][1][0])
        self.assertEqual(pg.daily_store(self.st, T0 + 3600)["items"], a["items"])
        self.assertEqual(a["ends"], (T0 // DAY + 1) * DAY)
        b = pg.daily_store(self.st, T0 + DAY)
        self.assertEqual(b["day"], "2026-10-27")

    def test_chip_prices_from_the_w_coin_price(self):
        rows = {r[0]: r for r in pg.data()["daily_shop"]}
        for goods, price in pg.daily_store(self.st, T0)["items"]:
            # W-coin / 100, then 25% off (Oct 26), halves up
            self.assertEqual(price, int(-(-rows[goods][3] // 100) * 0.75 + 0.5))

    def test_refresh_costs_ten_chips_and_changes_the_pair(self):
        self.st["chips"] = 15
        before = [g for g, _p in pg.daily_store(self.st, T0)["items"]]
        self.assertEqual(pg.refresh_daily_store(self.st, T0), (True, ""))
        self.assertEqual(self.st["chips"], 5)
        after = [g for g, _p in pg.daily_store(self.st, T0)["items"]]
        self.assertFalse(set(before) & set(after))
        self.assertEqual(pg.refresh_daily_store(self.st, T0), (False, "chips"))

    def test_buy(self):
        self.st["chips"] = 500
        goods, price = pg.daily_store(self.st, T0)["items"][0]
        ok, why, new = pg.buy_daily(self.st, goods, T0)
        self.assertTrue(ok, why)
        self.assertEqual(self.st["chips"], 500 - price)
        self.assertTrue(new)
        self.assertEqual(pg.buy_daily(self.st, goods, T0)[:2], (False, "owned"))
        other = next(r[0] for r in pg.data()["daily_shop"]
                     if r[0] not in [g for g, _p in pg.daily_store(self.st, T0)["items"]])
        self.assertEqual(pg.buy_daily(self.st, other, T0)[:2], (False, "not today"))

    def test_not_enough_chips(self):
        goods, _price = pg.daily_store(self.st, T0)["items"][0]
        self.assertEqual(pg.buy_daily(self.st, goods, T0)[:2], (False, "chips"))

    def test_owned_items_are_not_offered(self):
        rows = pg.data()["daily_shop"]
        self.st["owned"] = sorted(set(self.st["owned"]) | {r[1] for r in rows[5:]})
        offered = {g for g, _p in pg.daily_store(self.st, T0)["items"]}
        self.assertTrue(offered <= {r[0] for r in rows[:5]})

    def test_an_item_owned_since_the_roll_gives_way_but_one_bought_here_stays(self):
        """Nov 5, a player: the login calendar's Glitch AUG A3 (day 3), then the
        same skin in their Daily Items, ticked and not for sale."""
        rows = {r[0]: r for r in pg.data()["daily_shop"]}
        first = pg.daily_store(self.st, T0)["items"]
        (g1, _p1), (g2, _p2) = first
        self.st["owned"] = sorted(set(self.st["owned"]) | {rows[g1][1]})     # got it elsewhere
        now = pg.daily_store(self.st, T0 + 60)["items"]
        self.assertEqual(len(now), 2)
        self.assertNotIn(g1, [g for g, _p in now])
        self.assertIn(g2, [g for g, _p in now])                         # the other one stays
        self.assertEqual(pg.daily_store(self.st, T0 + 120)["items"], now)  # and the new pair holds
        # bought from the Daily Store itself: it stays (ticked), no extra offer
        self.st["chips"] = 500
        self.assertTrue(pg.buy_daily(self.st, g2, T0 + 180)[0])
        self.assertIn(g2, [g for g, _p in pg.daily_store(self.st, T0 + 240)["items"]])

    def test_the_wallet_shows_chips_as_cash(self):
        self.st["chips"] = 42
        self.assertEqual(pg.wallet(self.st)["cash"], 42)
        self.rules["cash_is_chips"] = 0
        self.assertEqual(pg.wallet(self.st)["cash"], 0)


class Funding(Base):
    """The store's supply box panel (Oct 26, the owner)."""
    def test_two_boxes_a_day_and_every_three_days(self):
        rows = pg.funding_boxes()
        self.assertEqual([(r[0], r[2]) for r in rows], [(1, DAY), (2, 3 * DAY)])
        self.assertEqual(pg.funding_left(self.st, T0), {1: 0, 2: 0})

    def test_claim_starts_the_timer(self):
        ok, why, e = pg.claim_funding(self.st, 1, T0)
        self.assertTrue(ok, why)
        self.assertEqual((e["goods"], e["source"]), (self.rules["funding_gp_box"], pg.FUNDING_SOURCE))
        self.assertEqual(pg.funding_left(self.st, T0 + 60)[1], DAY - 60)
        self.assertEqual(pg.claim_funding(self.st, 1, T0 + 60)[:2], (False, "wait"))
        self.assertTrue(pg.claim_funding(self.st, 1, T0 + DAY)[0])
        self.assertTrue(pg.claim_funding(self.st, 2, T0)[0])
        self.assertEqual(pg.funding_left(self.st, T0 + DAY)[2], 2 * DAY)
        self.assertEqual(pg.claim_funding(self.st, 9, T0)[:2], (False, "no such box"))

    def test_they_open(self):
        gp, chips = self.st["gp"], self.st["chips"]
        for bid in (1, 2):
            e = pg.claim_funding(self.st, bid, T0)[2]
            self.assertTrue(pg.receive(self.st, e["suid"])["ok"])
        self.assertGreater(self.st["gp"], gp)
        self.assertGreater(self.st["chips"], chips)

    def test_old_day_numbers(self):
        self.st["funding"] = {str(self.rules["funding_chip_box"]): T0 // DAY}
        self.assertGreater(pg.funding_left(self.st, T0)[2], 0)

    def test_off(self):
        self.rules["funding_boxes"] = 0
        self.assertEqual(pg.funding_boxes(), [])


class S:
    account_id = 7
    launch_id = b"d" * 8


class Messages(Base):
    def setUp(self):
        super().setUp()
        saved = pg.STORE
        pg.STORE = self.store
        self.addCleanup(setattr, pg, "STORE", saved)
        self.saved_state = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False: pg.peek(7, self.store)
        self.addCleanup(setattr, lf, "progress_state", self.saved_state)

    def test_content_table(self):
        m = lf.content_msg()
        self.assertEqual(m[:3], b"\x6c\x78\x01")
        self.assertEqual(struct.unpack_from("<H", m, 3)[0], 5)
        self.assertEqual(len(m), 5 + 0x98)
        self.assertEqual(m[5], 2)

    def test_list(self):
        out = lf.daily_store_list(S(), b"\x70\x0f")
        self.assertEqual(len(out), 1)
        m = out[0]
        self.assertEqual(m[:2], b"\x70\x11")
        n = m[2]
        self.assertEqual(n, 2)
        rows = [struct.unpack_from("<IBI", m, 3 + 9 * i) for i in range(n)]
        self.assertTrue(all(r[1] == 1 for r in rows))
        self.assertEqual(len(m), 3 + 9 * n + 8)
        self.assertEqual(struct.unpack_from("<Q", m, 3 + 9 * n)[0], pg.next_daily_reset())

    def test_buy_reply(self):
        pg.update(7, lambda st: st.update(chips=1000), store=self.store)
        goods = struct.unpack_from("<I", lf.daily_store_list(S(), b"\x70\x0f")[0], 3)[0]
        out = lf.daily_store_buy(S(), b"\x58\x0b" + struct.pack("<I", goods))
        self.assertEqual(out[0][:1], b"\xb7")
        self.assertTrue(any(m[:1] == b"\x29" for m in out))
        self.assertLess(pg.peek(7, self.store)["chips"], 1000)
        # the receipt the store scene closes "Purchase in progress" with: a
        # Storage record, then 58 01 naming that storage uid (Oct 26: the
        # inventory uid left it on "Time out")
        self.assertEqual(out[-2][:3], b"\xdd\x03\x01")
        self.assertEqual(out[-1][:2], b"\x58\x01")
        suid = struct.unpack_from("<Q", out[-1], 2)[0]
        self.assertGreaterEqual(suid, lf.STORAGE_UID_BASE)
        self.assertIn(struct.pack("<Q", suid), out[-2])

    def test_buy_refused_says_why(self):
        pg.update(7, lambda st: st.update(chips=0), store=self.store)
        goods = struct.unpack_from("<I", lf.daily_store_list(S(), b"\x70\x0f")[0], 3)[0]
        out = lf.daily_store_buy(S(), b"\x58\x0b" + struct.pack("<I", goods))
        self.assertFalse(any(m[:2] == b"\x58\x01" for m in out))
        self.assertEqual(out[-1], lf._server_line(lf.DAILY_STORE_REFUSAL_LINES["chips"]))

    def test_supply_list(self):
        m = lf.supply_list_msg()
        self.assertEqual(m[:2], b"\x19\x07")
        rows = [struct.unpack_from("<IIBIB", m, 2 + 14 * i) for i in range((len(m) - 2) // 14)]
        self.assertEqual(len(m), 2 + 14 * len(rows))
        self.assertEqual([(r[0], r[2], r[3]) for r in rows], [(1, 2, DAY), (2, 2, 3 * DAY)])

    def test_the_store_asks_for_the_list(self):
        out = lf.supply_list(S(), b"\x19\x0a")
        self.assertEqual([m[:2] for m in out], [b"\x19\x07"])

    def test_state_and_claim(self):
        st = lf.supply_state(S(), b"\x19\x0b")[0]
        self.assertEqual(st[:2], b"\x19\x08")
        self.assertEqual(struct.unpack_from("<d", st, 2)[0], 3600.0)      # ask again in an hour
        recs = [struct.unpack_from("<IBd", st, 10 + 13 * i) for i in range(2)]
        self.assertEqual([(r[0], r[2]) for r in recs], [(1, 0.0), (2, 0.0)])
        out = lf.supply_claim(S(), b"\x19\x0c" + struct.pack("<I", 1))
        self.assertEqual(out[0][:3], b"\xdd\x03\x01")
        self.assertEqual(struct.unpack_from("<I", out[0], 3 + 12)[0], pg.FUNDING_SOURCE)  # goods, suid, source
        self.assertEqual(out[-1], b"\x19\x09" + struct.pack("<IB", 1, 1))
        again = lf.supply_claim(S(), b"\x19\x0c" + struct.pack("<I", 1))
        self.assertEqual(again[0][:2], b"\x19\x08")
        left = struct.unpack_from("<IBd", again[0], 10)
        self.assertGreater(left[2], DAY - 120)
        self.assertEqual(struct.unpack_from("<d", again[0], 2)[0], 3600.0)

    def test_refresh_reply(self):
        pg.update(7, lambda st: st.update(chips=10), store=self.store)
        out = lf.daily_store_refresh(S(), b"\x70\x10")
        self.assertEqual(out[0][:2], b"\x70\x11")
        self.assertEqual(out[-1][:1], b"\x29")
        self.assertEqual(pg.peek(7, self.store)["chips"], 0)


if __name__ == "__main__":
    unittest.main()
