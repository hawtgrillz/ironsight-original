# SPDX-License-Identifier: AGPL-3.0-only
"""follow-up (Dec 17): with the official end (no round-result c6 on the last round) the tally and the board read
the round score one short ("EDEN 2 : NAF 0" on a 3-0). The round score (+0x344/+0x354) has one writer in the game,
FinishRound c6, so the last round gets a c6 whose 5th byte after the scores (byte 11) is 1: the game then sets the
round score but not the board's timer (0x14030ac80), and the only board is the match end's own.
match_settings "scp_last_round_score": false = no c6 on the last round."""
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
BUG_HUNTERS = {"scp_capture_end_round": False, "scp_last_round_result": True, "scp_final_result_seconds": 1.0,
               "scp_final_seconds": 0.4, "finish_gap_ms": 130}


def c6s(msgs):
    return [m for m in msgs if m[:1] == b"\xc6"]


class LastRoundScore(unittest.TestCase):
    def setUp(self):
        self.settings = dict(BUG_HUNTERS)
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(scp.reset)
        scp.S.clear()
        scp.S.update(phase="live", round=5, score={0: 2, 1: 2}, win=3, map=1028, mode=14, site="c",
                     zone={"state": 0, "team_id": scp.TEAM_NONE, "score": 500}, inside={}, t0=0.0)

    def test_on_time_3_2(self):
        """Time win 3-2: the c6 carries 3-2, reason 4 (timeout), byte 11 = 1, and goes just before the 3b 0e."""
        out = scp._end_round(0, 100.0, scp.REASON_TIMEOUT)
        (m,) = c6s(out)
        self.assertEqual(m[:10], b"\xc6" + struct.pack("<BII", 0, 3, 2))
        self.assertEqual(m[10], scp.REASON_TIMEOUT)
        self.assertEqual(m[11], 1)                          # no board timer
        self.assertEqual(m[12:], bytes([scp.side(5), 2]))   # side and the last byte as every other c6
        self.assertEqual(out.index(m) + 1, out.index(b"\x3b\x0e"))

    def test_capture_3_0(self):
        """Capture win 3-0: nothing at the capture but the trigger and the score; the c6 (3-0, reason 0) comes with the
        victory screen half a second later."""
        scp.S["score"] = {0: 2, 1: 0}
        scp.S["zone"].update(state=1, team_id=0)
        first = scp._captured(0, 100.0)
        self.assertEqual(c6s(first), [])
        later = scp.tick([], None, None, now=100.0 + scp.FINAL_CAPTURE_SECONDS)
        (m,) = c6s(later)
        self.assertEqual(m[:11], b"\xc6" + struct.pack("<BII", 0, 3, 0) + bytes([scp.REASON_NONE]))
        self.assertEqual(m[11], 1)
        self.assertEqual(later, [m, b"\x3b\x0e"])

    def test_capture_with_round_end_step(self):
        self.settings.pop("scp_capture_end_round")
        scp.S["score"] = {0: 0, 1: 2}
        scp.S["zone"].update(state=1, team_id=1)
        scp._captured(1, 100.0)
        later = scp.tick([], None, None, now=100.0 + scp.FINAL_CAPTURE_SECONDS)
        self.assertEqual([x[:1] for x in later], [b"\x3b", b"\xc6", b"\x3b"])
        self.assertEqual(later[0], b"\x3b\x0c")
        self.assertEqual(later[1][:10], b"\xc6" + struct.pack("<BII", 1, 0, 3))

    def test_earlier_rounds_keep_the_board_timer(self):
        scp.S["score"] = {0: 1, 1: 1}
        (m,) = c6s(scp._end_round(0, 100.0, scp.REASON_TIMEOUT))
        self.assertEqual(m[11], 0)

    def test_setting_off(self):
        """false: no c6 on the last round."""
        self.settings["scp_last_round_score"] = False
        self.assertEqual(c6s(scp._end_round(0, 100.0, scp.REASON_TIMEOUT)), [])

    def test_only_with_the_official_end(self):
        """With "scp_official_match_end" false the old ends stay exactly as they were (their own c6, timer on)."""
        self.settings["scp_official_match_end"] = False
        (m,) = c6s(scp._end_round(0, 100.0, scp.REASON_TIMEOUT))
        self.assertEqual(m[11], 0)
        self.settings["scp_last_round_result"] = False
        scp.S.update(phase="live", round=5, score={0: 2, 1: 2})
        scp._end_round(0, 100.0, scp.REASON_NONE)                 # the old capture end: no c6 at all
        self.assertEqual(c6s(scp.tick([], None, None, now=100.0 + scp.FINAL_CAPTURE_SECONDS)), [])

    def test_setting_reader(self):
        for val, want in ((None, True), (True, True), (False, False)):
            self.settings = {} if val is None else {"scp_last_round_score": val}
            self.assertIs(scp.last_round_score(), want, val)


if __name__ == "__main__":
    unittest.main()
