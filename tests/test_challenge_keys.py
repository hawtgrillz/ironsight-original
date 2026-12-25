# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 parity audit: challenges that could never count (the five Downtown
map wins, the two Mission challenges)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import progress  # noqa: E402


def challenge(action):
    return next(c for c in progress.data()["challenges"] if c.get("action") == action)


class ChallengeKeys(unittest.TestCase):
    def test_downtown_win_counts(self):
        c = challenge("downtown_win")
        self.assertEqual(progress._matches(c, "match", {"mode": 1, "map": 1021, "won": True}), 1)
        self.assertEqual(progress._matches(c, "match", {"mode": 1, "map": 1021, "won": False}), 0)
        self.assertEqual(progress._matches(c, "match", {"mode": 1, "map": 1001, "won": True}), 0)

    def test_mission_wins_count(self):
        for action, mode in (("epr_mode_win_count", 29), ("des_mode_win_count", 32)):
            with self.subTest(action):
                c = challenge(action)
                self.assertEqual(progress._matches(c, "match", {"mode": mode, "map": 1017, "won": True}), 1)
                self.assertEqual(progress._matches(c, "match", {"mode": 1, "map": 1017, "won": True}), 0)

    def test_every_map_win_challenge_has_its_map(self):
        keys = set(progress.MAP_KEYS.values())
        for c in progress.data()["challenges"]:
            a = c.get("action") or ""
            if a.endswith("_win") and not a.startswith(("rank_", "special_")):
                self.assertIn(a[:-4], keys, a)


if __name__ == "__main__":
    unittest.main()
