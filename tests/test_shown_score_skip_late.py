# SPDX-License-Identifier: AGPL-3.0-only
"""A late joiner's shown score doesn't end the match (Nov 22: Discovery TDM ended at 99:97; a
joiner's 3e snapshot already held a kill it was then sent again, their count said 100). Trial "shown_score_skip_late"."""
import struct
import unittest

from sightline_dev import login_flow, matchstate


class P:
    def __init__(self, launch_id):
        self.launch_id = launch_id


class ShownScoreSkipLate(unittest.TestCase):
    def setUp(self):
        saved = dict(login_flow._SHOWN_SCORE), set(login_flow._SHOWN_LATE), dict(matchstate.MATCH.players)
        saved_ms = login_flow.match_settings
        self.addCleanup(lambda: (login_flow._SHOWN_SCORE.clear(), login_flow._SHOWN_SCORE.update(saved[0]),
                                 login_flow._SHOWN_LATE.clear(), login_flow._SHOWN_LATE.update(saved[1]),
                                 matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved[2]),
                                 setattr(login_flow, "match_settings", saved_ms)))
        self.ms = saved_ms
        login_flow._SHOWN_SCORE.clear(); login_flow._SHOWN_LATE.clear(); matchstate.MATCH.players.clear()
        self.early, self.late = b"E" * 16, b"L" * 16
        for l in (self.early, self.late):
            matchstate.MATCH.players[l] = P(l)
            login_flow._round_clock[l] = 0.0
            login_flow._finished.discard(l)
            self.addCleanup(login_flow._round_clock.pop, l, None)
        three_e = lambda a, b: b"\x3e" + b"\x25\x00\x26\x00" + struct.pack("<II", a, b) + bytes(12)
        login_flow._note_shown_score(self.early, three_e(0, 0))
        login_flow._note_shown_score(self.late, three_e(95, 96))
        login_flow._SHOWN_SCORE[self.early] = {0: 97, 1: 99}
        login_flow._SHOWN_SCORE[self.late] = {0: 97, 1: 100}

    def _on(self, on):
        login_flow.match_settings = lambda: dict(self.ms(), shown_score_skip_late=on)

    def test_late_count_ignored(self):
        self._on(True)
        self.assertIn(self.late, login_flow._SHOWN_LATE)
        self.assertNotIn(self.early, login_flow._SHOWN_LATE)
        self.assertFalse(login_flow._shown_score_reached(100))

    def test_off_as_before(self):
        self._on(False)
        self.assertTrue(login_flow._shown_score_reached(100))

    def test_early_count_still_ends(self):
        self._on(True)
        login_flow._SHOWN_SCORE[self.early] = {0: 97, 1: 100}
        self.assertTrue(login_flow._shown_score_reached(100))


if __name__ == "__main__":
    unittest.main()
