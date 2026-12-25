# SPDX-License-Identifier: AGPL-3.0-only
"""The real Ranked seasons' rewards (Dec 18): with "ranked_season_rewards" a season's end gives the chosen
season's tier dog tag and tier emblem and a title by the player's place (item_list.xml "Obtained as a reward for
Ranked Season N"). Off: the Season 0 dog tag, as before."""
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

DAY = 86400.0
START = calendar.timegm(time.strptime("2026-12-17", "%Y-%m-%d"))
PEOPLE = list(range(51, 63))           # 12 players


class SeasonSets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        self.settings = {"ranked": True, "ranked_season_rewards": {"tags": 9, "emblems": 9, "titles": 7}}
        for name, value in (("match_settings", lambda: dict(self.settings)),
                            ("RANK_SEASONS_PATH", os.path.join(self.tmp, "ranked_seasons.json")),
                            ("_push_aid", lambda aid, msgs: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.states = {a: {} for a in PEOPLE}

        def change(aid, op, args):
            return {"result": progress.season_reward(self.states[aid], args["season"], args["goods"])}
        self.addCleanup(setattr, lf, "progress_change", lf.progress_change)
        lf.progress_change = change
        for i in range(6):                                  # the first wins every match: the top of the board
            ratings.rate_match(f"m{i}", {1: PEOPLE[:6], 0: PEOPLE[6:]}, 1)

    def goods(self, aid):
        return sorted(e["goods"] for e in self.states[aid].get("storage", []))

    def test_tag_emblem_and_title(self):
        given = lf.end_ranked_seasons(START + 91 * DAY)
        self.assertEqual(len(given), len(PEOPLE))
        top = ratings.board(1)[0][1]
        tier = ratings.tier(float(ratings.board(1)[0][2]["rating"]))
        t = lf.RANK_TIER_ORDER.index(tier)
        self.assertEqual(self.goods(top), sorted([(8567 + t) * 10000 + 1, (12295 + t) * 10000 + 1,
                                                  143400001]))          # Ranked (Solo-7) First Place
        last = ratings.board(100)[-1][1]                                  # 12th: Top 50
        self.assertIn(143440001, self.goods(last))

    def test_every_set_item_is_a_known_goods(self):
        goods = progress.data()["goods"]
        for kind, sets in progress.RANKED_SEASON_SETS.items():
            for season, items in sets.items():
                self.assertEqual(len(items), 7 if kind == "titles" else 6, (kind, season))
                for item in items:
                    self.assertIn(str(item * 10000 + 1), goods)
                    st = {}
                    self.assertIsNotNone(progress.to_storage(st, item * 10000 + 1, progress.SOURCE_GIFT), item)

    def test_once_per_season(self):
        lf.end_ranked_seasons(START + 91 * DAY)
        n = len(self.states[PEOPLE[0]]["storage"])
        self.assertEqual(lf.end_ranked_seasons(START + 92 * DAY), [])
        self.assertEqual(len(self.states[PEOPLE[0]]["storage"]), n)

    def test_off_gives_the_season_0_tag(self):
        self.settings.pop("ranked_season_rewards")
        lf.end_ranked_seasons(START + 91 * DAY)
        for a in PEOPLE:
            self.assertEqual(len(self.goods(a)), 1)
            self.assertIn(self.goods(a)[0], lf.RANK_SEASON_GOODS.values())

    def test_a_set_without_titles(self):
        self.settings["ranked_season_rewards"] = {"tags": 4}
        lf.end_ranked_seasons(START + 91 * DAY)
        for a in PEOPLE:
            (g,) = self.goods(a)
            self.assertTrue(85420001 <= g <= 85470001)


if __name__ == "__main__":
    unittest.main()
