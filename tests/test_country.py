# SPDX-License-Identifier: AGPL-3.0-only
"""The flag by the player's name in the Account tab (Oct 30: picking one did nothing)."""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Country(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "equips.json")
        with open(self.path, "w") as fh:
            json.dump({"8": {"0:2": "5500" + "00" * 18}}, fh)
        p = mock.patch.object(lf, "EQUIP_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)
        self.s = SimpleNamespace(account_id=8, launch_id=b"C" * 16)

    def test_pick_a_flag(self):
        # the game's request when Use is pressed on Albania (log, Oct 29)
        out = lf.set_country(self.s, bytes.fromhex("701e02414c"))
        self.assertEqual(out, [bytes.fromhex("701f0000000002414c")])
        self.assertEqual(lf.account_country(8), "AL")
        info = lf.character_info(8)
        self.assertTrue(info.endswith(b"\x02AL"))
        # the saved flag isn't taken for an equip
        self.assertEqual([k for k, _v in lf._load_equips_items(json.load(open(self.path)), 8)], ["0:2"])

    def test_no_flag_and_bad_requests(self):
        # nobody's flag yet: the Ironsight emblem "00" (Nov 10), not None
        self.assertTrue(lf.character_info(9).endswith(b"\x0200"))
        with mock.patch.object(lf, "match_settings", lambda: {"default_country": ""}):
            self.assertTrue(lf.character_info(9).endswith(b"\x00"))
        self.assertEqual(lf.set_country(self.s, bytes.fromhex("701e03414c41")), [])     # 3 letters
        self.assertEqual(lf.set_country(self.s, bytes.fromhex("701e02616c")), [])       # lower case
        self.assertEqual(lf.set_country(self.s, bytes.fromhex("701e0541")), [])         # cut short
        self.assertEqual(lf.set_country(self.s, bytes.fromhex("701e023030")), [bytes.fromhex("701f00000000023030")])   # "00"


if __name__ == "__main__":
    unittest.main()
