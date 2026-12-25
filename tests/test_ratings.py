# SPDX-License-Identifier: AGPL-3.0-only
"""Ranked ratings (ratings.py, login_flow _rate_finished_match, /rank, /top):
Elo with the official settings (elo_system_config.lua), once per match,
team modes with real players on both sides. Off unless match_settings
"ranked": true."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import ratings  # noqa: E402

A, B, C = 41, 42, 43


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)


class Elo(Base):
    def test_even_match(self):
        out = ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.assertEqual(out, {A: (1200.0, 1216.0), B: (1200.0, 1184.0)})
        self.assertEqual(ratings.rate_match("m1", {1: [A], 0: [B]}, 1), {})     # once per match
        self.assertEqual(ratings.get(A)["streak"], 1)
        self.assertEqual(ratings.get(B)["streak"], -1)

    def test_a_run_of_wins_moves_faster(self):
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        second = ratings.rate_match("m2", {1: [A], 0: [C]}, 1)[A]
        k = 32 * (1 + ratings.PLACEMENT_STREAK_K)        # 2-win run, still placement
        want = 1216.0 + k * (1 - ratings.expected(1216.0, 1200.0))
        self.assertAlmostEqual(second[1], round(want, 1), places=1)

    def test_draws_and_one_sided_matches_do_not_count(self):
        self.assertEqual(ratings.rate_match("m1", {1: [A], 0: [B]}, None), {})
        self.assertEqual(ratings.rate_match("m2", {1: [A, B], 0: []}, 1), {})
        self.assertEqual(ratings.get(A)["games"], 0)

    def test_tiers_and_board(self):
        # the game's own bands (game_config.lua: grades 500 apart, five tiers 100 apart, 5 the lowest)
        self.assertEqual([ratings.tier(r) for r in (0, 500, 1000, 1500, 2000, 2500)],
                         ["Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master"])
        self.assertEqual([ratings.tier_name(r) for r in (0, 499, 1200, 1184, 2499, 2600)],
                         ["Bronze 5", "Bronze 1", "Gold 3", "Gold 4", "Diamond 1", "Master"])
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1, {A: "Alpha", B: "Bravo"})
        self.assertEqual([(p, a) for p, a, _r in ratings.board()], [(1, A), (2, B)])
        self.assertEqual(ratings.place_of(B), (2, 2))
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))                  # kept on disk
        self.assertEqual(ratings.get(A)["rating"], 1216.0)


class P:
    def __init__(self, aid, team):
        self.account_id, self.launch_id, self.team = aid, bytes([aid]) * 16, team


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


class InTheServer(Base):
    settings = {"ranked": True}

    def setUp(self):
        super().setUp()
        self.s = {a: S(a) for a in (A, B)}
        self.players = {1: P(A, 1), 2: P(B, 0)}
        for name, value in (("_channel_sessions", lambda: list(self.s.values())),
                            ("match_settings", lambda: dict(self.settings)),
                            ("_team_scores", lambda mode: {1: 30, 0: 20})):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved_players = dict(lf.matchstate.MATCH.players)
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(),
                                 lf.matchstate.MATCH.players.update(saved_players)))
        lf.matchstate.MATCH.players.clear()
        lf.matchstate.MATCH.players.update(self.players)
        for p in self.players.values():
            self.addCleanup(lf._match_mode.pop, p.launch_id, None)
            lf._match_mode[p.launch_id] = 1                      # Team Deathmatch
            self.addCleanup(lf._round_clock.pop, p.launch_id, None)
            lf._round_clock[p.launch_id] = 0.0                   # playing this match
            self.addCleanup(lf._finished.discard, p.launch_id)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.update({A: "Alpha", B: "Bravo"})

    def chat(self, aid, text):
        p = b"\x2b\x00" + lf._chat_wstr(text) + b"\x00" + b"\x00"
        return lf.chat_command(self.s[aid], p, lambda s: lf._account_handle[s.account_id])

    def test_a_finished_match_is_rated_once(self):
        out = lf._rate_finished_match(self.players[1])
        self.assertEqual(out, {A: (1200.0, 1216.0), B: (1200.0, 1184.0)})
        self.assertEqual(lf._rate_finished_match(self.players[2]), {})
        self.assertIn("1200 -> 1216".encode("utf-16-le"), self.s[A].got[-1])
        self.assertEqual(ratings.get(A)["name"], "Alpha")

    def test_not_someone_left_over_from_an_earlier_match(self):
        """Oct 27, a player: stuck on an earlier match's highlight while the
        room played on, a report"""
        C = A + 50
        stale = P(C, 0)
        self.addCleanup(lf._finished.discard, stale.launch_id)
        lf._finished.add(stale.launch_id)                       # that match ended for them
        lf._round_clock[stale.launch_id] = 0.0
        self.addCleanup(lf._round_clock.pop, stale.launch_id, None)
        lf.matchstate.MATCH.players[3] = stale
        out = lf._rate_finished_match(self.players[1])
        self.assertEqual(set(out), {A, B})
        self.assertEqual(ratings.get(C)["games"], 0)

    def test_rated_when_everyone_finished_before_the_award(self):
        """Nov 24, a player: only one rated match in ~50 levels. The
        award runs 50 ms after FinishGame, when the whole match has finished;
        the teams taken at the 3b 0e still count them all."""
        saved = dict(lf._RATING_TEAMS)
        self.addCleanup(lambda: (lf._RATING_TEAMS.clear(), lf._RATING_TEAMS.update(saved)))
        lf._RATING_TEAMS.clear()
        lf._note_rating_teams(self.players[1])                  # the match's 3b 0e
        for p in self.players.values():
            lf._finished.add(p.launch_id)                       # then both FinishGames
        out = lf._rate_finished_match(self.players[1])
        self.assertEqual(out, {A: (1200.0, 1216.0), B: (1200.0, 1184.0)})

    def test_as_before_without_the_setting(self):
        self.settings = {"ranked": True, "rating_teams_at_end": False}
        saved = dict(lf._RATING_TEAMS)
        self.addCleanup(lambda: (lf._RATING_TEAMS.clear(), lf._RATING_TEAMS.update(saved)))
        lf._note_rating_teams(self.players[1])
        for p in self.players.values():
            lf._finished.add(p.launch_id)
        self.assertEqual(lf._rate_finished_match(self.players[1]), {})

    def test_ffa_is_not_rated(self):
        lf._match_mode[self.players[1].launch_id] = 2
        self.assertEqual(lf._rate_finished_match(self.players[1]), {})

    def test_rank_and_top_commands(self):
        self.settings = {"ranked": True, "ranked_commands": True}      # hidden by default (Oct 29)
        lf._rate_finished_match(self.players[1])
        (line,) = self.chat(B, "/rank")
        self.assertIn("Your rating: 1184 (Gold 4), #2 of 2".encode("utf-16-le"), line)
        top = self.chat(A, "/top")
        self.assertEqual(len(top), 2)
        self.assertIn("#1 Alpha 1216 (Gold 3)".encode("utf-16-le"), top[0])

    def test_the_ranked_match_is_rated_by_rounds(self):
        for p in self.players.values():
            lf._match_mode[p.launch_id] = 48                     # Ranked Match: Search and Destroy's rules
        saved = dict(lf.snd.S.get("score", {}))
        self.addCleanup(lambda: lf.snd.S.__setitem__("score", saved))
        lf.snd.S["score"] = {1: 2, 0: 4}                         # NAF won more rounds
        out = lf._rate_finished_match(self.players[1])
        self.assertEqual(out[B], (1200.0, 1216.0))
        self.assertEqual(out[A], (1200.0, 1184.0))

    def test_off_by_default(self):
        self.settings = {}
        self.assertEqual(lf._rate_finished_match(self.players[1]), {})
        out = self.chat(A, "/rank")
        self.assertNotIn("rating".encode("utf-16-le"), b"".join(out))


if __name__ == "__main__":
    unittest.main()
