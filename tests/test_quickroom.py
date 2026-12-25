# SPDX-License-Identifier: AGPL-3.0-only
"""Two players in Quick Play share one room, countdown and map vote."""

from pathlib import Path
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class FakeStore:
    """Two accounts with their own call signs (a room list leaves a repeated name out)."""
    class Account:
        def __init__(self, aid):
            self.handle = f"Player{aid}"

    def get_account(self, aid):
        return self.Account(aid)


class QuickRoom(unittest.TestCase):
    def setUp(self):
        self._ms = login_flow.match_settings
        self._set_map = login_flow.set_map
        login_flow.match_settings = lambda: {"standby_seconds": 30, "bots_per_team": 3, "map": 1001}
        login_flow.set_map = lambda m: None
        login_flow._QP.clear()
        login_flow._standby_started.clear()
        matchstate.MATCH.players.clear()
        self.handler = login_flow.make_login_handler(FakeStore())
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        tdm = bytes.fromhex("4100010101000000036e6165000000000000000000")

        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 1
        self.ra = list(self.handler(self.a, Frame(0, tdm))) + list(self.handler(self.a, Frame(0, b"\x46")))
        time.sleep(0.2)
        self.rb = list(self.handler(self.b, Frame(0, tdm))) + list(self.handler(self.b, Frame(0, b"\x46")))

    def test_second_player_shares_vote(self):
        maps_a = next(m for m in self.ra if m[:1] == b"\x43")
        maps_b = next(m for m in self.rb if m[:1] == b"\x43")
        self.assertEqual(maps_a, maps_b)
        wait_b = struct.unpack_from("<I", next(m for m in self.rb if m[:1] == b"\x46"), 1)[0]
        self.assertTrue(27 <= wait_b <= 30)
        # A's room list was refreshed with two real players
        lists = [m for m in self.a.pushed if m[:1] == b"\x3d"]
        self.assertTrue(lists)
        self.assertEqual(lists[-1].count(login_flow._wstr("Player1")), 1)
        self.assertEqual(lists[-1].count(login_flow._wstr("Player2")), 1)

    def test_leaving_drops_from_room(self):
        list(self.handler(self.b, Frame(0, b"\x32")))
        self.assertNotIn(self.b.launch_id, login_flow._QP["room"]["members"])

    def tearDown(self):
        # the room's timers (bot votes, the vote's end, closing the room)
        # would fire seconds later, in other tests, and set the real map: the
        # flaky Search and Destroy / Secure Point failures of Nov 1
        for t in threading.enumerate():
            if isinstance(t, threading.Timer):
                t.cancel()
        login_flow.match_settings = self._ms
        login_flow.set_map = self._set_map
        login_flow._standby_started.clear()
        login_flow._QP.clear()
        for aid in (1, 2):
            login_flow._account_handle.pop(aid, None)      # the FakeStore's names


if __name__ == "__main__":
    unittest.main()


class PlayerVote(unittest.TestCase):
    def test_vote_counts_and_moves(self):
        import struct as _s
        from sightline_dev import login_flow as lf

        class S:
            def __init__(self, l):
                self.launch_id = l
                self.got = []

            def push(self, m):
                self.got.append(m)
        a, b = S(b"a" * 8), S(b"b" * 8)
        qp = {"mode": 1, "done": False, "maps": [1001, 1006, 1014], "votes": {1001: 1, 1006: 0, 1014: 2},
              "members": {a.launch_id: (a, "A"), b.launch_id: (b, "B")}}
        lf._QP["room"] = qp
        try:
            out = lf.vote_map(a, b"\x42" + _s.pack("<I", 1006))
            self.assertEqual(qp["votes"][1006], lf.PLAYER_VOTE_WEIGHT)
            self.assertEqual(out[0][0], 0x42)
            self.assertEqual(b.got, out)                       # the other player sees it
            lf.vote_map(a, b"\x42" + _s.pack("<I", 1001))      # changes its mind
            self.assertEqual(qp["votes"], {1001: 1 + lf.PLAYER_VOTE_WEIGHT, 1006: 0, 1014: 2})
            self.assertEqual(lf.vote_map(a, b"\x42" + _s.pack("<I", 9999)), [])   # not on the list
        finally:
            lf._QP.pop("room", None)


class OneVoteEach(unittest.TestCase):
    """Oct 31, a player's report. A player's vote shows as one; ties go to the players' pick."""

    def test_one_vote_per_player(self):
        from sightline_dev import login_flow as lf
        self.assertEqual(lf.PLAYER_VOTE_WEIGHT, 1)

    def test_tie_goes_to_the_players_pick(self):
        from sightline_dev import login_flow as lf
        maps = [1001, 1006, 1014]
        votes = {1001: 1, 1006: 1, 1014: 0}          # bot on 1001, player on 1006
        voters = {b"p" * 8: 1006}
        for r in (lambda: 0.0, lambda: 0.99):
            self.assertEqual(lf._vote_winner(maps, votes, voters, r), 1006)

    def test_more_votes_still_win(self):
        from sightline_dev import login_flow as lf
        self.assertEqual(lf._vote_winner([1, 2], {1: 2, 2: 1}, {b"p" * 8: 2}, lambda: 0.5), 1)

    def test_bot_votes_are_few(self):
        from sightline_dev import login_flow as lf
        self.assertLessEqual(lf._bot_vote_count(), 2)

    def test_a_lone_players_pick_always_beats_the_bots(self):
        """Nov 6, a player's report. Two
        bot votes on one other map beat a player voting alone; the bots
        now cast one vote, so wherever it goes, the player's map wins."""
        from unittest import mock
        from sightline_dev import login_flow as lf
        with mock.patch.object(lf, "match_settings", lambda: {}):
            n = lf._bot_vote_count()
        self.assertEqual(n, 1)
        maps = [1001, 1006, 1014]
        for bot_pick in maps:
            votes = {m: 0 for m in maps}
            votes[1006] += 1                                  # the player
            votes[bot_pick] += n
            for r in (lambda: 0.0, lambda: 0.99):
                self.assertEqual(lf._vote_winner(maps, votes, {b"p" * 8: 1006}, r), 1006)


class RoomPerMode(unittest.TestCase):
    """Nov 8, a player: a report. A second player queueing another mode took the one Quick
    Play room slot while the first one's room counted down: the first
    player's vote went to the other room and was dropped, and the match
    worker's map came from the other room (the mode's first listed map)."""

    def setUp(self):
        from sightline_dev import login_flow as lf
        self.lf = lf
        lf._QP.clear()
        self.addCleanup(lf._QP.clear)

        class S:
            def __init__(self, l):
                self.launch_id = l
                self.got = []

            def push(self, m):
                self.got.append(m)
        self.a, self.b = S(b"a" * 16), S(b"b" * 16)
        self.tdm = {"mode": 1, "done": False, "ends": time.monotonic() + 20, "maps": [1028, 1013, 1024],
                    "votes": {1028: 0, 1013: 0, 1024: 0}, "members": {self.a.launch_id: (self.a, "A")}}
        lf._QP["room"] = self.tdm
        lf._qp_rooms()[1] = self.tdm
        self.scp = {"mode": 14, "done": False, "ends": time.monotonic() + 30, "maps": [1024, 1006, 1014],
                    "votes": {1024: 0, 1006: 0, 1014: 0}, "members": {self.b.launch_id: (self.b, "B")}}
        lf._QP["room"] = self.scp                      # B's room came second
        lf._qp_rooms()[14] = self.scp

    def test_vote_goes_to_the_voters_room(self):
        out = self.lf.vote_map(self.a, b"\x42" + struct.pack("<I", 1013))     # Cruise
        self.assertTrue(out)
        self.assertEqual(self.tdm["votes"][1013], 1)
        self.assertEqual(sum(self.scp["votes"].values()), 0)

    def test_worker_map_is_the_players_room_vote(self):
        self.lf.vote_map(self.a, b"\x42" + struct.pack("<I", 1013))
        self.tdm["votes"][1028] += 1                  # the one bot vote went elsewhere: a tie
        self.tdm["winner"] = self.lf._vote_winner(self.tdm["maps"], self.tdm["votes"], self.tdm["voters"], lambda: 0.5)
        self.assertEqual(self.tdm["winner"], 1013)    # the tie goes to the player's pick
        self.assertEqual(self.lf._worker_room_map(1, self.a.launch_id), 1013)
        self.assertEqual(self.lf._worker_room_map(1), 1013)

    def test_leaving_leaves_ones_own_room(self):
        self.lf._qp_leave(self.a.launch_id)
        self.assertNotIn(self.a.launch_id, self.tdm["members"])
        self.assertIn(self.b.launch_id, self.scp["members"])
