# SPDX-License-Identifier: AGPL-3.0-only
"""When the Quick Play map vote closes (Nov 12: the game's own 5 s
between votes left room for one change)."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    def __init__(self, launch):
        self.launch_id = launch
        self.got = []

    def push(self, m):
        self.got.append(m)


class Close(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)

    def test_the_setting(self):
        self.assertEqual(lf.map_vote_close_seconds(), 5.0)          # as before
        self.settings["map_vote_close_seconds"] = 2
        self.assertEqual(lf.map_vote_close_seconds(), 2.0)
        self.settings["map_vote_close_seconds"] = 0
        self.assertEqual(lf.map_vote_close_seconds(), 1.0)          # never at the very start
        self.settings["map_vote_close_seconds"] = "x"
        self.assertEqual(lf.map_vote_close_seconds(), 5.0)

    def test_votes_count_until_the_winner_not_the_room_closing(self):
        a = S(b"v" * 8)
        qp = {"mode": 1, "done": True, "maps": [1001, 1006], "votes": {1001: 0, 1006: 0},
              "members": {a.launch_id: (a, "A")}}
        saved = lf._QP.get("room")
        self.addCleanup(lambda: lf._QP.__setitem__("room", saved) if saved is not None else lf._QP.pop("room", None))
        lf._QP["room"] = qp
        self.assertTrue(lf.vote_map(a, b"\x42" + struct.pack("<I", 1006)))   # room closed, vote still open
        qp["winner"] = 1006
        self.assertEqual(lf.vote_map(a, b"\x42" + struct.pack("<I", 1001)), [])


if __name__ == "__main__":
    unittest.main()
