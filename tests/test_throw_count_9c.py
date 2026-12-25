# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 4 (the owner): after a throw that leaves some, the thrower gets a 9c with what is left ("throw_count_9c")."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    entity = 0x4B1


class ThrowCount(unittest.TestCase):
    def setUp(self):
        self.st = {0: [185, 7, 7, 21, 7, 28], 2: [220, 9, 2, 0, 2, 2]}
        self.sent = []
        for name, val in (("_ammo_state", lambda e: self.st), ("_push_tcp", lambda p, m: self.sent.extend(m)),
                          ("_gun_ammo_info", lambda g: (1, 1, 0, 0, 3))):
            p = mock.patch.object(lf, name, val)
            p.start()
            self.addCleanup(p.stop)

    def throw(self, **settings):
        inner = b"\x9b\x00" + struct.pack("<IH", P.entity, 220)
        with mock.patch.object(lf, "match_settings", lambda: dict(settings)):
            lf.ammo_thrown(P.entity, inner)
            lf._count_after_throw(P(), inner)

    def test_count_after_a_throw(self):
        self.throw(throw_count_9c=True)
        self.assertEqual(self.sent, [b"\x9c" + struct.pack("<IQHHH", P.entity, 9, 220, 1, 0)])

    def test_none_when_the_last_one_goes(self):
        self.st[2][2] = 1
        self.throw(throw_count_9c=True)
        self.assertEqual(self.sent, [])

    def test_off_by_default_and_with_refill(self):
        self.throw()
        self.throw(throw_count_9c=True, refill_ammo=True)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
