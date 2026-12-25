# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: the Clan Match reward boxes (game_config.lua clan_match_reward1/2: Clan Supply Box 95543001, Clan Rare
Supply Box 95553001) are in the server's box tables (tools/patch_clan_boxes.py), so one in Storage can be opened."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress  # noqa: E402


class ClanBoxes(unittest.TestCase):
    def test_both_boxes_have_their_tables(self):
        boxes = progress.data()["boxes"]
        self.assertEqual(len(boxes["95543001"]), 148)
        self.assertEqual(len(boxes["95553001"]), 147)
        for g in (95543001, 95553001):
            self.assertEqual(progress._storable(g)[1], "box")

    def test_one_opens(self):
        st = {"storage": [], "gp": 0}
        out = progress.open_box(st, 95543001, rng=random.Random(5))
        self.assertTrue(out, out)


if __name__ == "__main__":
    unittest.main()
