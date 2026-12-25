# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy: a player whose loading ends after round 1 started gets the map reset too (Nov 22: Custom S&D on Mart and Airport kept the Missions' blockades in round 1 for everyone but the first
player loaded). Test server trial "snd_join_map_reset"."""
import time
import unittest

from sightline_dev import login_flow, matchstate
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd = login_flow.snd


class Session:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


class JoinReset(unittest.TestCase):
    def setUp(self):
        saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        saved_snd = dict(snd.S)
        self.addCleanup(lambda: (snd.S.clear(), snd.S.update(saved_snd)))
        self.first, self.late = Session(b"Q" * 16, 51), Session(b"R" * 16, 52)
        for k in (self.first.launch_id, self.late.launch_id):
            login_flow._finished.discard(k)
            login_flow._round_started.discard(k)
        self.addCleanup(lambda: [login_flow._round_started.discard(k) for k in (self.first.launch_id, self.late.launch_id)])
        self.addCleanup(lambda: [d.pop(k, None) for d in (login_flow._round_clock, login_flow._match_mode)
                                 for k in (self.first.launch_id, self.late.launch_id)])
        self.addCleanup(lambda: [login_flow._late_opening.pop(a, None) for a in (51, 52)])
        matchstate.MATCH.players[self.first.launch_id] = matchstate.Player(
            self.first.launch_id, 51, "f", matchstate.FIRST_ENTITY + 0x10, 1, self.first)
        login_flow._round_clock[self.first.launch_id] = time.monotonic() - 30
        for k in (self.first.launch_id, self.late.launch_id):
            login_flow._match_mode[k] = 5
        snd.S.clear()
        snd.S.update(phase="live", round=1, score={0: 0, 1: 0}, map=1006, reset_rows=None, t0=time.monotonic() - 30,
                     round_ms=120000, bomb_ms=40000, win=5, mode=5, bomb=True)
        self.reset = snd.map_reset()
        self.assertGreater(len(self.reset), 10)          # Mart's mission layers, doors and outlines

    def start(self, on):
        saved = login_flow.match_settings
        login_flow.match_settings = lambda: dict(saved(), snd_join_map_reset=on, snd_rounds=True)
        try:
            return login_flow.round_start(self.late)
        finally:
            login_flow.match_settings = saved

    def test_the_late_loader_gets_the_reset(self):
        out = self.start(True)
        self.assertEqual(out[-1][:1], b"\x3e")             # the score last, as before
        self.assertEqual([m for m in out if m in self.reset], self.reset)

    def test_off_as_before(self):
        out = self.start(False)
        self.assertFalse([m for m in out if m in self.reset])


if __name__ == "__main__":
    unittest.main()
