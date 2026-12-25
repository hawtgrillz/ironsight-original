# SPDX-License-Identifier: AGPL-3.0-only
"""RankMatch 4D 08 -> 4D 05 <u32 players searching>."""
from pathlib import Path
import struct, sys, unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow  # noqa: E402


class S:
    def __init__(self, lid): self.launch_id = lid; self.account_id = 1


class MatchUserCount(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(login_flow._standby_started), dict(login_flow._match_mode))
        login_flow._standby_started.clear()
        self.p = mock.patch.object(login_flow, "match_settings", lambda: {})
        self.p.start()

    def tearDown(self):
        self.p.stop()
        login_flow._standby_started.clear(); login_flow._standby_started.update(self.saved[0])
        login_flow._match_mode.clear(); login_flow._match_mode.update(self.saved[1])

    def test_counts_same_mode_waiters(self):
        for lid, mode in ((b"a", 48), (b"b", 48), (b"c", 1)):
            login_flow._match_mode[lid] = mode
            login_flow._standby_started[lid] = 1.0
        out = login_flow.match_user_count_msg(S(b"a"), b"\x4d\x08\x20")
        self.assertEqual(out, [b"\x4d\x05" + struct.pack("<I", 2)])

    def test_asker_not_yet_waiting_counts_self(self):
        login_flow._match_mode[b"z"] = 48
        self.assertEqual(login_flow.match_user_count_msg(S(b"z"), b"\x4d\x08\x20"), [b"\x4d\x05" + struct.pack("<I", 1)])

    def test_other_subs_and_setting_off(self):
        self.assertEqual(login_flow.match_user_count_msg(S(b"a"), b"\x4d\x02"), [])
        with mock.patch.object(login_flow, "match_settings", lambda: {"match_user_count": False}):
            self.assertEqual(login_flow.match_user_count_msg(S(b"a"), b"\x4d\x08\x20"), [])


if __name__ == "__main__":
    unittest.main()
