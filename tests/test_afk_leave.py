# SPDX-License-Identifier: AGPL-3.0-only
"""Leaving a match without the Exit button (the AFK notice), Oct 23: the
game stayed on an empty map with no end. If no ExitGame 52 comes back, the
match is ended for that player (FinishGame 51 -> results -> lobby)."""

from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402


class FakeSession:
    def __init__(self, launch_id, account_id=5):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class AfkLeave(unittest.TestCase):
    def setUp(self):
        self.saved = (login_flow.LEAVE_ECHO_EVERY, login_flow.AFK_FINISH_AFTER)
        login_flow.LEAVE_ECHO_EVERY, login_flow.AFK_FINISH_AFTER = 0.05, 0.12

    def tearDown(self):
        login_flow.LEAVE_ECHO_EVERY, login_flow.AFK_FINISH_AFTER = self.saved

    def test_stuck_afk_player_gets_the_match_end(self):
        s = FakeSession(b"F" * 16)
        login_flow._finished.discard(s.launch_id)
        self.assertEqual(login_flow._leave_match(s, b"\x83"), [b"\x83"])
        time.sleep(0.4)
        login_flow._exit_seen.add(s.launch_id)              # stop the echo loop
        self.assertEqual(sum(1 for m in s.pushed if m[:1] == b"\x51"), 1)
        self.assertIn(s.launch_id, login_flow._finished)    # lobby gets the after-match data
        end = next(m for m in s.pushed if m[:1] == b"\x51")
        self.assertEqual(end[-1], 1)                         # a lost match, not Victory (Nov 10)

    def test_exit_button_no_match_end(self):
        s = FakeSession(b"G" * 16)
        login_flow._finished.discard(s.launch_id)
        login_flow._leave_match(s, b"\x83")
        login_flow._exit_seen.add(s.launch_id)              # the game answered 52 at once
        time.sleep(0.3)
        self.assertFalse([m for m in s.pushed if m[:1] == b"\x51"])

    def test_after_a_finished_match_no_second_end(self):
        s = FakeSession(b"H" * 16)
        login_flow._finished.add(s.launch_id)
        login_flow._leave_match(s, b"\x83")
        time.sleep(0.3)
        login_flow._exit_seen.add(s.launch_id)
        self.assertFalse([m for m in s.pushed if m[:1] == b"\x51"])


if __name__ == "__main__":
    unittest.main()
