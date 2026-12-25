# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 17 (a player; hits taking
60-100 ms): a loadout block read the account's progress five times, each a
full JSON copy, and worked out its owned items twice. Read-only code now
shares one copy until the account's progress changes
(login_flow._progress_view, _owned_uids, _owned_items_of)."""

from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402

AID = 7


class View(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.store = progress.Store(os.path.join(tmp, "progress.json"))
        self.addCleanup(setattr, progress, "STORE", progress.STORE)
        progress.STORE = self.store
        st = self.store.get(AID)
        st["owned"] = [1, 2]
        self.store.put(AID, st)
        self.settings = {}
        ps = dict(progress.settings())
        ps["accounts"] = "all"
        ps["all_guns"] = False
        for target, attr, value in ((lf, "match_settings", lambda: dict(self.settings)),
                                    (progress, "settings", lambda ms=None: ps)):
            p = mock.patch.object(target, attr, value)
            p.start()
            self.addCleanup(p.stop)
        saved_remote = lf._KEEP.pop("progress_remote", None)
        self.addCleanup(lambda: saved_remote is not None and lf._KEEP.__setitem__("progress_remote", saved_remote))
        lf._PROG_VIEW.pop(AID, None)
        lf._OWNED_CACHE.pop(AID, None)

    def test_the_same_copy_until_progress_changes(self):
        a = lf._progress_view(AID)
        b = lf._progress_view(AID)
        self.assertIs(a, b)
        self.assertEqual(a["owned"], [1, 2])
        progress.update(AID, lambda st: st["owned"].append(3))
        c = lf._progress_view(AID)
        self.assertIsNot(c, a)
        self.assertEqual(c["owned"], [1, 2, 3])
        self.assertEqual(a["owned"], [1, 2])            # the old copy was never changed

    def test_owned_items_follow_a_purchase(self):
        pos = progress.data().get("positions", {})
        item = next(int(i) for i in pos)
        before = lf._owned_uids(AID)
        self.assertIs(lf._owned_uids(AID), before)       # the same copy: the kept answer
        progress.update(AID, lambda st: st["owned"].append(item))
        after = lf._owned_uids(AID)
        self.assertIn(lf._ITEM_UID_BASE + pos[str(item)], after - lf.locked_for(AID))

    def test_switch_off_copies_each_time(self):
        self.settings["progress_view_cache"] = False
        self.assertIsNot(lf._progress_view(AID), lf._progress_view(AID))

    def test_progression_off(self):
        with mock.patch.object(progress, "enabled", return_value=False):
            self.assertIsNone(lf._progress_view(AID))

    def test_owned_items_kept_per_copy(self):
        st = lf._progress_view(AID)
        calls = []
        real = progress.owned_items

        def counting(s):
            calls.append(1)
            return real(s)
        with mock.patch.object(progress, "owned_items", counting):
            a = lf._owned_items_of(st)
            b = lf._owned_items_of(st)
            self.assertIs(a, b)
            self.assertEqual(len(calls), 1)
            progress.update(AID, lambda s: s["owned"].append(4))
            lf._owned_items_of(lf._progress_view(AID))
            self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
