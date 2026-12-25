# SPDX-License-Identifier: AGPL-3.0-only
"""Supporters & GM Robot Destruction is kept off the achievements list
(the owner's pick, Nov 6: nobody can wear the GM or Supporters robot here)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress  # noqa: E402


class HiddenChallenges(unittest.TestCase):
    def test_the_supporters_robot_chain_is_not_listed(self):
        chal = progress.data()["_challenges"]
        hidden = {i for i, c in chal.items() if c.get("action") == "kill_gm_support_robot"}
        self.assertEqual(len(hidden), 5)
        active = set(progress.active_challenges({"challenges": {"done": []}}))
        self.assertFalse(active & hidden)
        # the robot chains that can be done stay
        self.assertTrue(any(chal[i].get("action") == "kill_robot" for i in active))
        # not even after the step before it in a chain is done
        done = [i for i in hidden if chal[i]["basic"]]
        active = set(progress.active_challenges({"challenges": {"done": done}}))
        self.assertFalse(active & hidden)


if __name__ == "__main__":
    unittest.main()
