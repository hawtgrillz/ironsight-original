# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 1: a kill-drop magazine refused because the picker's ammo is full says so in chat, once per 20 s."""
import unittest
from unittest import mock

from sightline_dev import login_flow as lf


class FullAmmoNotice(unittest.TestCase):
    def setUp(self):
        lf._full_ammo_told.clear()
        self.p = mock.Mock(launch_id=b"L1")

    def test_once_per_window(self):
        sent = []
        with mock.patch.object(lf, "_push_tcp", lambda p, m: sent.append(m)), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertTrue(lf._full_ammo_notice(self.p, now=100.0))
            self.assertFalse(lf._full_ammo_notice(self.p, now=110.0))
            self.assertTrue(lf._full_ammo_notice(self.p, now=121.0))
        self.assertEqual(len(sent), 2)
        self.assertLessEqual(len(lf.FULL_AMMO_LINE), lf.SERVER_LINE_MAX)

    def test_setting_off(self):
        with mock.patch.object(lf, "_push_tcp", lambda p, m: self.fail("sent")), \
                mock.patch.object(lf, "match_settings", lambda: {"full_ammo_notice": False}):
            self.assertFalse(lf._full_ammo_notice(self.p, now=1.0))


if __name__ == "__main__":
    unittest.main()
