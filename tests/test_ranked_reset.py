# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 18, the owner's report: the
Ranked table cleared once by the match setting "ranked_reset" (login_flow.ranked_reset_check, ratings.reset_table).
Self-contained: its own ratings file, every patch restored in a cleanup."""
from pathlib import Path
import calendar
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress, ratings  # noqa: E402

A, B, C = 41, 42, 43
DAY = 86400.0
START = calendar.timegm(time.strptime("2026-12-17", "%Y-%m-%d"))


class RankedReset(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ranked_reset_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "ratings.json")
        ratings.use_path(self.path)
        self.addCleanup(ratings.use_path, None)
        self.settings = {"ranked": True}
        self.events, self.pushed, self.states = [], [], {A: {}, B: {}, C: {}}

        def change(aid, op, args):
            return {"result": progress.season_reward(self.states[aid], args["season"], args["goods"])}
        for target, value in (("match_settings", lambda: dict(self.settings)),
                              ("_log_event", lambda ev, **kw: self.events.append((ev, kw))),
                              ("RANK_SEASONS_PATH", os.path.join(self.tmp, "ranked_seasons.json")),
                              ("_push_aid", lambda aid, msgs: self.pushed.append(aid)),
                              ("progress_change", change),
                              ("WORKER_INDEX", 0)):
            p = mock.patch.object(lf, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(lf._KEEP, {})
        p.start()
        self.addCleanup(p.stop)
        lf._KEEP.pop("progress_remote", None)
        saved = lf.shared.remote()
        lf.shared.set_remote(None)
        self.addCleanup(lf.shared.set_remote, saved)
        p = mock.patch.dict(lf._SEASON_CHECKED, {}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        # the Ranked table rated by normal matches, the Duel board and a one-gun board
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, table="duel")
        ratings.rate_match("s1", {1: [A], 0: [C]}, 1, table="mode61")
        self.duel = ratings.get(A, "duel")
        self.sniper = ratings.get(C, "mode61")

    def resets(self):
        return [kw for ev, kw in self.events if ev == "ranked_reset"]

    def test_nothing_without_the_setting(self):
        self.assertIsNone(lf.ranked_reset_check())
        self.assertEqual(ratings.get(A)["games"], 1)

    def test_once_and_only_the_ranked_table(self):
        self.settings["ranked_reset"] = "2026-12-18"
        self.assertEqual(lf.ranked_reset_check(), 2)
        self.assertEqual(ratings.board(10), [])
        self.assertEqual(ratings.get(A), {"rating": ratings.START, "games": 0, "wins": 0, "streak": 0,
                                          "peak": ratings.START})
        self.assertEqual(ratings.get(A, "duel"), self.duel)               # Duel's board stays
        self.assertEqual(ratings.get(C, "mode61"), self.sniper)           # the one-gun boards stay
        self.assertEqual(self.resets(), [{"stamp": "2026-12-18", "table": "players", "cleared": 2}])
        self.assertIsNone(lf.ranked_reset_check())                        # once
        self.assertEqual(len(self.resets()), 1)
        ratings.rate_match("m2", {1: [B], 0: [C]}, 1)                     # a Ranked match after it counts
        self.assertEqual([a for _p, a, _r in ratings.board(10)], [B, C])

    def test_a_restart_doesnt_clear_again(self):
        self.settings["ranked_reset"] = "2026-12-18"
        lf.ranked_reset_check()
        ratings.rate_match("m2", {1: [B], 0: [C]}, 1)
        ratings.use_path(self.path)                    # a restart: the file read afresh
        self.assertIsNone(lf.ranked_reset_check())
        self.assertEqual(ratings.get(B)["games"], 1)
        self.assertEqual(len(self.resets()), 1)
        self.settings["ranked_reset"] = "2027-03-17"   # a new stamp clears once more
        self.assertEqual(lf.ranked_reset_check(), 2)

    def test_never_on_a_worker_or_a_regional_server(self):
        self.settings["ranked_reset"] = "2026-12-18"
        with mock.patch.object(lf, "WORKER_INDEX", 2):
            self.assertIsNone(lf.ranked_reset_check())
        with mock.patch.dict(lf._KEEP, {"progress_remote": object()}):
            self.assertIsNone(lf.ranked_reset_check())
        lf.shared.set_remote(lambda *a, **k: None)     # a regional server: its shared calls go to the main one
        try:
            self.assertIsNone(lf.ranked_reset_check())
        finally:
            lf.shared.set_remote(None)
        self.assertEqual(ratings.get(A)["games"], 1)
        self.assertEqual(self.resets(), [])
        self.assertEqual(lf.ranked_reset_check(), 2)   # the main process itself

    def test_with_the_season_check(self):
        self.settings["ranked_reset"] = "2026-12-18"
        lf._season_check_soon()
        self.assertEqual(len(self.resets()), 1)
        self.assertEqual(ratings.board(10), [])

    def test_season_rewards_with_an_empty_table(self):
        self.settings["ranked_reset"] = "2026-12-18"
        lf.ranked_reset_check()
        self.assertEqual(lf.end_ranked_seasons(START + 91 * DAY), [])      # nobody rated: nothing, no error
        self.assertEqual([kw["season"] for ev, kw in self.events if ev == "ranked_season_end"], [18])
        self.assertEqual(lf.end_ranked_seasons(START + 92 * DAY), [])      # and season 18 is done

    def test_season_rewards_go_to_those_rated_after_it(self):
        self.settings["ranked_reset"] = "2026-12-18"
        lf.ranked_reset_check()
        ratings.rate_match("m2", {1: [B], 0: [C]}, 1)                      # a Ranked match after the reset
        given = lf.end_ranked_seasons(START + 91 * DAY)
        self.assertEqual(sorted(a for _s, a, _g in given), [B, C])        # A's normal-match rating went


if __name__ == "__main__":
    unittest.main()
