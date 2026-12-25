# SPDX-License-Identifier: AGPL-3.0-only
"""the test server (progression off, every emblem free): the emblems a challenge
earns showed "Locked" and couldn't be put on, since no challenge was listed
as done (Oct 30: Fly Swatter)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class FreeCustomChallenges(unittest.TestCase):
    def records(self):
        out = {}
        for f in lf.free_custom_challenge_frames():
            self.assertEqual(f[:2], b"\xda\x6e")
            self.assertLessEqual(len(f), 8192)
            body = f[2:]
            self.assertEqual(len(body) % 24, 0)
            for i in range(0, len(body), 24):
                cid, count, done, claim = struct.unpack_from("<IIQQ", body, i)
                out[cid] = (count, done, claim)
        return out

    def test_fly_swatter_challenge_is_done(self):
        recs = self.records()
        self.assertIn(115, recs)                      # Drone Destroy III -> Fly Swatter (12055)
        count, done, _claim = recs[115]
        self.assertEqual(count, 40)
        self.assertGreater(done, 0)
        self.assertGreater(len(recs), 300)            # every emblem, title and dog tag a challenge earns

    def test_only_challenges_that_earn_a_profile_item(self):
        earn = lf.progress.data()["custom"]["earn"]
        wanted = {c for v in earn.values() for c in v}
        self.assertEqual(set(self.records()), wanted)

    def test_once_per_game(self):
        """Nov 2: the game files a finished record again each time
        it gets it, so a game launch gets them once; later lobbies an empty
        da 6e."""
        launch = b"\x7f" * 16
        lf._CHAL_KNOWN.pop(launch, None)
        self.addCleanup(lf._CHAL_KNOWN.pop, launch, None)
        first = lf.free_custom_challenge_frames(launch)
        self.assertGreater(sum(len(f) - 2 for f in first) // 24, 300)
        self.assertEqual(lf.free_custom_challenge_frames(launch), [b"\xda\x6e"])


if __name__ == "__main__":
    unittest.main()
