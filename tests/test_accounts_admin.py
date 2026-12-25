# SPDX-License-Identifier: AGPL-3.0-only
"""Admin tools for accounts (Oct 22): list them, reset a forgotten password."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev.store import AccountError, AccountStore  # noqa: E402


class Admin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AccountStore(os.path.join(self.tmp.name, "a.sqlite3"))
        self.store.register("alice", "first-pass", "Alice1")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_list_has_no_passwords(self):
        rows = self.store.list_accounts()
        self.assertEqual([(r["username"], r["handle"]) for r in rows], [("alice", "Alice1")])
        self.assertEqual(set(rows[0]), {"id", "username", "handle", "created_at"})

    def test_reset_replaces_the_password_and_ends_sessions(self):
        acct = self.store.login("alice", "first-pass")
        cred = self.store.issue_credential(acct.account_id)
        self.store.reset_password("ALICE", "second-pass")          # names ignore case
        self.assertIsNone(self.store.login("alice", "first-pass"))
        self.assertIsNotNone(self.store.login("alice", "second-pass"))
        self.assertIsNone(self.store.lookup_launch(cred.launch_id))

    def test_unknown_or_short(self):
        with self.assertRaises(AccountError):
            self.store.reset_password("nobody", "whatever1")
        with self.assertRaises(AccountError):
            self.store.reset_password("alice", "123")


    def test_sessions_last_a_day(self):
        import time
        acct = self.store.login("alice", "first-pass")
        cred = self.store.issue_credential(acct.account_id)
        self.assertGreaterEqual(cred.expires_at - time.time(), 23.9 * 3600)

if __name__ == "__main__":
    unittest.main()
