# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's match played in a match worker is joined there (Nov 15: joining a friend's room whose match was under way, or coming
back to it after leaving, put them in a public Team Deathmatch: the main
process's StartGame took them into the main process's match).
login_flow._room_worker_of / _room_join_its_worker."""

from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

from test_room_join import A, B, C, Base, enter, start  # noqa: E402


class Router:
    def __init__(self):
        self.st = {}

    def ready(self):
        return sorted(self.st.items())


class LateWorker(Base):
    def setUp(self):
        super().setUp()
        _out, self.room = self.make()
        lf.room_enter(self.s[B], enter(self.room["id"]), start, "Bravo")
        self.router = Router()
        for name, value in (("_running_mode", lambda launch: 5), ("_free_worker", lambda: 2),
                            ("_router", lambda: self.router)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.addCleanup(lf._ROOM_WORKER.clear)
        saved = lf._ROOM_JOIN_WORKER["fn"]
        self.addCleanup(lf._ROOM_JOIN_WORKER.__setitem__, "fn", saved)
        self.sent = []
        lf._ROOM_JOIN_WORKER["fn"] = lambda ss, i, m, mp, h, t: self.sent.append((ss.account_id, i, m, mp, t)) or True
        lf.room_user_setting(self.s[B], b"\x3c\x01\x01")          # Bravo ready
        self.assertEqual(lf.room_start(self.s[A], start, lf._ROOM_JOIN_WORKER["fn"]), [])
        self.mode = cr.room_of(A)["mode"]
        self.assertEqual([x[:2] for x in self.sent], [(A, 2), (B, 2)])
        self.sent.clear()
        for s in self.s.values():
            s.got.clear()

    def playing(self, *aids, over=False):
        self.router.st[2] = {"mode": self.mode, "map": 1022, "over": over, "active": len(aids),
                             "players": [{"a": a, "fin": False} for a in aids]}

    def test_a_joiner_goes_to_the_rooms_worker(self):
        self.playing(A, B)
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(out, [])
        self.assertEqual(self.sent, [(C, 2, self.mode, 1022, cr.room_of(C)["teams"][C])])
        self.assertEqual(self.s[C].got[0][:1], b"\x31")              # the room first
        self.assertNotIn(start(C), self.s[C].got)                    # not the main process's match

    def test_coming_back_after_leaving(self):
        lf.room_leave(B)                                              # left the match early: out of the room
        self.playing(A)
        lf._ROOM_WORKER[self.room["id"]]["at"] -= 2 * lf.MATCH_LOAD_SECONDS
        out = lf.room_enter(self.s[B], enter(self.room["id"]), start, "Bravo")
        self.assertEqual(out, [])
        self.assertEqual([x[:2] for x in self.sent], [(B, 2)])

    def test_a_members_start_goes_there_too(self):
        self.playing(A)
        lf._ROOM_WORKER[self.room["id"]]["at"] -= 2 * lf.MATCH_LOAD_SECONDS
        self.assertEqual(lf.room_start(self.s[B], start, lambda ss, i, m, mp, h, t, kicked=None:
                                       self.sent.append((ss.account_id, i)) or True), [])
        self.assertEqual(self.sent, [(B, 2)])

    def test_its_match_over_the_room_waits_again(self):
        self.playing(A, B, over=True)
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(self.sent, [])
        self.assertNotIn(start(C), out)
        self.assertEqual(cr.room_of(C)["status"], cr.STATUS_WAITING)
        self.assertNotIn(self.room["id"], lf._ROOM_WORKER)

    def test_nobody_of_the_room_left_in_it(self):
        self.playing(77)                                              # someone else's players
        lf._ROOM_WORKER[self.room["id"]]["at"] -= 2 * lf.MATCH_LOAD_SECONDS
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(self.sent, [])
        self.assertNotIn(start(C), out)
        self.assertEqual(cr.room_of(C)["status"], cr.STATUS_WAITING)

    def test_just_sent_the_worker_not_reporting_yet(self):
        self.router.st.clear()
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(out, [])
        self.assertEqual([x[:2] for x in self.sent], [(C, 2)])

    def test_a_worker_refusing_keeps_them_in_the_room(self):
        self.playing(A, B)
        lf._ROOM_JOIN_WORKER["fn"] = lambda *x: False
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(len(out), 2)               # the line is longer than a chat line holds
        self.assertTrue(all(m[:1] == b"\x2b" for m in out))
        self.assertIn("can't be joined right now".encode("utf-16-le"), out[0])
        self.assertNotIn(start(C), self.s[C].got)

    def test_an_earlier_room_of_that_number(self):
        self.playing(A, B)
        lf._ROOM_WORKER[self.room["id"]]["created"] = self.room["created"] - 600
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(out[-1], start(C))
        self.assertNotIn(self.room["id"], lf._ROOM_WORKER)

    def test_setting_off_is_as_before(self):
        self.settings = dict(self.settings, room_late_join_worker=False)
        self.playing(A, B)
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(out[-1], start(C))
        self.assertEqual(self.sent, [])

    def test_a_match_played_here_forgets_the_worker(self):
        self.playing(A, B, over=True)
        lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")    # back to waiting
        lf._running_mode = lambda launch: None
        lf._ROOM_WORKER[self.room["id"]] = {"worker": 2, "mode": self.mode, "map": 1022, "at": time.monotonic(),
                                            "created": self.room["created"]}
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertNotIn(self.room["id"], lf._ROOM_WORKER)


if __name__ == "__main__":
    unittest.main()
