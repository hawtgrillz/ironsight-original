# SPDX-License-Identifier: AGPL-3.0-only
"""Clan texts that don't fit their one-byte length (Dec 24, security audit)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import clans  # noqa: E402


def clan(cid, summary="", condition=0):
    return {"id": cid, "name": f"Clan{cid}", "summary": summary, "condition": condition, "mark": 0, "created": 0, "leader": 1,
            "members": {"1": {"name": "Leader", "grade": 1}}}


class Texts(unittest.TestCase):
    def test_a_clan_already_saved_with_128_letters(self):
        msg = clans.search_msg([clan(1, "x" * 128), clan(2, "short")])
        self.assertIn("x".encode("utf-16-le") * 127, msg)
        self.assertIn(clans.wstr8("short"), msg)

    def test_every_length_fits(self):
        for text in ("", "a" * 127, "a" * 300, "\U0001F600" * 100, "\ud800" * 5):
            data = clans.wstr8(text, 300)
            self.assertEqual(data[0], len(data) - 1)
            data[1:].decode("utf-16-le", "ignore")

    def test_a_long_list_still_fits_a_message(self):
        msg = clans.search_msg([clan(i, "y" * 127) for i in range(1, 60)])
        self.assertLess(len(msg), 8192)
        self.assertEqual(msg[-4:], struct.pack("<I", 0))

    def test_names(self):
        self.assertTrue(clans.name_ok("Abcd1234"))
        self.assertFalse(clans.name_ok("\U00020000" * 12))                    # 12 letters, 48 bytes


if __name__ == "__main__":
    unittest.main()
