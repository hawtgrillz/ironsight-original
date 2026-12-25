# SPDX-License-Identifier: AGPL-3.0-only
"""A join on a regional server asks the main server for the player's progress and
Discord link first, before any lock (login_flow._join_prefetch; Dec 16:
those requests ran with the bots' lock held and the match stood still)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import login_flow as lf  # noqa: E402


class Prefetch(unittest.TestCase):
    def setUp(self):
        saved = (lf._KEEP.get("progress_remote"), lf.progress_state, lf.test_items_account)
        self.addCleanup(lambda: (lf._KEEP.__setitem__("progress_remote", saved[0]),
                                 setattr(lf, "progress_state", saved[1]),
                                 setattr(lf, "test_items_account", saved[2])))
        self.calls = []
        lf.progress_state = lambda aid, **kw: self.calls.append(("progress", aid, lf.bots._STATE["lock"]._is_owned()))
        lf.test_items_account = lambda aid: self.calls.append(("test_items", aid, lf.bots._STATE["lock"]._is_owned()))

    def test_regional_server_asks_first_without_the_lock(self):
        lf._KEEP["progress_remote"] = object()
        lf._join_prefetch(4242)
        self.assertEqual(self.calls, [("progress", 4242, False), ("test_items", 4242, False)])

    def test_main_server_asks_nothing(self):
        lf._KEEP["progress_remote"] = None
        lf._join_prefetch(4242)
        self.assertEqual(self.calls, [])

    def test_a_failure_does_not_stop_the_join(self):
        lf._KEEP["progress_remote"] = object()

        def boom(aid, **kw):
            raise OSError("down")
        lf.progress_state = boom
        lf._join_prefetch(4242)
        self.assertEqual([c[0] for c in self.calls], ["test_items"])


if __name__ == "__main__":
    unittest.main()
