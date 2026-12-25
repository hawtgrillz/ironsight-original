# SPDX-License-Identifier: AGPL-3.0-only
"""Play time rewards (Oct 28, the owner): the steps
of the game's playtime_reward.xml, filed in Storage under its own labels
("Time spent in game (daily / weekly / monthly)", sources 17-19), with at
most 2 hours a day counted, as the game's tip says."""
from pathlib import Path
import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402

D = pg.data()


def at(y, m, d, h=12):
    return dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc).timestamp()


class Playtime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        saved = pg.settings
        self.over = {}
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], **self.over)
        self.addCleanup(setattr, pg, "settings", saved)
        self.st = self.store.get(7)
        self.wed = at(2026, 10, 28)              # a Wednesday

    def paid(self, out):
        return [(r["period"], r["minutes"]) for r in out]

    def test_the_daily_steps(self):
        out = pg.add_playtime(self.st, 20 * 60, now=self.wed)
        self.assertEqual(out, [])
        out = pg.add_playtime(self.st, 15 * 60, now=self.wed + 1200)
        self.assertEqual(self.paid(out), [("day", 30)])
        e = next(x for x in self.st["storage"] if x["suid"] == out[0]["suid"])
        self.assertEqual(e["source"], 17)                                   # "Time spent in game (daily)"
        self.assertEqual(D["_gp_by_goods"].get(e["goods"]), 1000)            # 1,000 GP
        out = pg.add_playtime(self.st, 60 * 60, now=self.wed + 4000)
        self.assertEqual(self.paid(out), [("day", 60), ("day", 90)])
        self.assertEqual(pg.add_playtime(self.st, 10, now=self.wed + 8000), [])   # paid once

    def test_two_hours_a_day_count(self):
        out = pg.add_playtime(self.st, 4 * 3600, now=self.wed)
        self.assertEqual(self.paid(out), [("day", 30), ("day", 60), ("day", 90), ("day", 120)])
        self.assertEqual(self.st["playtime"]["day_s"], 7200)
        self.assertEqual(self.st["playtime"]["week_s"], 7200)                # the week gets 2 h too
        self.assertEqual(pg.add_playtime(self.st, 3600, now=self.wed + 60), [])
        # the next day starts over; the week goes on: 3 h in it reached
        out = pg.add_playtime(self.st, 3600, now=self.wed + 86400)
        self.assertEqual(self.paid(out), [("day", 30), ("day", 60), ("week", 180)])
        e = [x for x in self.st["storage"] if x["source"] == 18]
        self.assertEqual(len(e), 1)                                          # "(weekly)"

    def test_a_new_week_and_month(self):
        pt = pg.playtime_state(self.st, now=self.wed)
        pt["week_s"], pt["month_s"] = 400 * 60, 590 * 60
        pt["week_paid"] = [180, 240, 300, 360]
        out = pg.add_playtime(self.st, 30 * 60, now=self.wed)
        self.assertEqual(self.paid(out), [("day", 30), ("week", 420), ("month", 600)])
        self.assertTrue(any(x["source"] == 19 for x in self.st["storage"]))   # "(monthly)"
        out = pg.add_playtime(self.st, 30 * 60, now=at(2026, 11, 2))         # Monday, November
        self.assertEqual(self.paid(out), [("day", 30)])
        self.assertEqual(self.st["playtime"]["week_s"], 30 * 60)
        self.assertEqual(self.st["playtime"]["month"], "2026-11")

    def test_a_full_storage_keeps_it_for_the_next_match(self):
        self.st["storage"] = [{"suid": i, "goods": 90013010, "source": 1, "t": 0} for i in range(pg.STORAGE_MAX)]
        self.assertEqual(pg.add_playtime(self.st, 1800, now=self.wed), [])
        self.st["storage"] = []
        self.assertEqual(self.paid(pg.add_playtime(self.st, 60, now=self.wed + 10)), [("day", 30)])

    def test_25_hours_a_box_and_gp(self):
        """Nov 20, the owner's pick (a player): the month's 25 h step gives a
        Costume Box and 15,000 GP, each once."""
        pt = pg.playtime_state(self.st, now=self.wed)
        pt["month_s"], pt["month_paid"] = 1490 * 60, [600, 900, 1200]
        pt["week_paid"] = [180, 240, 300, 360, 420]
        pt["day_paid"] = [30, 60, 90, 120]
        out = pg.add_playtime(self.st, 20 * 60, now=self.wed)
        self.assertEqual(self.paid(out), [("month", 1500), ("month", 1500)])
        goods = [x["goods"] for x in self.st["storage"]]
        self.assertIn(95333001, goods)
        self.assertIn(15000, [D["_gp_by_goods"].get(g) for g in goods])
        self.assertEqual(self.st["playtime"]["month_paid"][-2:], [1500, "1500#1"])
        self.assertEqual(pg.add_playtime(self.st, 60, now=self.wed + 30), [])      # paid once

    def test_switched_off(self):
        self.over["playtime_rewards"] = 0
        self.assertEqual(pg.add_playtime(self.st, 3600, now=self.wed), [])
        self.assertNotIn("playtime", self.st)

    def test_every_reward_is_a_goods_storage_takes(self):
        for period, steps in pg.DEFAULTS["playtime_steps"].items():
            for minutes, kind, value in steps:
                goods = pg._playtime_goods(kind, value)
                self.assertTrue(goods and pg._storable(goods), (period, minutes, kind, value))

    def test_what_the_player_is_told(self):
        out = pg.add_playtime(self.st, 3600, now=self.wed)
        lines = pg.playtime_lines(out)
        self.assertEqual(lines[0], "Play time: 30 minutes today. Your reward (1,000 GP) is in Storage.")
        self.assertEqual(lines[1], "Play time: 1 hour today. Your reward (1,500 GP) is in Storage.")
        out = pg.add_playtime(self.st, 1800, now=self.wed + 10)
        self.assertIn("(30% GP Boost)", pg.playtime_lines(out)[0])

    def test_a_finished_match_counts(self):
        st = self.store.get(8)
        r = pg.apply_match(st, {"mode": 1, "score": 500, "won": True, "seconds": 1900, "events": []})
        self.assertEqual(self.paid(r["playtime"]), [("day", 30)])
        self.assertTrue(any(e["source"] == 17 for e in r["storage"]))


if __name__ == "__main__":
    unittest.main()
