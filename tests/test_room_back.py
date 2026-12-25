# SPDX-License-Identifier: AGPL-3.0-only
"""Back to the custom room after its match (a player, the owner's pick;
match_settings "room_back_after_match"): a player whose
room match ended goes back into the room (its EnterRoom and players pushed
once the lobby is up), the room waiting again with nobody ready. Players
who left the match early (LeaveGame 83) go to the lobby and out of the
room as before."""

from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import workers  # noqa: E402

from test_room_join import A, B, Base, enter, start  # noqa: E402


class Back(Base):
    settings = dict(Base.settings, room_back_after_match=True)

    def setUp(self):
        super().setUp()
        _out, self.room = self.make()
        lf.room_enter(self.s[B], enter(self.room["id"]), start, "Bravo")
        p = mock.patch.object(lf, "_room_back_later", lambda s, rid: lf._room_back(s, rid))
        p.start()
        self.addCleanup(p.stop)
        for s in self.s.values():
            self.addCleanup(lf._left_match_at.pop, s.launch_id, None)
            self.addCleanup(lf._exit_seen.discard, s.launch_id)
        lf.room_user_setting(self.s[B], b"\x3c\x01\x01")          # Bravo ready
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(cr.room_of(A)["status"], cr.STATUS_PLAYING)
        for s in self.s.values():
            s.got.clear()

    def test_a_finished_player_goes_back_into_the_room(self):
        self.assertEqual(lf.exit_game(self.s[B]), [])
        room = cr.room_of(B)
        self.assertIsNotNone(room)
        self.assertIn(B, room["members"])
        self.assertEqual(room["status"], cr.STATUS_WAITING)
        self.assertEqual(room["ready"], [])
        got = self.s[B].got
        self.assertEqual(got[0], cr.enter_room_msg(room, master=False, status=True))
        self.assertEqual(got[1:], lf.custom_room_users(room))

    def test_the_master_follows_later_and_stays_master(self):
        lf.exit_game(self.s[B])
        lf.exit_game(self.s[A])
        room = cr.room_of(A)
        self.assertEqual(room["master"], A)
        self.assertEqual(sorted(room["members"]), [A, B])
        self.assertEqual(self.s[A].got[0], cr.enter_room_msg(room, master=True, status=True))

    def test_who_left_the_match_goes_to_the_lobby(self):
        lf._left_match_at[self.s[B].launch_id] = time.time()        # LeaveGame 83
        lf.exit_game(self.s[B])
        self.assertIsNone(cr.room_of(B))
        self.assertEqual(self.s[B].got, [])
        self.assertIn(A, cr.room_of(A)["members"])

    def test_an_old_83_does_not_count(self):
        lf._left_match_at[self.s[B].launch_id] = time.time() - lf.ROOM_LEFT_FOR - 1
        lf.exit_game(self.s[B])
        self.assertIn(B, cr.room_of(B)["members"])

    def test_an_early_leaver_after_the_room_turned_back_still_leaves(self):
        lf.exit_game(self.s[A])                                       # back: waiting
        lf._left_match_at[self.s[B].launch_id] = time.time()
        lf.exit_game(self.s[B])
        self.assertIsNone(cr.room_of(B))

    def test_off_everyone_leaves_as_before(self):
        self.settings = dict(self.settings, room_back_after_match=False)
        lf.exit_game(self.s[B])
        self.assertIsNone(cr.room_of(B))
        self.assertEqual(self.s[B].got, [])


class WorkerLeave(unittest.TestCase):
    def test_a_relayed_83_marks_the_player(self):
        sent = []

        class Link:
            relays = {}

            def send(self, kind, header=None, payload=b""):
                sent.append(kind)
                return True

        class Frame:
            flags = 0
            payload = b"\x83"

        class Sess:
            launch_id = b"\x77" * 16

        self.addCleanup(lf._left_match_at.pop, Sess.launch_id, None)
        self.assertIs(workers.ON_LEAVE, lf._note_left_match)
        workers._TCPRelay(Link(), 5, Sess()).frame(Frame())
        self.assertIn(Sess.launch_id, lf._left_match_at)
        self.assertEqual(sent, [workers.K_TCP])


if __name__ == "__main__":
    unittest.main()
