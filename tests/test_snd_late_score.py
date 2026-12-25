# SPDX-License-Identifier: AGPL-3.0-only
"""A player joining Search and Destroy under way gets the rounds won (Oct 31: 0:0 at the top of their screen in the last round)."""
import struct
import unittest

from sightline_dev import snd
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401


class LateScore(unittest.TestCase):
    def setUp(self):
        self.saved = dict(snd.S)
        self.addCleanup(lambda: (snd.S.clear(), snd.S.update(self.saved)))

    def test_rounds_won(self):
        snd.S["score"] = {0: 4, 1: 7}
        m = snd.score_msg()
        self.assertEqual(len(m), 25)                       # as the official S&D 3e
        self.assertEqual(m[:5], bytes.fromhex("3e01002600"))
        self.assertEqual(struct.unpack_from("<II", m, 5), (4, 7))

    def test_no_score_yet(self):
        snd.S.pop("score", None)
        self.assertEqual(struct.unpack_from("<II", snd.score_msg(), 5), (0, 0))


if __name__ == "__main__":
    unittest.main()
