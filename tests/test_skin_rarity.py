# SPDX-License-Identifier: AGPL-3.0-only
"""Skins by rarity (Oct 26, the owner's report: common skins for GP,
rare ones for chips, the rarest only from boxes; Gold and Nebula earned)."""
import os
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

D = pg.data()
GOLD_AK, NEBULA_AK = 212011001, 325121001       # GP 130,000 / 250,000 in the game's list
LEGENDARY = 303551001                           # 1,500 chips in the game's list
EPIC_CHIPS, COMMON_GP = 301841001, 200011001     # 500 chips / 40,000 GP


class Rules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.saved = pg.settings
        self.rules = dict(pg.DEFAULTS, accounts="all")
        pg.settings = lambda ms=None: dict(self.rules)
        self.addCleanup(setattr, pg, "settings", self.saved)
        self.st = self.store.get(7)
        self.st.update(gp=10 ** 7, chips=10 ** 5)

    def test_gold_and_nebula_are_earned(self):
        self.assertEqual(pg.buy(self.st, GOLD_AK)[:2], (False, "earned"))
        self.assertEqual(pg.buy(self.st, NEBULA_AK)[:2], (False, "earned"))

    def test_legendary_only_from_boxes(self):
        self.assertEqual(pg.buy(self.st, LEGENDARY)[:2], (False, "boxes only"))

    def test_common_for_gp_rarer_for_chips(self):
        gp, chips = self.st["gp"], self.st["chips"]
        self.assertTrue(pg.buy(self.st, COMMON_GP)[0])
        self.assertEqual(self.st["gp"], gp - 40000)
        self.assertTrue(pg.buy(self.st, EPIC_CHIPS)[0])
        self.assertEqual(self.st["chips"], chips - 375)          # 500 chips, 25% off (Oct 26)

    def test_off(self):
        self.rules["skin_rarity_rules"] = 0
        self.assertTrue(pg.buy(self.st, LEGENDARY)[0])

    def test_the_legendaries_no_box_had_are_in_the_special_weapon_box(self):
        pool = {int(i) for _g, i in D["legendary_pool"]}
        self.assertTrue(pool)
        rng = random.Random(3)
        got = set()
        for _ in range(3000):
            st = pg.new_state()
            got.add(pg.open_box(st, self.rules["legendary_box"], rng)["got"].get("item"))
        self.assertTrue(pool & got)

    def test_refusal_says_why(self):
        saved = pg.STORE
        pg.STORE = self.store
        self.addCleanup(setattr, pg, "STORE", saved)
        saved_state = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False: pg.peek(7, self.store)
        self.addCleanup(setattr, lf, "progress_state", saved_state)

        class S:
            account_id = 7
            launch_id = b"r" * 8
        out = lf.purchase(S(), b"\x58\x00" + struct.pack("<I", GOLD_AK))
        self.assertEqual(out[-1][:1], b"\x2b")


if __name__ == "__main__":
    unittest.main()
