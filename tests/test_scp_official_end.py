# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: the end of a Secure Point match, won on time or by a capture, follows the official timeline
(no FinishRound c6 on the last round), whatever "scp_last_round_result" says. The c6 started the game's round result
(Round Victory and the board) and the match end then ran its own (ceremony, board, highlight) on top of it.
match_settings "scp_official_match_end": false = as before."""
import struct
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

scp = lf.scp

# test server's settings during a tester's PC test (Dec 17, deployed 35690b8)
BUG_HUNTERS = {"scp_capture_end_round": False, "scp_last_round_result": True, "scp_final_result_seconds": 1.0,
               "scp_final_seconds": 0.4, "finish_gap_ms": 130}


class P:
    def __init__(self, lid, aid):
        self.launch_id, self.account_id, self.entity = lid, aid, 1000 + aid


class Timeline(unittest.TestCase):
    """Every message the pump sends from the round's end to FinishGame, with its time after the end."""

    def setUp(self):
        self.settings = dict(BUG_HUNTERS)
        self.sent, self.clock = [], [0.0]
        self.players = {9201: P(9201, 1), 9202: P(9202, 2)}
        real_tick = scp.tick
        patches = [
            mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
            mock.patch.object(lf, "_broadcast", lambda msgs: self.sent.extend((self.now(), m) for m in msgs)),
            mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.sent.extend((self.now(), m) for m in msgs)
                              if p.launch_id == 9201 else None),
            mock.patch.object(lf, "_finish_later", lambda p, m, gap: self.sent.append((round(self.now() + gap, 3), m))
                              if p.launch_id == 9201 else None),
            mock.patch.object(lf, "results_after_finish", lambda p: None),
            mock.patch.object(lf, "_award_later", lambda p, won: None),
            mock.patch.object(lf, "_note_rating_teams", lambda p: None),
            mock.patch.object(lf, "_send_round_pushes", lambda pushes: None),
            mock.patch.object(lf, "player_team", lambda p: 0 if p.account_id == 1 else 1),
            mock.patch.object(lf.matchstate.MATCH, "players", self.players),
            mock.patch.object(scp, "tick", lambda *a, **k: real_tick(*a, now=self.clock[0])),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(scp.reset)
        self.addCleanup(lf._finished.discard, 9201)
        self.addCleanup(lf._finished.discard, 9202)
        scp.S.clear()
        scp.S.update(phase="live", round=5, score={0: 2, 1: 2}, win=3, map=1028, mode=14, site="c",
                     zone={"state": 0, "team_id": scp.TEAM_NONE, "score": 500}, inside={}, t0=0.0)

    def now(self):
        return round(self.clock[0] - 100.0, 3)

    def pump(self, first):
        self.sent += [(0.0, m) for m in first]
        for k in range(1, 200):
            self.clock[0] = 100.0 + k * 0.05
            lf.scp_pump()
            if any(m[:1] == b"\x51" for _t, m in self.sent):
                break
        return [(t, self.name(m)) for t, m in self.sent]

    @staticmethod
    def name(m):
        if m[:1] == b"\x3b":
            return "3b %02x" % m[1]
        if m[:1] == b"\x98":
            return m[2:2 + m[1]].decode()
        if m[:1] == b"\xc6" and m[11] == 1:
            return "c6 score"           # the last round's c6 without the board timer (scp_last_round_score)
        return "%02x" % m[0]

    def at(self, seq, name):
        return [t for t, n in seq if n == name][0]

    def test_on_time_official(self):
        """Won on time: score, 3b 0c and 3b 0e at the clock, 3b 10 0.4 s later, the 51 finish_gap_ms after it.
        No round-result c6 (official: 12 of 12 recordings), so no round result under the victory screen; only the
        last round's score c6 with the victory screen (scp_last_round_score, follow-up)."""
        self.clock[0] = 100.0
        seq = self.pump(scp._end_round(0, 100.0, scp.REASON_TIMEOUT))
        self.assertNotIn("c6", [n for _t, n in seq])
        self.assertEqual([n for _t, n in seq], ["3e", "3b 0c", "c6 score", "3b 0e", "3b 10", "51"])
        self.assertEqual(self.at(seq, "3b 0e"), 0.0)
        self.assertAlmostEqual(self.at(seq, "3b 10"), 0.4, delta=0.051)
        self.assertAlmostEqual(self.at(seq, "51") - self.at(seq, "3b 10"), 0.13, delta=0.001)

    def test_capture_official(self):
        """Won by a capture: check_complete_dom and the score at the capture, the victory screen 0.5 s later (no 3b 0c
        with the test server's "scp_capture_end_round" false), 3b 10 0.4 s after it, then the 51. No c6."""
        scp.S["zone"].update(state=1, team_id=0)
        self.clock[0] = 100.0
        seq = self.pump(scp._captured(0, 100.0))
        names = [n for _t, n in seq]
        self.assertNotIn("c6", names)
        self.assertEqual([n for n in names if n != "check_dom_c"], ["check_complete_dom_c", "3e", "c6 score", "3b 0e", "3b 10", "51"])
        self.assertAlmostEqual(self.at(seq, "3b 0e"), scp.FINAL_CAPTURE_SECONDS, delta=0.051)
        self.assertAlmostEqual(self.at(seq, "3b 10") - self.at(seq, "3b 0e"), 0.4, delta=0.051)
        self.assertAlmostEqual(self.at(seq, "51") - self.at(seq, "3b 10"), 0.13, delta=0.001)

    def test_capture_official_with_round_end_step(self):
        """The default "scp_capture_end_round" (true): 3b 0c with the 3b 0e, as the official servers (6 of 6)."""
        self.settings.pop("scp_capture_end_round")
        scp.S["zone"].update(state=1, team_id=0)
        self.clock[0] = 100.0
        seq = self.pump(scp._captured(0, 100.0))
        names = [n for _t, n in seq if n != "check_dom_c"]
        self.assertEqual(names, ["check_complete_dom_c", "3e", "3b 0c", "c6 score", "3b 0e", "3b 10", "51"])
        self.assertEqual(self.at(seq, "3b 0c"), self.at(seq, "3b 0e"))

    def test_team_out_of_respawns_is_as_on_time(self):
        self.clock[0] = 100.0
        seq = self.pump(scp._end_round(1, 100.0, scp.REASON_TIMEOUT))
        self.assertEqual([n for _t, n in seq], ["3e", "3b 0c", "c6 score", "3b 0e", "3b 10", "51"])

    def test_setting_off_is_as_before(self):
        """false: the trial's timeline (c6 at the end, 3b 0e scp_final_result_seconds later)."""
        self.settings["scp_official_match_end"] = False
        self.clock[0] = 100.0
        seq = self.pump(scp._end_round(0, 100.0, scp.REASON_TIMEOUT))
        self.assertEqual([n for _t, n in seq], ["3e", "3b 0c", "c6", "3b 0e", "3b 10", "51"])
        self.assertAlmostEqual(self.at(seq, "3b 0e"), 1.0, delta=0.051)

    def test_rounds_before_the_last_keep_their_round_result(self):
        scp.S["score"] = {0: 1, 1: 1}
        out = scp._end_round(0, 100.0, scp.REASON_TIMEOUT)
        self.assertEqual(out[1], b"\x3b\x0c")
        self.assertEqual(out[2][:10], b"\xc6" + struct.pack("<BII", 0, 2, 1))
        self.assertEqual(scp.S["phase"], "ended")

    def test_setting_reader(self):
        for val, want in ((None, True), (True, True), (False, False), (0, True)):
            self.settings = {} if val is None else {"scp_official_match_end": val}
            self.assertIs(scp.official_match_end(), want, val)


class SameAsTeamDeathmatch(unittest.TestCase):
    """The order and gaps match Team Deathmatch's end (_end_of_match): victory screen, 3b 10 END_SCREEN_SECONDS
    later, the 51 finish_gap_ms after that."""

    def test_gaps(self):
        self.assertEqual(scp.FINAL_SCREEN_SECONDS, lf.END_SCREEN_SECONDS)


if __name__ == "__main__":
    unittest.main()
