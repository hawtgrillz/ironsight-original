# SPDX-License-Identifier: AGPL-3.0-only
"""The results' stats block carries the match's ContributionPoint numbers
(Nov 12: Secure Point's capture value went to 0 on the Tab
board once the results came)."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf  # noqa: E402

PID = 0x7E0901


class ResultBlock(unittest.TestCase):
    def setUp(self):
        key = ("pid", PID)
        saved = bots._STATS.get(key)
        self.addCleanup(lambda: bots._STATS.pop(key, None) if saved is None else bots._STATS.__setitem__(key, saved))
        bots._STATS[key] = {"kills": 7, "deaths": 3, "assists": 2, "score": 940, "objective": 130,
                            "recovers": 1, "captures": 2, "trinitium": 5}

    def test_objective_returns_and_captures_go_where_the_ad_put_them(self):
        rec = lf._result_record(PID, "x")
        self.assertEqual(struct.unpack_from("<I", rec, 0)[0], PID)
        stats = rec[4:4 + 0x5B]
        self.assertEqual(struct.unpack_from("<HHH", stats, 0), (7, 3, 2))
        self.assertEqual(struct.unpack_from("<H", stats, 0x3E)[0], 940)
        self.assertEqual(struct.unpack_from("<I", stats, 0x42)[0], 130)       # +0xCBC
        self.assertEqual(struct.unpack_from("<I", stats, 0x52)[0], 1)         # +0xCCC
        self.assertEqual(struct.unpack_from("<I", stats, 0x56)[0], 2)         # +0xCD0
        self.assertEqual(struct.unpack_from("<I", stats, 0x46)[0], 5)         # +0xCC0 (Takeover)

    def test_takeover_credits_the_toucher(self):
        m = lf._takeover_score_msg(PID, 1)
        self.assertEqual(len(m), 25)
        self.assertEqual(struct.unpack_from("<II", m, 17), (PID, 1))
        self.assertEqual(lf._takeover_score_msg()[17:], bytes(8))
        ad = bots.contribution.__doc__                                       # the same fields as the ad
        self.assertIn("objective", ad)


if __name__ == "__main__":
    unittest.main()
