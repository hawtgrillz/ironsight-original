# SPDX-License-Identifier: AGPL-3.0-only
"""Oct 31 (a player): a ghost red dot on Storage after buying. The purchase
receipt is filed in Storage as new and taken out 4 s later; with nothing else
in Storage the server now also sends the whole (empty) list, which clears the
game's own copy (as after Receive All)."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 7

    def __init__(self):
        self.got = []

    def push(self, m):
        self.got.append(m)


class ReceiptRedDot(unittest.TestCase):
    def run_receipt(self, state):
        s = S()
        with mock.patch.object(lf, "STORAGE_CLEAR_SECONDS", 0.01), \
                mock.patch.object(lf, "progress_state", lambda aid, cached_only=False: state):
            out = lf._purchase_receipt(s, 1234)
            for _ in range(200):
                if s.got:
                    time.sleep(0.05)
                    break
                time.sleep(0.01)
        self.assertEqual([m[:2] for m in out], [b"\xdd\x03", b"\x58\x01"])
        return s.got

    def test_empty_storage_gets_the_empty_list(self):
        got = self.run_receipt({"storage": []})
        self.assertEqual(got[0][:2], b"\xac\x06")
        self.assertEqual(got[1:], lf.storage_frames([], keep=False))

    def test_other_entries_are_left_alone(self):
        got = self.run_receipt({"storage": [{"goods": 1, "suid": 2}]})
        self.assertEqual([m[:2] for m in got], [b"\xac\x06"])


if __name__ == "__main__":
    unittest.main()
