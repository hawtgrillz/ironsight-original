# SPDX-License-Identifier: AGPL-3.0-only
"""A friends list's clan names in one call (Nov 19, Europe's lobby: the
friends step took 2.2-2.4 s, one clan_of request to the main server per friend):
login_flow._friend_tags asks clans.tags_of once for the whole list, and
falls back to one clan_of each when the main server doesn't know tags_of."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

A, B, C = 71, 72, 73


class FriendTags(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lf.clans.use_path(os.path.join(tmp.name, "clans.json"))
        self.addCleanup(lf.clans.use_path, None)       # back to data/clans.json (as test_clans)
        p = mock.patch.object(lf, "clans_on", return_value=True)
        p.start()
        self.addCleanup(p.stop)
        lf.clans.create(A, "Alpha", "Wolves")
        lf.clans.create(C, "Charlie", "Ravens")

    def test_one_call_for_the_whole_list(self):
        calls = []
        real = lf.clans.tags_of

        def counted(aids):
            calls.append(list(aids))
            return real(aids)
        with mock.patch.object(lf.clans, "tags_of", side_effect=counted), \
                mock.patch.object(lf.clans, "clan_of", side_effect=AssertionError("one call per friend")):
            tag = lf._friend_tags([A, B, C, A])
            self.assertEqual([tag(x) for x in (A, B, C)], ["Wolves", "", "Ravens"])
        self.assertEqual(calls, [[A, B, C]])

    def test_same_names_as_one_by_one(self):
        tag = lf._friend_tags([A, B, C])
        self.assertEqual([tag(x) for x in (A, B, C)], [lf._clan_tag_safe(x) for x in (A, B, C)])

    def test_a_main_server_without_it_gets_the_old_calls(self):
        with mock.patch.object(lf.clans, "tags_of", side_effect=ValueError("not a shared call")):
            tag = lf._friend_tags([A, B])
        self.assertEqual([tag(A), tag(B)], ["Wolves", ""])

    def test_no_main_server_no_names_and_no_waits(self):
        with mock.patch.object(lf.clans, "tags_of", side_effect=lf.shared.Unreachable("down")), \
                mock.patch.object(lf.clans, "clan_of", side_effect=AssertionError("no per-friend wait")):
            tag = lf._friend_tags([A, B])
            self.assertEqual([tag(A), tag(B)], ["", ""])

    def test_off(self):
        with mock.patch.object(lf, "match_settings", return_value={"friend_tags_batch": False}), \
                mock.patch.object(lf.clans, "tags_of", side_effect=AssertionError("batch is off")):
            tag = lf._friend_tags([A])
            self.assertEqual(tag(A), "Wolves")

    def test_allowed_as_a_cached_read(self):
        self.assertIn("tags_of", lf.shared.ALLOWED["clans"])
        self.assertIn("tags_of", lf.shared.READS["clans"])


if __name__ == "__main__":
    unittest.main()
