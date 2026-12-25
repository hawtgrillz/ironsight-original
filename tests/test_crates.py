# SPDX-License-Identifier: AGPL-3.0-only
"""Every crate in the store (Oct 26, the owner)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402

D = pg.data()
HALLOWEEN, WINTER, FLIP, CLAN = 95853001, 95983001, 93203001, 95543001
FUNDING_CHIP_99, EMOTE_BOX = 93673001, 96423001


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.st = pg.Store(os.path.join(self.tmp, "progress.json")).get(7)
        self.st["chips"] = 1000

    def test_seasonal_crates_show(self):
        for g in (HALLOWEEN, WINTER, 95253001, 95563001, 96073001):       # + Holiday, Spring, Kalli's Summer
            self.assertIn(str(g), D["crate_show"])
            self.assertEqual(D["crate_show"][str(g)], 30)

    def test_every_shown_crate_is_sold_and_opens(self):
        for g, chips in D["crate_show"].items():
            self.assertEqual(pg.box_price(int(g)), (chips, "chips"), g)
            self.assertTrue(D["boxes"].get(g), g)                         # it has drops

    def test_new_crates_have_a_price(self):
        self.assertEqual(pg.box_price(FLIP), (60, "chips"))
        ok, why, entry = pg.buy_box(self.st, FLIP)
        self.assertTrue(ok, why)
        self.assertEqual(self.st["chips"], 940)
        self.assertTrue(pg.receive(self.st, entry["suid"])["ok"])

    def test_no_crate_pays_more_chips_than_it_costs(self):
        for g, (price, purse) in D["box_shop"].items():
            rows = D["boxes"].get(g) or []
            total = sum(r[1] for r in rows)
            if purse != "chips" or not total:
                continue
            ev = sum(r[1] * r[5] for r in rows if r[3] == "chip") / total
            self.assertLess(ev, price, g)

    def test_the_ones_zorv_took_off(self):
        # Oct 26, their video: these crates came off the store again
        for g in (91673001, 91693001, 91703001):                         # Cartoon mystery boxes: hidden again
            self.assertNotIn(str(g), D["crate_show"])
        for g in (93073001, 95533001, 95463001, 95473001, CLAN, 95553001, 96243001, 96733001):
            self.assertNotIn(str(g), D["crate_show"])
            self.assertIsNone(pg.box_price(g), g)                         # not sold at all
        self.assertEqual(len(D["crate_show"]), 11)

    def test_rare_skins_twice_as_likely(self):
        # Oct 26, the owner: a report (double rare skins)
        def rare_share(table, weights):
            rare = sum(w for r, w in zip(table, weights) if r[3] == "item"
                       and (pg._skin_of(r[4]) or (0, 0))[0] >= 4)
            return rare / sum(weights)
        table = D["boxes"][str(WINTER)]
        before = rare_share(table, [r[1] for r in table])
        after = rare_share(table, pg.box_weights(table))
        # the game's 5.4 %; 5.0 % since the 18 Winter skins its Conditions named joined it (Nov 30, box_condition_adds)
        self.assertAlmostEqual(before, 0.050, delta=0.005)
        self.assertAlmostEqual(after, 2 * before / (1 + before), places=6)
        self.assertGreater(after, 0.09)
        flat = dict(pg.settings(), rare_drop_boost=1)
        self.assertEqual(pg.box_weights(table, flat), [float(r[1]) for r in table])

    def test_the_roll_uses_the_boost(self):
        import random
        rng = random.Random(7)
        table = D["boxes"][str(WINTER)]
        rare = {r[4] for r in table if r[3] == "item" and (pg._skin_of(r[4]) or (0, 0))[0] >= 4}
        saved = pg.settings
        rules = dict(pg.DEFAULTS, no_duplicates=0)
        pg.settings = lambda ms=None: dict(rules)
        self.addCleanup(setattr, pg, "settings", saved)
        hits = 0
        for _ in range(4000):
            st = {"owned": []}
            out = pg.open_box(st, WINTER, rng)
            hits += out["got"].get("item") in rare
        self.assertGreater(hits / 4000, 0.085)                            # ~10 %, not 5.4 %

    def test_left_out(self):
        self.assertNotIn(str(FUNDING_CHIP_99), D["crate_show"])        # the Funding screen's own
        self.assertNotIn(str(EMOTE_BOX), D["crate_show"])               # every emote is free


if __name__ == "__main__":
    unittest.main()
