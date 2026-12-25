# SPDX-License-Identifier: AGPL-3.0-only
"""Ranked Match (48) as the game's data has it (Dec 18): a solo queue ("ranked_solo_queue": a party
leader's Quick Match of partymax-1 modes takes nobody along) and real players only ("ranked_min_real": rated only
with that many real players a side). Both off by default."""
from pathlib import Path
import struct
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, matchstate, parties  # noqa: E402

A, B = 81, 82


def qm(*modes):
    return b"\x41\x00" + bytes([len(modes)]) + bytes(modes) + struct.pack("<I", 0)


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


class SoloQueue(unittest.TestCase):
    def setUp(self):
        parties.reset()
        self.addCleanup(parties.reset)
        self.s = {a: S(a) for a in (A, B)}
        self.settings = {"parties": True, "ranked_solo_queue": True}
        self.calls = []
        for p in (mock.patch.object(lf, "_channel_sessions", lambda: list(self.s.values())),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_worker_match_accounts", lambda: set()),
                  mock.patch.object(lf, "_worker_results_accounts", lambda: set()),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None),
                  mock.patch.object(lf, "quick_match_enter_room",
                                    lambda s, p: (self.calls.append(s.account_id), [])[1]),
                  mock.patch.dict(matchstate.MATCH.players, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lf._PARTY_QUEUE.pop, A, None)
        self.addCleanup(lf._PARTY_PULLED.pop, A, None)
        self.addCleanup(lf._KEEP.pop, "party_enter_users", None)
        parties.invite(A, B)
        parties.accept(B, A)

    def test_ranked_alone(self):
        lf.party_follow(self.s[A], qm(48), lambda s: [])
        self.assertEqual(self.calls, [])

    def test_a_party_mode_ticked_too_takes_them(self):
        lf.party_follow(self.s[A], qm(48, 1), lambda s: [])
        self.assertEqual(self.calls, [B])

    def test_off_as_before(self):
        self.settings["ranked_solo_queue"] = False
        lf.party_follow(self.s[A], qm(48), lambda s: [])
        self.assertEqual(self.calls, [B])


class RealPlayersOnly(unittest.TestCase):
    def setUp(self):
        self.me = SimpleNamespace(launch_id=b"R" * 16, account_id=1)
        self.settings = {"rated_modes": [48], "rating_teams_at_end": False, "ranked_min_real": 5}
        self.teams = {0: [1], 1: [2]}
        self.rated, self.lines = [], []
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "ranked_on", lambda: True),
                  mock.patch.object(lf, "_leaderboard_board", lambda mode: None),
                  mock.patch.object(lf, "_rating_teams", lambda player: (self.teams, {})),
                  mock.patch.object(lf, "_match_winner", lambda mode: 0),
                  mock.patch.object(lf, "_push_aid", lambda aid, msgs: self.lines.append(aid)),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None),
                  mock.patch.object(lf.ratings, "rate_match",
                                    lambda *a, **k: (self.rated.append(a), {})[1]),
                  mock.patch.dict(lf._match_mode, {self.me.launch_id: 48})):
            p.start()
            self.addCleanup(p.stop)

    def test_one_against_bots_is_not_rated(self):
        self.assertEqual(lf._rate_finished_match(self.me), {})
        self.assertEqual(self.rated, [])
        self.assertEqual(sorted(self.lines), [1, 2])          # told why

    def test_rating_lines_off(self):
        self.settings["rating_lines"] = False
        self.assertEqual(lf._rate_finished_match(self.me), {})
        self.assertEqual(self.lines, [])
        self.teams = {0: [1, 3, 5, 7, 9], 1: [2, 4, 6, 8, 10]}
        for on, told in ((False, []), (True, [1])):
            self.settings["rating_lines"] = on
            self.lines.clear()
            with (mock.patch.object(lf.ratings, "rate_match", lambda *a, **k: {1: (1200.0, 1215.0)}),
                  mock.patch.object(lf, "_ranked_panel_after", lambda aids: None)):
                self.assertEqual(lf._rate_finished_match(self.me), {1: (1200.0, 1215.0)})      # rated all the same
            self.assertEqual(self.lines, told)

    def test_five_a_side_is_rated(self):
        self.teams = {0: [1, 3, 5, 7, 9], 1: [2, 4, 6, 8, 10]}
        lf._rate_finished_match(self.me)
        self.assertEqual(len(self.rated), 1)

    def test_one_who_left_still_counts_as_a_player(self):
        self.teams = {0: [1, 3, 5, 7, 9], 1: [2, 4, 6, 8, 10]}
        with mock.patch.dict(lf._RANKED_LEFT, {}, clear=True), mock.patch.object(lf, "player_team", lambda p: 1):
            lf._ranked_left(SimpleNamespace(launch_id=b"L" * 16, account_id=10), 48)
            self.teams = {0: [1, 3, 5, 7, 9], 1: [2, 4, 6, 8]}
            lf._rate_finished_match(self.me)
        self.assertEqual(len(self.rated), 1)

    def test_off_as_before(self):
        self.settings.pop("ranked_min_real")
        lf._rate_finished_match(self.me)
        self.assertEqual(len(self.rated), 1)

    def test_only_the_ranked_match(self):
        self.assertEqual(lf._ranked_min_real(57), 0)
        self.assertEqual(lf._ranked_min_real(48), 5)


if __name__ == "__main__":
    unittest.main()
