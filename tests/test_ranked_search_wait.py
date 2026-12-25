# SPDX-License-Identifier: AGPL-3.0-only
"""Who searches for a Ranked Match isn't started before enough of them search. The game asks for the countdown (46) as soon as its
search screen is open (lab run 655, Dec 23), and got it: it went into a match alone, and was started a second time with the
others, still loading."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import bots, lanes, login_flow as lf, matchstate  # noqa: E402


class FakeSession:
    peer = None

    def __init__(self, n):
        self.launch_id, self.account_id, self.pushed = bytes([64 + n]) * 16, 90 + n, []
        self.push = self.pushed.append


class Search(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        self.settings = {"standby_seconds": 5, "quick_lobby": "off", "ranked": True, "ranked_need_players": 2}
        mock.patch.object(lf, "match_settings", lambda: dict(self.settings)).start()
        mock.patch.object(lf, "set_map", lambda m: None).start()
        mock.patch.object(lanes, "ROUTER", None).start()
        timers = self.timers = []

        class T:
            def __init__(self, delay, fn, *a, **k):
                timers.append(fn)

            def start(self):
                pass
        mock.patch.object(lf.threading, "Timer", T).start()
        mock.patch.dict(bots._STATE, {"finished": False}).start()
        for d in (lf._RANKED_QUEUE, lf._RANKED_BAN, lf._QP, lf._standby_started, matchstate.MATCH.players, lf._MATCH_INFO, lf._match_mode):
            mock.patch.dict(d, clear=True).start()
        self.handler = lf.make_login_handler(None)
        self.a, self.b = FakeSession(1), FakeSession(2)

    def say(self, s, payload):
        return [bytes(m) for m in self.handler(s, Frame(0, payload))]

    def ranked(self, s):
        return self.say(s, b"\x41\x00\x01" + bytes([48]) + bytes.fromhex("01000000036e6165") + bytes(9))

    def fire(self):
        fns, self.timers[:] = list(self.timers), []
        for fn in fns:
            fn()

    def starts(self, s):
        return sum(bytes(m)[:1] == b"\x50" for m in s.pushed)

    def test_a_lone_searcher_is_not_started(self):
        self.assertEqual(self.ranked(self.a)[0][:3], b"\x4d\x01\x30")
        for _ in range(3):
            self.assertEqual(self.say(self.a, b"\x46"), [b"\x4d\x05" + struct.pack("<I", 1)])
            self.fire()
        self.assertEqual((self.starts(self.a), lf._standby_started), (0, {}))
        self.assertIn(self.a.launch_id, lf._RANKED_QUEUE)

    def test_two_start_together_and_once(self):
        self.ranked(self.a)
        self.say(self.a, b"\x46")
        self.assertEqual(self.ranked(self.b)[-1][:1], b"\x38")                         # the room
        for _ in range(4):
            self.fire()
        self.assertEqual([self.starts(s) for s in (self.a, self.b)], [1, 1])

    def test_other_modes_count_down_as_before(self):
        self.assertEqual(self.say(self.b, b"\x46")[0][:1], b"\x46")


if __name__ == "__main__":
    unittest.main()
