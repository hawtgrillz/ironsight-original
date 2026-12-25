# SPDX-License-Identifier: AGPL-3.0-only
"""the test server show 0 GP and 0 chips (Nov 10): match_settings wallet_shown_zero."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class ShownZero(unittest.TestCase):
    def setUp(self):
        self.ms = {}
        self.st = {"xp": 5000, "gp": 123456, "chips": 77}
        self.saved = lf.match_settings, lf.progress_state
        lf.match_settings = lambda: self.ms
        lf.progress_state = lambda aid, **kw: self.st

    def tearDown(self):
        lf.match_settings, lf.progress_state = self.saved

    def stat(self):
        return struct.unpack_from("<IHIIII", lf.wallet_msg(7), 1)

    def test_main_servers_unchanged(self):
        xp, level, _, gp, chips, cash = self.stat()
        self.assertEqual((xp, gp, chips), (5000, 123456, 77))

    def test_bug_hunters_zero(self):
        self.ms = {"wallet_shown_zero": True}
        xp, level, _, gp, chips, cash = self.stat()
        self.assertEqual((xp, gp, chips, cash), (5000, 0, 0, 0))
        self.assertEqual(self.st["gp"], 123456)            # only what is shown
        w = lf.shown_wallet({"gp": 5, "chips": 6, "cash": 7, "level": 3})
        self.assertEqual(w, {"gp": 0, "chips": 0, "cash": 0, "level": 3})

    def test_recorded_lobby_wallet_zero_on_bug_hunters(self):
        rec = b"\x29" + struct.pack("<IHIIII", 900, 55, 0, 51911, 24, 3)
        other = b"\xde\x01\x02"
        self.assertEqual(lf.shown_lobby_wallet([rec, other]), [rec, other])      # main servers: as recorded
        self.ms = {"wallet_shown_zero": True}
        out = lf.shown_lobby_wallet([rec, other])
        self.assertEqual(out[1], other)
        self.assertEqual(struct.unpack_from("<IHIIII", out[0], 1), (900, 55, 0, 0, 0, 0))
        self.assertEqual(len(out[0]), len(rec))


if __name__ == "__main__":
    unittest.main()
