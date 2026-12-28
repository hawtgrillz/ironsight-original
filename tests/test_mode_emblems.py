# SPDX-License-Identifier: AGPL-3.0-only
"""The emblems and titles of the Mode tab's achievements reach the inventory (Dec 26): 28 of them were paid into Storage
and never seen again, since progression_data "custom" "earn" was older than those achievements."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress as pg  # noqa: E402

NOW = 1_798_300_000
PAID = {12012: 68, 14211: 70, 12138: 81, 14212: 86, 12102: 41002, 14215: 41004, 12020: 41022, 14132: 41024, 12106: 41042,
        14214: 41044, 12140: 41102, 14113: 41104, 12158: 41182, 14227: 41184, 12193: 41192, 14260: 41194, 12202: 41202,
        14269: 41204, 12241: 41207, 14296: 41209, 12222: 48102, 14287: 48104, 12223: 48107, 14288: 48109, 12191: 51707,
        14258: 51709, 12205: 8617, 14274: 8618}


class ModeEmblems(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(pg, "_match_settings", lambda: {"progression": {"accounts": "all"}})
        p.start()
        self.addCleanup(p.stop)

    def finish(self, st, cid):
        """The achievement, as record() leaves it: done, its reward in Storage."""
        st["challenges"]["done"].append(cid)
        pg._pay_challenge(st, pg.data()["_challenges"][cid], now=NOW)

    def test_each_one_is_kept_after_receive(self):
        for item, cid in PAID.items():
            with self.subTest(item=item, challenge=cid):
                self.assertIn(item, [pg.data()["goods"][str(g)]["item"] for g in pg.data()["_challenges"][cid]["reward"]])
                st = pg.new_state(NOW)
                self.assertNotIn(item, pg.owned_items(st))          # still earned, not free
                self.finish(st, cid)
                for e in list(st["storage"]):
                    self.assertTrue(pg.receive(st, e["suid"])["ok"])
                self.assertIn(item, pg.owned_items(st))

    def test_an_account_that_finished_before(self):
        """Done long ago, the reward received and gone from Storage: it is there as soon as the server runs this."""
        st = pg.new_state(NOW)
        st["challenges"]["done"] += list(PAID.values())
        st = json.loads(json.dumps(st))
        self.assertLessEqual(set(PAID), pg.owned_items(st))
        self.assertEqual(st["storage"], [])                         # nothing is paid a second time

    def test_nothing_else_became_free(self):
        self.assertFalse(set(pg.data()["_custom_starter"]) & pg.owned_items(pg.new_state(NOW)))

    def test_no_reward_of_a_challenge_is_taken_away(self):
        d = pg.data()
        for c in d["_challenges"].values():
            for g in c["reward"]:
                item = (d["goods"].get(str(g)) or {}).get("item")
                if item in d["_custom_starter"]:
                    self.assertIn(c["index"], d["_custom_earn"].get(item, ()), item)


if __name__ == "__main__":
    unittest.main()
