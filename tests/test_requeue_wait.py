# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 16, the owner: a Quick Match right after a match counts down requeue_standby_seconds (30) so players can
look at what they unlocked or change class; any other Quick Match standby_seconds (default 20)."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id, self.pushed = launch_id, account_id, []
        self.push = self.pushed.append


class FakeStore:
    class Account:
        def __init__(self, aid):
            self.handle = f"Player{aid}"

    def get_account(self, aid):
        return self.Account(aid)

TDM = bytes.fromhex("4100010101000000036e6165000000000000000000")


class RequeueWait(unittest.TestCase):
    def setUp(self):
        ms, sm = login_flow.match_settings, login_flow.set_map
        self.addCleanup(setattr, login_flow, "match_settings", ms)
        self.addCleanup(setattr, login_flow, "set_map", sm)
        self.settings = {"bots_per_team": 3, "map": 1001}
        login_flow.match_settings = lambda: self.settings
        login_flow.set_map = lambda m: None
        login_flow._QP.clear()
        login_flow._standby_started.clear()
        login_flow._exit_game_at.clear()
        matchstate.MATCH.players.clear()
        self.handler = login_flow.make_login_handler(FakeStore())

    def countdown(self, s):
        login_flow._match_mode[s.launch_id] = 1
        out = list(self.handler(s, Frame(0, TDM))) + list(self.handler(s, Frame(0, b"\x46")))
        login_flow._standby_started.pop(s.launch_id, None)     # no match start in the test
        return struct.unpack_from("<I", next(m for m in out if m[:1] == b"\x46"), 1)[0]

    def test_a_queue_from_the_lobby_counts_down_20(self):
        self.assertTrue(18 <= self.countdown(FakeSession(b"C" * 16, 3)) <= 20)

    def test_right_after_a_match_it_counts_down_30(self):
        s = FakeSession(b"D" * 16, 4)
        login_flow._exit_game_at[s.launch_id] = time.monotonic() - 5
        self.assertTrue(28 <= self.countdown(s) <= 30)
        self.assertFalse(s.pushed)                                     # no chat line (the owner)
        self.assertNotIn(s.launch_id, login_flow._exit_game_at)        # once per match end

    def test_long_after_a_match_it_is_a_normal_queue(self):
        s = FakeSession(b"E" * 16, 5)
        login_flow._exit_game_at[s.launch_id] = time.monotonic() - login_flow.REQUEUE_WINDOW - 5
        self.assertTrue(18 <= self.countdown(s) <= 20)

    def test_settings(self):
        self.settings.update(standby_seconds=10, requeue_standby_seconds=45)
        s = FakeSession(b"F" * 16, 6)
        login_flow._exit_game_at[s.launch_id] = time.monotonic()
        self.assertTrue(43 <= self.countdown(s) <= 45)


if __name__ == "__main__":
    unittest.main()
