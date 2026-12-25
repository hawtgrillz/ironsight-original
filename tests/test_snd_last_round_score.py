# SPDX-License-Identifier: AGPL-3.0-only
"""The S&D last-round score trial (Dec 17: no black bars and the Attack/Defense bar up during the highlight):
match setting "snd_last_round_score" moves the last round's score c6 ("first") or replaces it with UpdateTeamScore 3e
("none"); "c6" / unset / anything else is the current end. Built on test_snd_official_end's timeline."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from test_snd_official_end import SndTimeline, snd  # noqa: E402
    from test_snd_official_end import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.test_snd_official_end import SndTimeline, snd  # noqa: E402
    from tests.test_snd_official_end import setUpModule, tearDownModule  # noqa: E402,F401


class LastRoundScore(SndTimeline):
    def names(self, out):
        return ["3e" if m[:1] == b"\x3e" else self.name(m) for m in out]

    def test_a_win_6_2(self):          # the parent's timeline, default setting: unchanged
        super().test_a_win_6_2()

    def test_default_and_unknown_values_are_as_now(self):
        for val in (None, "c6", "C6", "later", 0):
            self.settings.pop("snd_last_round_score", None)
            if val is not None:
                self.settings["snd_last_round_score"] = val
            snd.S.update(phase="live", round=8, score={0: 2, 1: 5})
            self.assertEqual(self.names(snd._end_round(1, snd.REASON_KILL, 100.0)), ["3b 0c", "c6 score", "3b 0e"], val)

    def test_first(self):
        self.settings["snd_last_round_score"] = "first"
        self.clock[0] = 100.0
        seq = self.pump(snd._end_round(1, snd.REASON_KILL, 100.0))
        self.assertEqual([n for _t, n in seq], ["c6 score", "3b 0c", "3b 0e", "3b 10", "51"])
        self.assertAlmostEqual(self.at(seq, "3b 10"), snd.FINAL_SCREEN_SECONDS, delta=0.051)

    def test_none(self):
        self.settings["snd_last_round_score"] = "none"
        self.clock[0] = 100.0
        out = snd._end_round(1, snd.REASON_DEFUSE, 100.0)
        self.assertEqual(self.names(out), ["3e", "3b 0c", "3b 0e"])
        self.assertFalse(any(m[:1] == b"\xc6" for m in out))
        self.assertEqual(out[0][:5], b"\x3e\x01\x00\x26\x00")
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (2, 6))       # the rounds won, this one included
        self.assertEqual(snd.S["phase"], "finishing")
        seq = self.pump(out)
        self.assertEqual([n for _t, n in seq if n != "3e"], ["3b 0c", "3b 0e", "3b 10", "51"])

    def test_earlier_rounds_untouched(self):
        for val in ("first", "none"):
            self.settings["snd_last_round_score"] = val
            snd.S.update(phase="live", round=3, score={0: 2, 1: 3})
            self.assertEqual(self.names(snd._end_round(1, snd.REASON_KILL, 100.0)), ["3b 0c", "c6"], val)

    def test_official_end_off_ignores_it(self):
        self.settings.update(snd_official_match_end=False, snd_last_round_score="none")
        self.assertEqual(self.names(snd._end_round(1, snd.REASON_KILL, 100.0)), ["3b 0c", "c6"])


del SndTimeline   # its own tests run from its own module

if __name__ == "__main__":
    unittest.main()
