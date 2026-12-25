# SPDX-License-Identifier: AGPL-3.0-only
"""Results for a game that doesn't ask (Oct 26: a group
recording their matches sat on the end screen after every match): the
FinishGameResult e1 goes to them on their lobby link a few seconds after the
51 unless they asked for it themselves."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf, matchstate  # noqa: E402


class Chan:
    lane = "channel"

    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = bytes([aid]) * 16
        self.got = []
        self.push = self.got.append


class ResultsPush(unittest.TestCase):
    def setUp(self):
        self.saved = (lf.RESULTS_UNASKED_SECONDS, lf.match_settings, lf.finish_game_result_for)
        lf.RESULTS_UNASKED_SECONDS = 0.05
        lf.match_settings = lambda: {}
        lf.finish_game_result_for = lambda aid, handle: b"\xe1" + bytes([aid])
        self.chan = Chan(69)
        lf._live_sessions[id(self.chan)] = self.chan
        lf._results_asked.pop(69, None)
        self.player = matchstate.Player(self.chan.launch_id, 69, "player-b8521b", 0x4000, 0, None)

    def tearDown(self):
        lf.RESULTS_UNASKED_SECONDS, lf.match_settings, lf.finish_game_result_for = self.saved
        lf._live_sessions.pop(id(self.chan), None)
        lf._results_asked.pop(69, None)

    def test_pushed_when_not_asked(self):
        lf.results_after_finish(self.player)
        time.sleep(0.2)
        self.assertEqual(self.chan.got, [b"\xe1\x45"])

    def test_not_when_asked(self):
        lf.results_after_finish(self.player)
        lf._results_asked[69] = time.monotonic()      # the game's own e1
        time.sleep(0.2)
        self.assertEqual(self.chan.got, [])

    def test_setting_off(self):
        lf.match_settings = lambda: {"push_results": False}
        lf.results_after_finish(self.player)
        time.sleep(0.2)
        self.assertEqual(self.chan.got, [])


if __name__ == "__main__":
    unittest.main()
