# SPDX-License-Identifier: AGPL-3.0-only
"""For Search and Destroy (Dec 17): the round that wins the match sends the victory screen with 3b 0c
at the round's end, as the official recordings (8 of 8: 3b 0c and 3b 0e together, 3b 10 227-396 ms later, then the
51), and just before it the round score in a FinishRound c6 with byte 11 = 1 (the game sets the round score the board
and the tally read, but starts no round board). match_settings "snd_official_match_end": false = as before.
Front Line's one round gets the same end under Secure Point's settings."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off while this module drives the modes by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd, scp, frn, bots = lf.snd, lf.scp, lf.frn, lf.bots
# the test server's and main's settings today
BUG_HUNTERS = {"snd_last_round_result": True, "scp_last_round_result": True, "finish_gap_ms": 130}


class P:
    def __init__(self, lid, aid):
        self.launch_id, self.account_id, self.entity = lid, aid, 0x400 + aid


class SndTimeline(unittest.TestCase):
    def setUp(self):
        self.settings = dict(BUG_HUNTERS)
        self.sent, self.clock = [], [0.0]
        self.players = {9301: P(9301, 1), 9302: P(9302, 2)}
        real_tick = snd.tick
        patches = [
            mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
            mock.patch.object(snd, "_bomb_on_ground", lambda: False),
            mock.patch.object(lf, "_broadcast", lambda msgs: self.sent.extend((self.now(), m) for m in msgs)),
            mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.sent.extend((self.now(), m) for m in msgs)
                              if p.launch_id == 9301 else None),
            mock.patch.object(lf, "_finish_later", lambda p, m, gap: self.sent.append((round(self.now() + gap, 3), m))
                              if p.launch_id == 9301 else None),
            mock.patch.object(lf, "results_after_finish", lambda p: None),
            mock.patch.object(lf, "_award_later", lambda p, won: None),
            mock.patch.object(lf, "_note_rating_teams", lambda p: None),
            mock.patch.object(lf, "_send_round_pushes", lambda pushes: None),
            mock.patch.object(lf, "player_team", lambda p: 0 if p.account_id == 1 else 1),
            mock.patch.object(lf.matchstate.MATCH, "players", self.players),
            mock.patch.object(snd, "tick", lambda *a, **k: real_tick(*a, now=self.clock[0])),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(snd.reset)
        self.addCleanup(lf._finished.discard, 9301)
        self.addCleanup(lf._finished.discard, 9302)
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None},
                               0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._STATE["live_at"] = 0.0
        snd.start_match([P(0, 1)], now=0.0)
        snd.S.update(phase="live", t0=0.0, round=8, score={0: 2, 1: 5}, win=6)

    def now(self):
        return round(self.clock[0] - 100.0, 3)

    @staticmethod
    def name(m):
        if m[:1] == b"\x3b":
            return "3b %02x" % m[1]
        if m[:1] == b"\xc6":
            return "c6 score" if m[11] == 1 else "c6"
        return "%02x" % m[0]

    def pump(self, first):
        self.sent += [(0.0, m) for m in first]
        for k in range(1, 200):
            self.clock[0] = 100.0 + k * 0.05
            lf.snd_pump()
            if any(m[:1] == b"\x51" for _t, m in self.sent):
                break
        return [(t, self.name(m)) for t, m in self.sent if m[:1] in (b"\x3b", b"\xc6", b"\x51", b"\x3e")]

    def at(self, seq, name):
        return [t for t, n in seq if n == name][0]

    def test_a_win_6_2(self):
        """The last kill wins it 6-2 for EDEN: 3b 0c, the score c6, 3b 0e at once; 3b 10 0.3 s later; the 51 130 ms
        after it. No round-result c6 (byte 11 = 0) anywhere."""
        self.clock[0] = 100.0
        seq = self.pump(snd._end_round(1, snd.REASON_KILL, 100.0))
        self.assertEqual([n for _t, n in seq], ["3b 0c", "c6 score", "3b 0e", "3b 10", "51"])
        self.assertEqual(self.at(seq, "3b 0e"), 0.0)
        self.assertAlmostEqual(self.at(seq, "3b 10"), snd.FINAL_SCREEN_SECONDS, delta=0.051)
        self.assertAlmostEqual(self.at(seq, "51") - self.at(seq, "3b 10"), 0.13, delta=0.001)

    def test_the_score_c6(self):
        out = snd._end_round(1, snd.REASON_DEFUSE, 100.0)
        (m,) = [x for x in out if x[:1] == b"\xc6"]
        self.assertEqual(m[:10], b"\xc6" + struct.pack("<BII", 1, 2, 6))
        self.assertEqual(m[10], snd.REASON_DEFUSE)
        self.assertEqual(m[11], 1)                    # no round board
        self.assertEqual(m[12], snd.side())
        self.assertEqual(m[13], 0)                    # no side swap after the last round
        self.assertEqual(out, [b"\x3b\x0c", m, b"\x3b\x0e"])
        self.assertTrue(snd.decided())

    def test_bomb_and_timeout_wins(self):
        for reason in (snd.REASON_INSTALL, snd.REASON_TIMEOUT):
            snd.S.update(phase="live", round=8, score={0: 2, 1: 5})
            out = snd._end_round(1, reason, 100.0)
            self.assertEqual([self.name(m) for m in out], ["3b 0c", "c6 score", "3b 0e"], reason)

    def test_earlier_rounds_keep_their_round_result(self):
        snd.S["score"] = {0: 2, 1: 3}
        out = snd._end_round(1, snd.REASON_KILL, 100.0)
        self.assertEqual([self.name(m) for m in out], ["3b 0c", "c6"])
        self.assertEqual(snd.S["phase"], "ended")

    def test_setting_off_is_as_before(self):
        self.settings["snd_official_match_end"] = False
        out = snd._end_round(1, snd.REASON_KILL, 100.0)
        self.assertEqual([self.name(m) for m in out], ["3b 0c", "c6"])          # snd_last_round_result's
        snd.S.update(phase="live", round=8, score={0: 2, 1: 5})
        self.settings["snd_last_round_result"] = False
        self.assertEqual(snd._end_round(1, snd.REASON_KILL, 100.0), [b"\x3b\x0c", b"\x3b\x0e"])

    def test_setting_reader(self):
        for val, want in ((None, True), (True, True), (False, False)):
            self.settings = {} if val is None else {"snd_official_match_end": val}
            self.assertIs(snd.official_match_end(), want, val)


class FrontLine(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(scp.reset)
        scp.S.clear()
        scp.S.update(phase="live", round=1, score={0: 0, 1: 0}, win=1, map=1028, mode=scp.FRN_MODE)

    def test_the_one_round_ends_as_secure_point(self):
        self.settings = {"frn_score_end": True}         # (Dec 17: opt-in since the missing highlight)
        out = frn._finish(0, 100.0, scp.REASON_NONE)
        self.assertEqual([m[:2] for m in out], [b"\x3e\x01", b"\x3b\x0c", b"\xc6\x00", b"\x3b\x0e"])
        self.assertEqual(out[2][:10], b"\xc6" + struct.pack("<BII", 0, 1, 0))
        self.assertEqual(out[2][11], 1)
        self.assertEqual(scp.S["phase"], "finishing")
        self.assertEqual(frn.tick([], None, None, now=100.0 + frn.FINAL_SECONDS - 0.05), [])
        self.assertEqual(frn.tick([], None, None, now=100.0 + frn.FINAL_SECONDS), [b"\x3b\x10"])

    def test_settings_off_are_as_before(self):
        for off in ({}, {"frn_score_end": True, "scp_last_round_score": False},
                    {"frn_score_end": True, "scp_official_match_end": False}):
            self.settings = off
            scp.S.update(phase="live", score={0: 0, 1: 0})
            out = frn._finish(0, 100.0, scp.REASON_NONE)
            self.assertEqual([m[:2] for m in out], [b"\x3e\x01", b"\x3b\x0c", b"\xc6\x00"], off)
            self.assertEqual(out[2][11], 0)
            self.assertEqual(scp.S["phase"], "ended")


if __name__ == "__main__":
    unittest.main()
