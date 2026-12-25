# SPDX-License-Identifier: AGPL-3.0-only
"""The scoreboard's line under the teams (Nov 15): StartGame 50's last string
and u32 (the game shows them as "<text> / <number>").
login_flow.start_game_info."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class StartGameInfo(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "region_of"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.addCleanup(setattr, lf.custom_rooms, "room_of", lf.custom_rooms.room_of)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        lf.region_of = lambda aid: "deu"
        self.rooms = {}
        lf.custom_rooms.room_of = lambda aid: self.rooms.get(aid)

    def test_a_custom_rooms_server_and_number(self):
        self.rooms[7] = {"id": 12}
        self.assertEqual(lf.start_game_info(7, 1), ("Europe", 12))

    def test_quick_play_and_its_match(self):
        self.assertEqual(lf.start_game_info(7, 2), ("Europe Quick Play", 0))
        self.assertEqual(lf.start_game_info(7, 2, route=3), ("Europe Quick Play", 3))

    def test_a_room_member_sent_by_quick_play_type_is_quick_play(self):
        self.rooms[7] = {"id": 12}
        self.assertEqual(lf.start_game_info(7, 2), ("Europe Quick Play", 0))


    def test_setting_off_is_as_before(self):
        self.settings["start_game_server_info"] = False
        self.rooms[7] = {"id": 12}
        self.assertEqual(lf.start_game_info(7, 1), ("", 0))

    def test_never_in_the_way(self):
        def boom(aid):
            raise RuntimeError("x")
        lf.custom_rooms.room_of = boom
        self.assertEqual(lf.start_game_info(7, 1), ("", 0))
        self.assertEqual(lf.start_game_info(None, 1), ("", 0))


if __name__ == "__main__":
    unittest.main()
