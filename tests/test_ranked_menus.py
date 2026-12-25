# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (the owner): View Info shows a
player's ranked place, rating and rated matches from ratings.py while ranked is on."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import ratings  # noqa: E402

A, B = 41, 42


class ViewInfoRank(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        self.settings = {"ranked": True}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)

    def test_place_rating_and_games(self):
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.assertEqual(lf._view_info_rank(A), (1, 1216.0, 1))
        self.assertEqual(lf._view_info_rank(B), (2, 1184.0, 1))
        self.assertIn(struct.pack("<IfI", 2, 1184.0, 1), lf.view_info_msg(B, "Bravo"))

    def test_zeros_before_a_rated_match_or_with_ranked_off(self):
        self.assertEqual(lf._view_info_rank(A), (0, 0.0, 0))
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.settings = {}
        self.assertEqual(lf._view_info_rank(A), (0, 0.0, 0))


    def test_the_ranked_panel(self):
        # RankMatch 4d 02 as the game reads it (0x1402de430): f32 rating, u32, u32, u32 games, u32, u8, u64
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        m = lf.ranked_panel_msg(B)
        self.assertEqual(m[:2], b"\x4d\x02")
        self.assertEqual(len(m), 2 + 4 * 5 + 1 + 8)
        rating, _a, _b, games, place = struct.unpack_from("<fIIII", m, 2)
        self.assertEqual((rating, games, place), (1184.0, 1, 2))
        self.settings = {}
        self.assertIsNone(lf.ranked_panel_msg(B))

class EmblemRank(unittest.TestCase):
    """View Info's last field: the Duel rating (the Dynamic Emblem's picture)."""
    def setUp(self):
        import os, tempfile
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        self.settings = {"ranked": True, "duel_rating": True}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)

    def test_duel_rating_at_the_end(self):
        self.assertEqual(lf.view_info_msg(77, "Echo")[-2:], struct.pack("<H", 0))
        ratings.rate_match("d1", {1: [77], 0: [78]}, 1, table="duel")
        self.assertEqual(lf._view_info_emblem_rank(77), 1216)
        self.assertEqual(lf.view_info_msg(77, "Echo")[-2:], struct.pack("<H", 1216))
        self.settings = {}
        self.assertEqual(lf._view_info_emblem_rank(77), 0)


if __name__ == "__main__":
    unittest.main()
