# SPDX-License-Identifier: AGPL-3.0-only
"""Items taken out of the game (Nov 10, the owner,
a player's report): the Karambit 21244 "Rose gold" (rosegold.dds, an icon with
roses) becomes the Rose Gold Karambit 30660 wherever a player has it. Since Dec 23 only while match_settings
"karambit_21244" is off (tests/test_item_swaps.py)."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, progress as pg  # noqa: E402


class Retired(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))

    def test_owners_have_the_rose_gold_one(self):
        st = self.store.get(9)
        st.setdefault("owned", []).append(21244)
        have = pg.owned_items(st)
        self.assertNotIn(21244, have)
        self.assertIn(30660, have)

    def test_the_pass_step_pays_the_rose_gold_one(self):
        goods = next(int(k) for k, g in pg.data()["goods"].items() if g.get("item") == 21244)
        st = self.store.get(9)
        got = pg.grant_goods(st, goods)
        self.assertEqual(got.get("item"), 30660)
        self.assertIn(30660, st["owned"])
        self.assertNotIn(21244, st["owned"])

    def test_an_equipped_one_is_swapped(self):
        old, new = lf._uid_of_item(21244), lf._uid_of_item(30660)
        self.assertIsNotNone(old)
        f = b"\x55\x00\x01\x03" + struct.pack("<Q", old) + b"\x00"
        self.assertEqual(lf._retired_swap(f), b"\x55\x00\x01\x03" + struct.pack("<Q", new) + b"\x00")
        other = b"\x55\x00\x01\x03" + struct.pack("<Q", lf._uid_of_item(21233)) + b"\x00"
        self.assertEqual(lf._retired_swap(other), other)

    def test_test_accounts_lose_it_too(self):
        self.assertEqual(pg.retired_swapped({21244, 1}), {30660, 1})


if __name__ == "__main__":
    unittest.main()
