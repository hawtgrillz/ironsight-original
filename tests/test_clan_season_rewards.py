# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 18: rank_reward.xml is the Clan Match season table, 1,000-point ranges on the clan's
points (1-999 Bronze ... 5,000+ Legend); the 500-point grades are how a grade is shown. Match setting
"clan_season_rewards" (off): at a season's end the members of each clan that battled in it get that tag, once."""
from pathlib import Path
import calendar
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402

DAY = 86400.0
START = calendar.timegm(time.strptime("2026-12-17", "%Y-%m-%d"))
A, B, C = 51, 52, 53


class Ranges(unittest.TestCase):
    def test_rank_rewards_own_ranges(self):
        g = lf.clan_season_goods
        self.assertIsNone(g(0))
        self.assertEqual([g(p) for p in (1, 999, 1000, 1999, 2000, 3999, 4000, 4999, 5000, 99999)],
                         [85090001, 85090001, 85100001, 85100001, 85110001, 85120001, 85130001, 85130001, 85140001,
                          85140001])
        # not the 500-point grades: 600 is Silver on the Clan screen and Bronze in rank_reward.xml
        self.assertEqual(lf.clans.clan_grade(600), "Silver")
        self.assertEqual(g(600), lf.RANK_SEASON_GOODS["Bronze"])

    def test_who_battled_in_the_season(self):
        rows = [{"points": 1200, "last_battle": START + DAY, "members": {str(A): {}, str(B): {}}},
                {"points": 300, "last_battle": START - DAY, "members": {str(C): {}}},          # the season before
                {"points": 0, "last_battle": START + DAY, "members": {"54": {}}}]               # 0: no range
        self.assertEqual(lf.clan_season_awards(rows, START, START + 90 * DAY), [(A, 85100001), (B, 85100001)])

    def test_once_a_season_apart_from_the_ranked_one(self):
        st = {}
        self.assertTrue(progress.season_reward(st, 18, 85090001)["ok"])                  # Ranked
        self.assertTrue(progress.season_reward(st, 18, 85100001, kind="clan")["ok"])     # Clan Match
        self.assertFalse(progress.season_reward(st, 18, 85100001, kind="clan")["ok"])
        self.assertEqual(len(st["storage"]), 2)


class SeasonEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.settings = {"clan_season_rewards": True}
        self.states, self.pushed = {A: {}, B: {}, C: {}}, []
        self.rows = {"9001": {"points": 2100, "last_battle": START + 5 * DAY, "members": {str(A): {}, str(B): {}}}}

        def change(aid, op, args):
            return {"result": progress.season_reward(self.states[aid], args["season"], args["goods"],
                                                     kind=args.get("kind", ""))}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "RANK_SEASONS_PATH", os.path.join(self.tmp, "ranked_seasons.json")),
                  mock.patch.object(lf, "_push_aid", lambda aid, msgs: self.pushed.append(aid)),
                  mock.patch.object(lf, "progress_change", change),
                  mock.patch.object(lf.clans, "_doc", lambda path=None: {"clans": self.rows})):
            p.start()
            self.addCleanup(p.stop)

    def test_the_seasons_end(self):
        self.assertEqual(lf.end_clan_seasons(START + 10 * DAY), [])                     # still on
        self.assertEqual(sorted(lf.end_clan_seasons(START + 91 * DAY)), [(18, A, 85110001), (18, B, 85110001)])
        self.assertEqual(lf.end_clan_seasons(START + 92 * DAY), [])                     # once
        self.assertEqual(len(self.states[A]["storage"]), 1)
        self.assertEqual(sorted(self.pushed), [A, B])

    def test_off(self):
        self.settings = {}
        self.assertEqual(lf.end_clan_seasons(START + 91 * DAY), [])


if __name__ == "__main__":
    unittest.main()
