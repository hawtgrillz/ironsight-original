# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: ranked seasons from season 18 on (the game's rank_season.xml ended with 17) and their rewards
(rank_reward.xml: a dog tag by tier into Storage, once per season, for everyone who played a rated match in it)."""
from pathlib import Path
import calendar
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress, ratings  # noqa: E402

A, B = 41, 42
DAY = 86400.0
START = calendar.timegm(time.strptime("2026-12-17", "%Y-%m-%d"))


class Seasons(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        self.settings = {"ranked": True}
        for name, value in (("match_settings", lambda: dict(self.settings)),
                            ("RANK_SEASONS_PATH", os.path.join(self.tmp, "ranked_seasons.json")),
                            ("_push_aid", lambda aid, msgs: self.pushed.append((aid, msgs)))):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.pushed, self.calls, self.states = [], [], {A: {}, B: {}}

        def change(aid, op, args):
            self.calls.append((aid, op, dict(args)))
            return {"result": progress.season_reward(self.states[aid], args["season"], args["goods"])}
        self.addCleanup(setattr, lf, "progress_change", lf.progress_change)
        lf.progress_change = change

    def test_the_season_now(self):
        s = lf.ranked_season(START + 10 * DAY)
        self.assertEqual((s["index"], s["start"], s["end"]), (18, START, START + 90 * DAY))
        self.assertEqual(lf.ranked_season(START + 95 * DAY)["index"], 19)
        self.settings["ranked_season"] = {"index": 30, "start": "2027-01-01", "days": 30}
        self.assertEqual(lf.ranked_season(calendar.timegm(time.strptime("2027-02-15", "%Y-%m-%d")))["index"], 31)

    def test_rewards_once_at_the_end(self):
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.assertEqual(lf.end_ranked_seasons(START + 10 * DAY), [])            # season 18 still on
        given = lf.end_ranked_seasons(START + 91 * DAY)
        tier_a, tier_b = ratings.tier(1216.0), ratings.tier(1184.0)
        self.assertEqual(sorted(given), sorted([(18, A, lf.RANK_SEASON_GOODS[tier_a]),
                                                (18, B, lf.RANK_SEASON_GOODS[tier_b])]))
        self.assertEqual(len(self.states[A]["storage"]), 1)
        self.assertEqual(lf.end_ranked_seasons(START + 92 * DAY), [])            # once
        self.assertEqual(len(self.states[A]["storage"]), 1)
        self.assertEqual(sorted(a for a, _m in self.pushed), [A, B])            # each told once

    def test_off_without_ranked(self):
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.settings = {}
        self.assertEqual(lf.end_ranked_seasons(START + 91 * DAY), [])

    def test_the_reward_goods_go_into_storage(self):
        for goods in lf.RANK_SEASON_GOODS.values():
            st = {}
            self.assertTrue(progress.season_reward(st, 18, goods)["ok"], goods)
            self.assertFalse(progress.season_reward(st, 18, goods)["ok"])



class RankedDailies(unittest.TestCase):
    def test_the_six_contracts_of_the_original(self):
        ms = {"progression": {"accounts": "all", "daily": {f"daily_{c}": 1 for c in "abcdef"}}}
        saved = progress.settings
        self.addCleanup(setattr, progress, "settings", saved)
        progress.settings = lambda ms_=None: saved(ms)
        ids = progress.daily_ids("2026-12-17")
        cats = sorted(c["category"] for c in progress.data()["challenges"] if c["index"] in ids)
        self.assertEqual(cats, [f"daily_{c}" for c in "abcdef"])
        box = next(c for c in progress.data()["challenges"] if c["index"] == 80003)
        self.assertEqual(box["reward"], [96243001])                     # the Ranked Match Supply Box
        self.assertEqual(progress._matches(box, "match", {"mode": 48, "map": 1001, "won": False}), 1)

class AllModeDailies(unittest.TestCase):
    def setUp(self):
        self.saved = progress.settings
        self.addCleanup(setattr, progress, "settings", self.saved)

    def pool(self, all_modes):
        ms = {"progression": {"accounts": "all", "daily": {"daily_a": 16}, "daily_all_modes": all_modes}}
        progress.settings = lambda ms_=None: self.saved(ms)
        return set(progress.daily_ids("2026-12-17"))

    def test_takeover_and_gun_game_drawn_when_on(self):
        self.assertTrue({90004, 90126, 90115, 90121} <= self.pool(1))
        self.assertFalse({90004, 90126, 90115, 90121} & self.pool(0))

    def test_they_count(self):
        chal = {c["index"]: c for c in progress.data()["challenges"]}
        self.assertEqual(progress._matches(chal[90004], "match", {"mode": 23, "map": 1001, "won": True}), 1)
        self.assertEqual(progress._matches(chal[90121], "match", {"mode": 55, "map": 1001, "won": False}), 1)

    def test_pistol_match_is_secure_point(self):
        self.assertEqual(progress.MODE_KEYS[64], "dom")


if __name__ == "__main__":
    unittest.main()
