# SPDX-License-Identifier: AGPL-3.0-only
"""Bots go back to idle on the podium (Nov 15).

A report. Official, 43 match ends: each other
player's ChangeSubAction f3 <entity> 48 00 (idle) within ~1.2 s of the
FinishGame. Bots have no game to send it, and their states stop at the
FinishGame, so the server sends it for them ("podium_idle").
"""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots


class NowTimer:
    def __init__(self, delay, fn):
        self.delay, self.fn = delay, fn
        self.daemon = False

    def start(self):
        self.fn()


class PodiumIdle(unittest.TestCase):
    def setUp(self):
        self.player = matchstate.Player(b"P" * 16, 77, "p", matchstate.FIRST_ENTITY, 0)
        self.pushed = []
        self.saved_bots = dict(bots._STATE.get("bots", {}))
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update({0x2101: {"team": 0}, 0x2102: {"team": 1}})

    def tearDown(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved_bots)

    def run_finish(self, settings=None):
        real = login_flow.match_settings

        def ms():
            s = dict(real())
            s.update(settings or {})
            s["push_results"] = False
            return s
        with mock.patch.object(login_flow, "match_settings", ms), \
                mock.patch.object(login_flow.threading, "Timer", NowTimer), \
                mock.patch.object(login_flow, "WORKER_INDEX", 0), \
                mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: self.pushed.extend(msgs)):
            login_flow.results_after_finish(self.player)

    def test_every_bot_goes_idle_after_the_finish(self):
        self.run_finish()
        self.assertEqual(sorted(self.pushed), sorted(b"\xf3" + struct.pack("<IBB", e, 0x48, 0)
                                                     for e in (0x2101, 0x2102)))

    def test_setting_off(self):
        self.run_finish({"podium_idle": False})
        self.assertEqual(self.pushed, [])

    def test_no_bots_nothing_sent(self):
        bots._STATE["bots"].clear()
        self.run_finish()
        self.assertEqual(self.pushed, [])


if __name__ == "__main__":
    unittest.main()
