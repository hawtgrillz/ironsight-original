# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: Secure Point (and Search and Destroy) send FinishGame finish_gap_ms after their 3b 10, as Team
Deathmatch's end does, so the game's ceremony view is up when the 51 comes (else the board stays over the
highlight). match_settings "round_finish_gap": false = with the 3b 10, as before."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off: it pumps (and resets) the match state these tests set up by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

scp, snd = lf.scp, lf.snd


class P:
    def __init__(self, lid, aid):
        self.launch_id, self.account_id, self.entity = lid, aid, 1000 + aid


class FinishGap(unittest.TestCase):
    def setUp(self):
        self.settings = {"finish_gap_ms": 130}
        self.pushed, self.later, self.results = [], [], []
        self.players = {9101: P(9101, 1), 9102: P(9102, 2)}
        patches = [
            mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
            mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.pushed.append((p.launch_id, list(msgs)))),
            mock.patch.object(lf, "_finish_later", lambda p, m, gap: self.later.append((p.launch_id, m, gap))),
            mock.patch.object(lf, "results_after_finish", lambda p: self.results.append(p.launch_id)),
            mock.patch.object(lf, "_award_later", lambda p, won: None),
            mock.patch.object(lf, "_note_rating_teams", lambda p: None),
            mock.patch.object(lf, "_broadcast", lambda msgs: None),
            mock.patch.object(lf, "_send_round_pushes", lambda pushes: None),
            mock.patch.object(lf, "player_team", lambda p: 0 if p.account_id == 1 else 1),
            mock.patch.object(lf.matchstate.MATCH, "players", self.players),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lf._finished.discard, 9101)
        self.addCleanup(lf._finished.discard, 9102)

    def _scp(self):
        with mock.patch.object(scp, "active", lambda: True), \
                mock.patch.object(scp, "tick", lambda *a, **k: [b"\x3b\x10"]), \
                mock.patch.object(scp, "finish_game_msg", lambda team: b"\x51" + bytes([team])):
            lf.scp_pump()

    def _snd(self):
        with mock.patch.object(snd, "active", lambda: True), \
                mock.patch.object(snd, "tick", lambda *a, **k: [b"\x3b\x10"]), \
                mock.patch.object(snd, "final_scores", lambda: (3, 1)):
            lf.snd_pump()

    def test_secure_point_finish_waits_the_gap(self):
        self._scp()
        self.assertEqual(self.pushed, [])                          # nothing with the 3b 10
        self.assertEqual(sorted((l, g) for l, _m, g in self.later), [(9101, 0.13), (9102, 0.13)])
        self.assertEqual({l: m for l, m, _g in self.later}, {9101: b"\x51\x00", 9102: b"\x51\x01"})
        self.assertIn(9101, lf._finished)

    def test_search_and_destroy_finish_waits_the_gap(self):
        self._snd()
        self.assertEqual(self.pushed, [])
        self.assertEqual(len(self.later), 2)
        self.assertTrue(all(g == 0.13 for _l, _m, g in self.later))

    def test_setting_off_is_as_before(self):
        self.settings["round_finish_gap"] = False
        self._scp()
        self.assertEqual(self.later, [])
        self.assertEqual(sorted(l for l, _m in self.pushed), [9101, 9102])
        self.assertEqual(sorted(self.results), [9101, 9102])

    def test_no_gap_set_is_as_before(self):
        self.settings = {}
        self._snd()
        self.assertEqual(self.later, [])
        self.assertEqual(len(self.pushed), 2)


class CaptureWinOrder(unittest.TestCase):
    """The messages of a match won by a capture, in order and time, as TDM's: victory screen, 3b 10 0.4 s later, then
    (the pump) FinishGame finish_gap_ms after that."""

    def setUp(self):
        self.settings = {"scp_capture_end_round": False}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(scp.reset)
        scp.S.clear()
        scp.S.update(phase="live", round=3, score={0: 2, 1: 0}, win=3, map=1028, mode=14, site="a",
                     zone={"state": 2, "team_id": 0}, inside={}, t0=0.0)

    def run_ticks(self, t0):
        seen = []
        for k in range(0, 40):
            now = t0 + k * 0.05
            out = scp.tick([], lambda *a: [], lambda m: None, now=now)
            for m in out:
                if m[:1] == b"\x3b":
                    seen.append((round(now - t0, 2), m))
        return seen

    def test_order_and_timing(self):
        out = scp._end_round(0, 100.0, scp.REASON_NONE)
        self.assertNotIn(b"\x3b\x0e", out)                      # the capture itself: the score only
        seen = self.run_ticks(100.0)
        self.assertEqual([m for _t, m in seen], [b"\x3b\x0e", b"\x3b\x10"])
        t_0e, t_10 = seen[0][0], seen[1][0]
        self.assertAlmostEqual(t_0e, scp.FINAL_CAPTURE_SECONDS, delta=0.051)
        self.assertAlmostEqual(t_10 - t_0e, scp.FINAL_SCREEN_SECONDS, delta=0.051)

    def test_with_the_round_end_step(self):
        self.settings["scp_capture_end_round"] = True
        scp._end_round(0, 100.0, scp.REASON_NONE)
        self.assertEqual([m for _t, m in self.run_ticks(100.0)], [b"\x3b\x0c", b"\x3b\x0e", b"\x3b\x10"])


if __name__ == "__main__":
    unittest.main()
