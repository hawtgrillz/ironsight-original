# SPDX-License-Identifier: AGPL-3.0-only
"""The owner's early b1 03 waits OWNER_B1_EARLY_MS after the a1 (Nov 5: sent in the same instant as the a1, the owner's game
built the Observer twice and a player flew the copy once the first was gone).
Official: 17-114 ms after the a1, one d1 each."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    launch_id = b"\x01" * 16


class Match:
    def __init__(self, p):
        self.p = p

    def by_launch(self, launch):
        return self.p if launch == self.p.launch_id else None


class EarlyB1Later(unittest.TestCase):
    def setUp(self):
        self.sent, self.settings, self.timers = [], {}, []
        self.p = P()
        test = self

        class FakeTimer:
            def __init__(self, delay, fn):
                self.delay, self.fn, self.daemon = delay, fn, False
                test.timers.append(self)

            def start(self):
                pass

        for name, value in (("_push_tcp", lambda player, msgs: self.sent.append((player, list(msgs)))),
                            ("match_settings", lambda: dict(self.settings))):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.addCleanup(setattr, lf.threading, "Timer", threading.Timer)
        lf.threading.Timer = FakeTimer
        self.addCleanup(setattr, lf.matchstate, "MATCH", lf.matchstate.MATCH)
        lf.matchstate.MATCH = Match(self.p)

    def test_waits_then_goes(self):
        lf._owner_b1_early_later(self.p, [b"\xb1\x03x"])
        self.assertEqual(self.sent, [])                                    # not with the a1
        self.assertEqual(len(self.timers), 1)
        self.assertAlmostEqual(self.timers[0].delay, lf.OWNER_B1_EARLY_MS / 1000.0)
        self.assertTrue(17 <= lf.OWNER_B1_EARLY_MS <= 114)                 # the official range
        self.timers[0].fn()
        self.assertEqual(self.sent, [(self.p, [b"\xb1\x03x"])])

    def test_gone_player_gets_nothing(self):
        lf._owner_b1_early_later(self.p, [b"\xb1\x03x"])
        lf.matchstate.MATCH = Match(P.__new__(P))
        lf.matchstate.MATCH.p = object()
        self.timers[0].fn()
        self.assertEqual(self.sent, [])

    def test_nothing_to_send(self):
        lf._owner_b1_early_later(self.p, [])
        self.assertEqual((self.sent, self.timers), ([], []))

    def test_setting_zero_sends_at_once(self):
        self.settings["owner_b1_early_ms"] = 0
        lf._owner_b1_early_later(self.p, [b"\xb1\x03x"])
        self.assertEqual(self.sent, [(self.p, [b"\xb1\x03x"])])


if __name__ == "__main__":
    unittest.main()
