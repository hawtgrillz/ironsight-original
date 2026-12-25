# SPDX-License-Identifier: AGPL-3.0-only
"""30034 "Variant Scope" (Dec 18): the Fire Monkey Variant Scope the game never finished (its
skin_info row 50002 doesn't exist) is never drawn from a box; anyone who has it keeps it."""
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress as pg  # noqa: E402

SKINLESS, FIRE_MONKEY_CLEAR = 30034, 30033
SUPERIOR = 93863001


class SkinlessScope(unittest.TestCase):
    def test_in_the_superior_box_table_but_never_drawn(self):
        with open(pg.ORIGINAL_BOXES_PATH, encoding="utf-8") as fh:
            own = json.load(fh)["boxes"][str(SUPERIOR)]
        self.assertNotIn(SKINLESS, [int(r[4]) for r in own])         # (Dec 23) the game's own box never had it: we put it in
        self.assertIn(SKINLESS, pg.NO_DROP_ITEMS)
        self.assertNotIn(SKINLESS, lf.LOCKED_ITEMS)          # not hidden: an owner keeps it
        rows = [[300340001, 15, 0, "item", SKINLESS, 1], [300330001, 15, 0, "item", FIRE_MONKEY_CLEAR, 1]]
        store = pg.Store(os.path.join(tempfile.mkdtemp(), "progress.json"))
        rng = random.Random(7)
        with mock.patch.object(pg, "_box_table", lambda goods: [list(r) for r in rows]):
            for _ in range(40):
                st = store.get(9)
                st["owned"] = []
                got = pg.open_box(st, SUPERIOR, rng)
                self.assertEqual(got["got"].get("item"), FIRE_MONKEY_CLEAR, got)

    def test_an_owner_keeps_it(self):
        st = {"owned": [SKINLESS]}
        self.assertIn(SKINLESS, pg.owned_items(st))


if __name__ == "__main__":
    unittest.main()
