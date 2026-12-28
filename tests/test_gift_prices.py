# SPDX-License-Identifier: AGPL-3.0-only
"""A store gift costs what the store asks (Dec 26): progress.gift_offer took the table's own number, the store the price by
rarity ("uniform_skin_prices")."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402


class GiftPrices(unittest.TestCase):
    def setUp(self):
        self.ms = {"uniform_skin_prices": True}
        p = mock.patch.object(pg, "_match_settings", lambda: self.ms)
        p.start()
        self.addCleanup(p.stop)

    def each(self):
        """Every skin and part the store sells: (goods, what a buy takes, what a gift takes)."""
        st0 = {"gp": 10 ** 9, "chips": 10 ** 9, "owned": []}
        have = pg.owned_for_good(st0)
        for table in ("shop", "chip_shop"):
            for g, (item, _price) in pg.data()[table].items():
                if int(item) in have or pg.skin_sale_rule(int(item)) or int(item) in pg.retired_items():
                    continue
                price = pg.price_of_goods(int(g)) if table == "shop" else pg.chip_price_of_goods(int(g))
                yield int(g), ("gp" if table == "shop" else "chips", price), pg.gift_offer(int(g))

    def test_a_gift_costs_what_a_buy_costs(self):
        n = 0
        for goods, (purse, price), offer in self.each():
            self.assertEqual((offer.get("purse"), offer.get("price")), (purse, price), goods)
            n += 1
        self.assertGreater(n, 2000)

    def test_a_real_buy_and_a_real_gift(self):
        goods, item = next((int(g), int(r[0])) for g, r in pg.data()["skin_prices"]["gp"].items()
                           if not pg.skin_sale_rule(int(r[0])) and int(pg.data()["shop"][g][1]) != int(r[1]))
        a, b = ({"gp": 200000, "chips": 0, "owned": [], "log": []} for _ in range(2))
        self.assertTrue(pg.buy(a, goods)[0])
        paid = pg.gift_charge(b, goods)
        self.assertTrue(paid["ok"])
        self.assertEqual((a["gp"], paid["item"]), (b["gp"], item))
        self.assertEqual(pg.gift_refund(b, paid["purse"], paid["price"], goods), {"ok": True})
        self.assertEqual(b["gp"], 200000)

    def test_without_the_setting_the_tables_price(self):
        self.ms = {}
        goods, row = next((int(g), r) for g, r in pg.data()["shop"].items() if not pg.skin_sale_rule(int(r[0]))
                          and pg.gun_for_goods(int(g)) is None and int(r[0]) not in pg.retired_items())
        self.assertEqual(pg.gift_offer(goods)["price"], int(row[1]))

    def test_what_the_original_did_not_sell_is_no_gift(self):
        self.ms = {"original_prices": True}
        goods = next(int(g) for g, r in pg.data()["chip_shop"].items() if not pg.skin_sale_rule(int(r[0]))
                     and pg.game_price(int(g), "chips") is None)
        self.assertEqual(pg.gift_offer(goods), {"reason": "not for sale"})

    def test_a_retired_item_is_no_gift(self):
        goods, row = next((int(g), r) for g, r in pg.data()["shop"].items()
                          if not pg.skin_sale_rule(int(r[0])) and pg.gun_for_goods(int(g)) is None)
        with mock.patch.object(pg, "retired_items", lambda: {int(row[0]): 1}):
            self.assertEqual(pg.gift_offer(goods), {"reason": "not for sale"})


if __name__ == "__main__":
    unittest.main()
