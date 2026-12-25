# SPDX-License-Identifier: AGPL-3.0-only
"""A party member's own countdown request and the party leader's for them in the same moment (Dec 24): the
older one ended the newer one's timer, so nobody sent the member into the match and the room stayed at 0."""
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import lanes, login_flow as lf, matchstate, bots, parties  # noqa: E402

TDM = 1


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id, self.pushed = launch_id, account_id, []
        self.push = self.pushed.append


class CountdownRace(unittest.TestCase):
    def setUp(self):
        self.me = FakeSession(b"R" * 16, 21)
        saved = {n: getattr(lf, n) for n in ("match_settings", "set_map", "_worker_for", "_live_match", "_match_full")}
        router, timer, finished = lanes.ROUTER, lf.threading.Timer, bots._STATE.get("finished")
        info, players = dict(lf._MATCH_INFO), dict(matchstate.MATCH.players)

        def restore():
            for n, v in saved.items():
                setattr(lf, n, v)
            lanes.ROUTER, lf.threading.Timer, bots._STATE["finished"] = router, timer, finished
            lf._MATCH_INFO.clear()
            lf._MATCH_INFO.update(info)
            matchstate.MATCH.players.clear()
            matchstate.MATCH.players.update(players)
            lf._standby_started.pop(self.me.launch_id, None)
            lf._GO_TIMERS.pop(self.me.launch_id, None)
            lf._match_mode.pop(self.me.launch_id, None)
            lf._PLACED.pop(self.me.account_id, None)
            lf._QP.clear()
        self.addCleanup(restore)
        lf.match_settings = lambda: {"standby_seconds": 5, "quick_lobby": "off"}
        lf.set_map = lambda m: None
        lf._live_match = lambda launch: None
        lf._match_full = lambda *a: 0
        lanes.ROUTER = None
        self.timers = timers = []

        class T:
            def __init__(self, delay, fn):
                self.fn, self.alive, self.daemon = fn, False, True
                timers.append(self)

            def start(self):
                self.alive = True

            def cancel(self):
                self.alive = False

            def is_alive(self):
                return self.alive
        lf.threading.Timer = T
        lf._QP.clear()
        lf._MATCH_INFO.clear()
        lf._standby_started.pop(self.me.launch_id, None)
        matchstate.MATCH.players.clear()
        bots._STATE["finished"] = True
        lf._match_mode[self.me.launch_id] = TDM
        self.handler = lf.make_login_handler(None)

    def starts(self):
        return sum(1 for m in self.me.pushed if m[:1] == b"\x50")

    def test_the_newest_countdown_starts_the_match(self):
        inside, go_on = threading.Event(), threading.Event()
        calls = []

        def worker_for(*_a):
            calls.append(1)
            if len(calls) == 1:             # the older request is still on its way when the newer one is done
                inside.set()
                go_on.wait(5)
            return None
        lf._worker_for = worker_for
        old = threading.Thread(target=lambda: list(self.handler(self.me, Frame(0, b"\x46"))))
        old.start()
        self.assertTrue(inside.wait(5))
        list(self.handler(self.me, Frame(0, b"\x46")))
        go_on.set()
        old.join(5)
        for t in [t for t in self.timers if t.alive]:
            t.alive = False
            t.fn()
        self.assertEqual(self.starts(), 1)
        self.assertNotIn(self.me.launch_id, lf._standby_started)

    def test_two_who_queue_in_the_same_moment_share_one_room(self):
        other = FakeSession(b"r" * 16, 22)
        self.addCleanup(lambda: (lf._standby_started.pop(other.launch_id, None), lf._GO_TIMERS.pop(other.launch_id, None),
                                 lf._match_mode.pop(other.launch_id, None), lf._map_vote.clear()))
        lf._match_mode[other.launch_id] = TDM
        lf.match_settings = lambda: {"standby_seconds": 20}
        lf._worker_for = lambda *_a: None
        look = lf._qp_room_for

        def slow_look(mode):
            got = look(mode)
            time.sleep(0.05)                # both look before either has made a room
            return got
        maps = []
        with mock.patch.object(lf, "_qp_room_for", slow_look):
            ts = [threading.Thread(target=lambda s=s: maps.append([m for m in self.handler(s, Frame(0, b"\x46")) if m[:1] == b"\x43"]))
                  for s in (self.me, other)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(5)
        room = lf._QP["room"]
        self.assertEqual(set(room["members"]), {self.me.launch_id, other.launch_id})
        self.assertEqual(len(maps), 2)
        self.assertTrue(maps[0])
        self.assertEqual(maps[0], maps[1])                      # the same three maps to vote on

    def test_a_countdown_without_a_timer_doesnt_keep_the_member_out(self):
        launch = self.me.launch_id
        self.assertFalse(lf._counting_down(launch))
        lf._standby_started[launch] = time.monotonic()
        self.assertTrue(lf._counting_down(launch))
        t = lf.threading.Timer(5, lambda: None)
        lf._GO_TIMERS[launch] = t
        lf._standby_started[launch] = time.monotonic() - 60
        self.assertFalse(lf._counting_down(launch))
        t.start()
        self.assertTrue(lf._counting_down(launch))


if __name__ == "__main__":
    unittest.main()
