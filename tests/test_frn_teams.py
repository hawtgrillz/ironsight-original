# SPDX-License-Identifier: AGPL-3.0-only
"""Front Line: a player alone with bots attacks (NAF), as only NAF can take
the points (Nov 5)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import custom_rooms as cr  # noqa: E402


class FrontLineRoomTeams(unittest.TestCase):
    def setUp(self):
        cr.reset()
        self.addCleanup(cr.reset)

    def test_master_of_a_front_line_room_is_naf(self):
        room = cr.create(501, {"name": "FL", "mode": 3, "map": 1021})
        self.assertEqual(room["teams"][501], cr.TEAM_NAF)

    def test_other_modes_keep_eden(self):
        room = cr.create(502, {"name": "TDM", "mode": 1, "map": 1001})
        self.assertEqual(room["teams"][502], cr.TEAM_EDEN)

    def test_changing_the_mode_alone_moves_the_master(self):
        cr.create(503, {"name": "R", "mode": 1, "map": 1001})
        self.assertEqual(cr.update(503, mode=3)["teams"][503], cr.TEAM_NAF)
        self.assertEqual(cr.update(503, mode=1)["teams"][503], cr.TEAM_EDEN)
        self.assertEqual(cr.update(503, name="same mode")["teams"][503], cr.TEAM_EDEN)


if __name__ == "__main__":
    unittest.main()
