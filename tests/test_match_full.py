# SPDX-License-Identifier: AGPL-3.0-only
"""A full match: the 13th player queueing waits for a place (Oct 31:
13-14 players in a 6 v 6, drops and a cut-off scoreboard)."""
import unittest

from sightline_dev import login_flow as lf, matchstate, bots


class MatchFull(unittest.TestCase):
    def setUp(self):
        self.saved = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.saved_settings = lf.match_settings
        lf.match_settings = lambda: {}
        self.saved_finished_flag = bots._STATE.get("finished")
        bots._STATE["finished"] = False
        self.ids = []

    def tearDown(self):
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved)
        lf.match_settings = self.saved_settings
        bots._STATE["finished"] = self.saved_finished_flag
        for l in self.ids:
            lf._match_mode.pop(l, None)
            lf._finished.discard(l)

    def players(self, n, mode=1, base=0):
        for i in range(base, base + n):
            launch = bytes([7, i]) * 8
            p = matchstate.Player(launch, 300 + i, "p", 0x500 + i, i, None)
            matchstate.MATCH.players[launch] = p
            lf._match_mode[launch] = mode
            self.ids.append(launch)

    def test_twelve_is_full(self):
        self.players(12)
        self.assertEqual(lf._match_full(b"new" * 5, 999), 12)

    def test_eleven_has_room(self):
        self.players(11)
        self.assertEqual(lf._match_full(b"new" * 5, 999), 0)

    def test_free_for_all_is_eight(self):
        self.players(8, mode=2)
        self.assertEqual(lf._match_full(b"new" * 5, 999), 8)

    def test_results_screen_and_own_old_launch_dont_count(self):
        self.players(12)
        lf._finished.add(self.ids[0])
        self.assertEqual(lf._match_full(b"new" * 5, 999), 0)
        lf._finished.discard(self.ids[0])
        self.assertEqual(lf._match_full(b"new" * 5, 300), 0)      # account 300 coming back

    def test_setting_and_ended_match(self):
        self.players(12)
        lf.match_settings = lambda: {"full_match_wait": False}
        self.assertEqual(lf._match_full(b"new" * 5, 999), 0)
        lf.match_settings = lambda: {}
        bots._STATE["finished"] = True
        self.assertEqual(lf._match_full(b"new" * 5, 999), 0)


if __name__ == "__main__":
    unittest.main()
