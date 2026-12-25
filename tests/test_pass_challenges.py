# SPDX-License-Identifier: AGPL-3.0-only
"""The Battle Pass challenges of seasons 1-3 (Dec 18): challenge_info.xml's 182 "operation_pass"
challenges are in progression_data (tools/patch_pass_challenges.py); with progression "pass_challenges" on (the
original copy) a season's challenges count while its pass is the player's pass, and pay their GP / chips."""
import datetime as dt
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402

A_STEP_A_DAY, SEASON2_SAME = 30001, 30063        # assist 45: 210 GP (season 1 / season 2)


def day(offset=0):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=offset)).strftime("%Y-%m-%d")


class PassChallenges(unittest.TestCase):
    def setUp(self):
        self.store = pg.Store(os.path.join(tempfile.mkdtemp(), "progress.json"))
        self.st = self.store.get(5)

    def with_settings(self, **extra):
        real = pg.settings
        return mock.patch.object(pg, "settings", lambda ms=None: dict(real(ms), **extra))

    def original(self, start):
        return self.with_settings(pass_challenges=1, pass_order="game", pass_rotate_days=90, pass_pick=0,
                                  pass_start=start)

    def test_in_the_data(self):
        chal = pg.data()["_challenges"]
        mine = [c for c in chal.values() if c["category"] == "operation_pass"]
        self.assertEqual(len(mine), 182)
        self.assertEqual(sorted({c["season"] for c in mine}), [1, 2, 3])
        self.assertEqual(pg.data()["goods"]["90013271"]["amount"], 210)

    def test_main_serves_none(self):
        with self.with_settings(pass_challenges=0):
            self.assertFalse([c for c in pg.active_challenges(self.st) if c >= 30001 and c < 30200])

    def test_season_follows_the_pass(self):
        with self.original(day(-1)):                    # pass 1 began yesterday
            act = pg.active_challenges(self.st)
            self.assertIn(A_STEP_A_DAY, act)
            self.assertNotIn(SEASON2_SAME, act)
            self.assertEqual(len([c for c in act if 30001 <= c < 30200]), 60)
        with self.original(day(-91)):                   # pass 2 now
            act = pg.active_challenges(self.st)
            self.assertIn(SEASON2_SAME, act)
            self.assertNotIn(A_STEP_A_DAY, act)

    def test_counts_and_pays(self):
        with self.original(day(-1)):
            for _ in range(44):
                pg.record(self.st, "assist", {})
            self.assertNotIn(A_STEP_A_DAY, self.st["challenges"]["done"])
            moved = pg.record(self.st, "assist", {})
            self.assertIn(A_STEP_A_DAY, self.st["challenges"]["done"])
            self.assertTrue(any(k == "challenge" and c == A_STEP_A_DAY and done for k, c, _n, _t, done, _r in moved))
            self.assertIn(90013271, [e["goods"] for e in self.st["storage"]])
            self.assertNotIn(A_STEP_A_DAY, pg.active_challenges(self.st))      # once


if __name__ == "__main__":
    unittest.main()
