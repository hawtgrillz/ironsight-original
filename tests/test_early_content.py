# SPDX-License-Identifier: AGPL-3.0-only
"""The calendar button (a player, Nov 4): content key 4 goes out with the sign-in reply."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402


def keys(msg: bytes) -> list:
    n = msg[2]
    return [struct.unpack_from("<H", msg, 3 + i * (2 + login_flow.CONTENT_RECORD_SIZE))[0] for i in range(n)]


class EarlyContent(unittest.TestCase):
    def test_keys_with_progression(self):
        with mock.patch.object(login_flow, "progress_state", lambda aid, **k: {"x": 1}), \
                mock.patch.object(login_flow.progress, "settings", lambda: {"login_rewards": True}), \
                mock.patch.object(login_flow, "_daily_store_on", lambda aid: True):
            out = login_flow.early_content(5)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][:2], b"\x6c\x78")
        self.assertEqual(keys(out[0]), [login_flow.CONTENT_ATTENDANCE, login_flow.CONTENT_DAILY_STORE])

    def test_nothing_without_progression(self):
        # the test server: no progression, no calendar, no key (the button stays hidden there)
        with mock.patch.object(login_flow, "progress_state", lambda aid, **k: None), \
                mock.patch.object(login_flow, "_daily_store_on", lambda aid: False):
            self.assertEqual(login_flow.early_content(5), [])

    def test_setting_off(self):
        with mock.patch.object(login_flow, "match_settings", lambda: {"early_content": False}):
            self.assertEqual(login_flow.early_content(5), [])


if __name__ == "__main__":
    unittest.main()
