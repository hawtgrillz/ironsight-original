# SPDX-License-Identifier: AGPL-3.0-only
"""FinishGameResult e1's first u32 is the kind of match the player's StartGame had (match setting "results_match_kind";
Dec 22, our own test: a room's Highlight set to Unused still played, the game took the room for Quick Play by then)."""

import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

AID = 880002
E1 = b"\xe1" + struct.pack("<I", 2) + b"\x45" + b"records"


class ResultsMatchKind(unittest.TestCase):
    def setUp(self):
        self.ms = {"results_match_kind": True, "results_all_players": False}
        for name, v in (("match_settings", lambda: self.ms), ("_START_KIND", {}), ("_bot_names", lambda: []),
                        ("_result_record", lambda pid, handle, reward=None, place=0: b"R"),
                        ("_worker_results", lambda aid: self.worked)):
            p = mock.patch.object(lf, name, v)
            p.start()
            self.addCleanup(p.stop)
        self.worked = None

    def kind(self):
        return struct.unpack_from("<I", lf.finish_game_result_for(AID, "Me"), 1)[0]

    def test_a_room_and_quick_play(self):
        for worked in (None, E1):                       # played here, or in a match worker
            self.worked = worked
            lf._START_KIND[AID] = 1
            self.assertEqual(self.kind(), 1)
            lf._START_KIND[AID] = 2
            self.assertEqual(self.kind(), 2)

    def test_the_rest_stays(self):
        self.worked = E1
        lf._START_KIND[AID] = 1
        self.assertEqual(lf.finish_game_result_for(AID, "Me"), b"\xe1\x01\x00\x00\x00" + E1[5:])

    def test_off_or_unknown_it_is_quick_play_as_before(self):
        self.worked = E1
        self.assertEqual(self.kind(), 2)                # no StartGame seen (from before an update)
        lf._START_KIND[AID] = 1
        self.ms.pop("results_match_kind")
        self.assertEqual(lf.finish_game_result_for(AID, "Me"), E1)

    def test_results_nobody_asked_for(self):
        """A game that doesn't ask (it records the match) gets them pushed."""
        sent = []
        lf._START_KIND[AID] = 1
        timer = lambda _s, fn: types.SimpleNamespace(start=fn, daemon=True)  # noqa: E731
        with mock.patch.object(lf.threading, "Timer", timer), mock.patch.object(lf, "_results_asked", {}), \
                mock.patch.object(lf, "_session_of", lambda aid, launch: types.SimpleNamespace(push=sent.append)):
            lf._worker_results_unasked(AID, b"L", {"payload": E1, "assigned_at": 1.0})
        self.assertEqual([m[:5] for m in sent], [b"\xe1\x01\x00\x00\x00"])


class RoomPage(unittest.TestCase):
    """After a room match the game opens its room page itself: filled when there is a room, else sent to the lobby."""
    def setUp(self):
        self.ms, self.sent, self.room = {"results_match_kind": True}, [], None
        self.session = types.SimpleNamespace(account_id=AID, launch_id=b"P" * 8, push=self.sent.append)
        for obj, name, v in ((lf, "match_settings", lambda: self.ms), (lf, "_START_KIND", {AID: 1}),
                             (lf.custom_rooms, "room_of", lambda aid: self.room),
                             (lf.custom_rooms, "get", lambda rid: self.room),
                             (lf.matchstate.MATCH, "players", {}),
                             (lf, "_leave_room_reply", lambda s, servers, qp_wait=False: [b"32", b"2e"])):
            p = mock.patch.object(obj, name, v)
            p.start()
            self.addCleanup(p.stop)

    def test_no_room_left(self):
        self.assertEqual(lf._room_back(self.session, 7), [])
        self.assertEqual(self.sent, [b"32", b"2e"])

    def test_in_a_room_again(self):
        self.room = {"id": 9, "members": [AID]}
        self.assertFalse(lf._room_page_out(self.session))
        self.assertEqual(self.sent, [])

    def leave(self, results, left):
        """ExitGame 52, with the results asked for before it or not, and with Exit (83) pressed or not."""
        back, out, gone = [], [], []
        lf._ROOM_RESULTS.clear()
        lf._left_match_at.pop(self.session.launch_id, None)
        self.ms["room_back_after_match"] = True
        if results:
            lf._results_kind(AID, E1)
        if left:
            lf._left_match_at[self.session.launch_id] = lf.time.time()
        for name, v in (("_router", lambda: None), ("rooms_on", lambda: True), ("friend_presence", lambda *a: None),
                        ("_room_match_of", lambda room: True), ("room_leave", lambda aid: gone.append(aid)),
                        ("_room_back_later", lambda s, rid: back.append(rid)),
                        ("_room_page_out_later", lambda s: out.append(1))):
            p = mock.patch.object(lf, name, v)
            p.start()
            self.addCleanup(p.stop)
        lf.exit_game(self.session)
        return back, out, gone

    def test_exit_on_the_end_screens_is_not_leaving_early(self):
        self.room = {"id": 9, "members": [AID]}
        self.assertEqual(self.leave(results=True, left=True), ([9], [], []))
        self.assertEqual(self.leave(results=True, left=False), ([9], [], []))
        self.assertEqual(self.leave(results=False, left=True), ([], [], [AID]))        # in the middle of the match

    def test_exit_on_the_end_screens_with_the_room_gone(self):
        self.assertEqual(self.leave(results=True, left=True), ([], [1], []))
        self.assertEqual(self.leave(results=False, left=True), ([], [], []))

    def test_quick_play_or_off(self):
        lf._START_KIND[AID] = 2
        self.assertFalse(lf._room_page_out(self.session))
        lf._START_KIND[AID] = 1
        self.ms.clear()
        self.assertFalse(lf._room_page_out(self.session))
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
