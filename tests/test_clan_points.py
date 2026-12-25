# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: clan battles move the clans' rank points by the game's own clan ranking rules (game_config.lua
ranking_*): start 0, a win +20, a loss -0 / -4 / -8 / -12 / -16 / -20 by grade (Bronze 0, Silver 500, Gold 1000,
Platinum 1500, Diamond 2000, Master 2500), never below 0; shown on the Clan screen and in Search Clan."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import clans  # noqa: E402


class ClanPoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.a, _ = clans.create(1, "Alpha", "AAAA")
        self.b, _ = clans.create(2, "Bravo", "BBBB")

    def test_a_battle(self):
        self.assertEqual(clans.clan_points(self.a), 0)
        self.assertEqual(clans.add_result(self.a["id"], True), 20)
        self.assertEqual(clans.add_result(self.b["id"], False), 0)              # Bronze loses nothing, never < 0
        a = clans.get(self.a["id"])
        self.assertEqual((a["wins"], a["losses"], a["points"]), (1, 0, 20))

    def test_a_loss_costs_more_in_higher_grades(self):
        for pts, lose in ((499, 0), (500, 4), (1000, 8), (1500, 12), (2000, 16), (2500, 20), (4000, 20)):
            with self.subTest(pts):
                clans._doc()["clans"][str(self.a["id"])]["points"] = pts
                self.assertEqual(clans.add_result(self.a["id"], False), pts - lose)

    def test_the_clan_screen_shows_them(self):
        clans.add_result(self.a["id"], True)
        msg = clans.info_msg(clans.get(self.a["id"]))
        self.assertIn(struct.pack("<III", 20, 0, 1), msg)          # rank points, losses, wins


if __name__ == "__main__":
    unittest.main()
