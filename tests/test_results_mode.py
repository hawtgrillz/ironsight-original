# SPDX-License-Identifier: AGPL-3.0-only
"""FinishGameResult e1 carries the mode just played (Nov 5: the
results' Most Recent 10 Matches at 0 after Secure Point, labelled Search and
Destroy). The game files the u8 at the player's +0x35c and draws the
ViewRecord entries of that mode; ours always sent 5."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    def __init__(self, aid, launch):
        self.account_id, self.launch_id = aid, launch


class Match:
    def __init__(self, players):
        self.players = {p.launch_id: p for p in players}


class ResultsMode(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf.matchstate, "MATCH", lf.matchstate.MATCH)
        self.p = P(880001, b"\x08" * 16)
        lf.matchstate.MATCH = Match([self.p])
        self.addCleanup(lf._match_mode.pop, self.p.launch_id, None)
        self.addCleanup(lf._RESULT_MODE.pop, self.p.account_id, None)

    def test_the_match_played(self):
        lf._match_mode[self.p.launch_id] = 14                  # Secure Point
        self.assertEqual(lf._result_mode(self.p.account_id), 14)

    def test_after_leaving_the_last_awarded(self):
        lf.matchstate.MATCH = Match([])
        lf._RESULT_MODE[self.p.account_id] = 50
        self.assertEqual(lf._result_mode(self.p.account_id), 50)

    def test_unknown_and_switch(self):
        lf.matchstate.MATCH = Match([])
        self.assertEqual(lf._result_mode(self.p.account_id), lf.RECORDED_MODE)
        lf.matchstate.MATCH = Match([self.p])
        lf._match_mode[self.p.launch_id] = 1
        self.settings["results_real_mode"] = False
        self.assertEqual(lf._result_mode(self.p.account_id), lf.RECORDED_MODE)

    def test_in_the_message(self):
        lf._match_mode[self.p.launch_id] = 14
        saved = (lf._worker_results, lf._result_record, lf._bot_names)
        lf._worker_results = lambda aid: None
        lf._result_record = lambda aid, handle, reward=None: b"R"
        lf._bot_names = lambda: []
        try:
            self.settings["results_all_players"] = False
            msg = lf.finish_game_result_for(self.p.account_id, "Me")
        finally:
            lf._worker_results, lf._result_record, lf._bot_names = saved
        self.assertEqual(msg[:6], b"\xe1\x02\x00\x00\x00\x0e")


if __name__ == "__main__":
    unittest.main()
