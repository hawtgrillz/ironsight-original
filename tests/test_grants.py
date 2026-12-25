# SPDX-License-Identifier: AGPL-3.0-only
"""Grants (Oct 26): chips and
GP given by hand in grants.json, paid once, on the server's own store."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402


class Grants(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "progress.json")
        self.store = pg.Store(self.path)
        self.store.get(1)["chips"] = 48
        self.store.get(2)["chips"] = 5
        self.store._load()["season"] = pg.FRESH_START     # as on the server: no fresh start here
        self.store.save()
        grants = os.path.join(self.tmp, "grants.json")
        with open(grants, "w") as fh:
            json.dump({"grants": [{"id": "a", "account": 1, "chips": 1000000},
                                  {"id": "b", "account": 1, "gp": 500}]}, fh)
        for name, value in (("STATE_PATH", self.path), ("GRANTS_PATH", grants)):
            self.addCleanup(setattr, pg, name, getattr(pg, name))
            setattr(pg, name, value)
        pg._GRANTS.update(mtime=None, rows=[])
        self.addCleanup(pg._GRANTS.update, mtime=None, rows=[])

    def test_paid_once_on_read(self):
        st = pg.peek(1, self.store)
        self.assertEqual(st["chips"], 1000048)
        self.assertEqual(sorted(st["grants"]), ["a", "b"])
        self.assertEqual(pg.peek(1, self.store)["chips"], 1000048)
        again = pg.Store(self.path)                      # saved, not paid again
        self.assertEqual(pg.peek(1, again)["chips"], 1000048)

    def test_paid_with_a_change(self):
        pg.update(1, lambda st: st.update(chips=st["chips"] - 8), self.store)
        self.assertEqual(pg.peek(1, self.store)["chips"], 1000040)

    def test_other_accounts_untouched(self):
        st = pg.peek(2, self.store)
        self.assertEqual(st["chips"], 5)
        self.assertNotIn("grants", st)

    def test_not_on_another_store(self):
        other = pg.Store(os.path.join(self.tmp, "copy.json"))
        other.get(1)["chips"] = 48
        self.assertEqual(pg.peek(1, other)["chips"], 48)

    def test_xp_levels_up_and_files_level_rewards(self):
        grants = pg.GRANTS_PATH
        with open(grants, "w") as fh:
            json.dump({"grants": [{"id": "x", "account": 2, "xp": 50000, "gp": 10}]}, fh)
        pg._GRANTS.update(mtime=None, rows=[])
        base = self.store.get(2)
        xp0, gp0 = int(base.get("xp", 0)), int(base.get("gp", 0))
        st = pg.peek(2, self.store)
        self.assertEqual(st["xp"], xp0 + 50000)
        self.assertEqual(st["gp"], gp0 + 10)
        self.assertGreater(int(st.get("paid_level", 1)), 1)
        self.assertEqual(st["grants"], ["x"])
        self.assertEqual(pg.peek(2, self.store)["xp"], xp0 + 50000)     # once

    def test_the_shipped_grant(self):
        path = os.path.join(os.path.dirname(pg.__file__), "grants.json")
        if not os.path.isfile(path):
            self.skipTest("our own servers' file: not in the public copy")
        with open(path) as fh:
            rows = json.load(fh)["grants"]
        self.assertEqual(len({g["id"] for g in rows}), len(rows))
        self.assertTrue(all(isinstance(g["account"], int) for g in rows))


if __name__ == "__main__":
    unittest.main()
