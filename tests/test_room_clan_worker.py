# SPDX-License-Identifier: AGPL-3.0-only
"""(Nov 25) a custom room goes to a free match worker unless it is a real clan battle."""
import unittest
from unittest import mock

from sightline_dev import login_flow as lf

CLANS = {1: {"id": "a"}, 2: {"id": "b"}, 3: {"id": "a"}}


class RoomClanBattle(unittest.TestCase):
    def check(self, mode, members):
        with mock.patch.object(lf.clans, "clan_of", lambda a: CLANS.get(a)):
            return lf._room_is_clan_battle({"mode": mode, "members": members})

    def test_two_clans_team_mode(self):
        self.assertTrue(self.check(1, [1, 2, 3]))

    def test_a_player_without_a_clan_is_not_a_clan(self):
        self.assertFalse(self.check(1, [1, 9]))            # was taken for a clan battle

    def test_one_clan(self):
        self.assertFalse(self.check(1, [1, 3]))

    def test_free_for_all_never(self):
        self.assertFalse(self.check(2, [1, 2]))

    def test_worker_taken_for_a_mixed_room(self):
        room = {"id": 5, "mode": 1, "map": 0, "master": 1, "members": [1, 9], "teams": {1: 1, 9: 2},
                "kicked_bots": {}}
        went = []
        to_worker = lambda s, i, mode, m, name, team, **k: went.append((i, mode)) or True
        session = mock.Mock(account_id=1, launch_id=101)
        with mock.patch.object(lf.clans, "clan_of", lambda a: CLANS.get(a)), \
                mock.patch.object(lf, "clans_on", lambda: True), \
                mock.patch.object(lf, "_free_worker", lambda: 2), \
                mock.patch.object(lf, "_worker_room_map", lambda mode, *a: 1001), \
                mock.patch.object(lf, "_room_per_team", lambda r: 6), \
                mock.patch.object(lf, "bots_per_team", lambda: 6), \
                mock.patch.object(lf, "room_bot_caps", lambda r: None), \
                mock.patch.object(lf, "_room_goal_asked", lambda r: None), \
                mock.patch.object(lf, "_room_times_asked", lambda r: None), \
                mock.patch.object(lf, "_session_of", lambda a: mock.Mock(account_id=a, launch_id=100 + a)), \
                mock.patch.object(lf, "_handle", lambda a: f"p{a}"), \
                mock.patch.object(lf.custom_rooms, "set_status", lambda *a: None), \
                mock.patch.object(lf, "_log_event", lambda *a, **k: None), \
                mock.patch.dict(lf._match_mode, {}), mock.patch.dict(lf._ROOM_WORKER, {}):
            self.assertTrue(lf._room_to_worker(session, room, to_worker))
        self.assertEqual(went, [(2, 1), (2, 1)])            # a clan player and one without: both to the worker

if __name__ == "__main__":
    unittest.main()
