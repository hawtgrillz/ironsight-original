# SPDX-License-Identifier: AGPL-3.0-only
"""Leaving once the match is decided pays it (Nov 15,
Supermarket: no XP after leaving between the match end and the replay
screen): login_flow._match_decided / _award_on_end_leave."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    def __init__(self, aid=7):
        self.account_id, self.launch_id, self.entity, self.team = aid, bytes([aid]) * 16, 0x777, 0


class EndLeave(unittest.TestCase):
    def setUp(self):
        self.calls = []
        saved = lf._award_later, lf.match_settings, lf._won
        lf._award_later = lambda p, won: self.calls.append((p.account_id, won))
        lf.match_settings = lambda: {}
        lf._won = lambda p, mode: True
        self.addCleanup(lambda: (setattr(lf, "_award_later", saved[0]), setattr(lf, "match_settings", saved[1]),
                                 setattr(lf, "_won", saved[2])))
        self.p = P()
        lf._finished.discard(self.p.launch_id)
        self.addCleanup(lambda: (lf._finished.discard(self.p.launch_id), lf._finish_due.pop(self.p.launch_id, None)))
        scp_state = dict(lf.scp.S)
        self.addCleanup(lambda: (lf.scp.S.clear(), lf.scp.S.update(scp_state)))

    def test_victory_screen_up_pays(self):
        lf._finish_due[self.p.launch_id] = (time.monotonic() + 0.3, "finish")
        self.assertTrue(lf._award_on_end_leave(self.p, 1))
        self.assertEqual(self.calls, [(7, True)])
        self.assertIn(self.p.launch_id, lf._finished)
        self.assertNotIn(self.p.launch_id, lf._finish_due)
        self.assertFalse(lf._award_on_end_leave(self.p, 1))          # once
        self.assertEqual(len(self.calls), 1)

    def test_mid_match_does_not(self):
        self.assertFalse(lf._award_on_end_leave(self.p, 1))
        self.assertEqual(self.calls, [])

    def test_dead_at_the_end_and_gone_before_the_podium_pays(self):
        lf._finish_due[self.p.launch_id] = (time.monotonic() + 2.5, "screen")    # the match is over: respawn, then the screens
        self.assertTrue(lf._award_on_end_leave(self.p, 2))
        self.assertEqual(self.calls, [(7, True)])

    def test_secure_point_highlight_pays(self):
        mode = lf.SCP_MODES[0]
        saved = lf.scp.active
        lf.scp.active = lambda: True
        self.addCleanup(setattr, lf.scp, "active", saved)
        lf.scp.S.update(phase="live", score={0: 1, 1: 0})
        self.assertFalse(lf._match_decided(self.p, mode))
        lf.scp.S.update(phase="ended", score={0: 1, 1: 0})            # a round over, the match isn't
        self.assertEqual(lf._match_decided(self.p, mode), max(lf.scp.S["score"].values()) >= lf.scp.win_rounds())
        lf.scp.S.update(phase="finishing")                             # the victory screen / highlight
        self.assertTrue(lf._match_decided(self.p, mode))
        self.assertTrue(lf._award_on_end_leave(self.p, mode))
        self.assertEqual(self.calls, [(7, True)])

    def test_setting_off(self):
        lf.match_settings = lambda: {"award_after_end_leave": False}
        lf._finish_due[self.p.launch_id] = (time.monotonic(), "finish")
        self.assertFalse(lf._award_on_end_leave(self.p, 1))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
