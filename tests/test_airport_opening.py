# SPDX-License-Identifier: AGPL-3.0-only
"""Team Deathmatch on Airport has no bomb sites (Oct 23, the owner): the recorded opening is Search
and Destroy, so its trigger and object states are swapped for the official
TDM start's (01.rep)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)
BOMB_SITE = bytes.fromhex("0039490da2")


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class AirportOpening(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = False
        login_flow.match_settings = lambda: {"map": 1017}

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved

    def states(self, mode):
        return [m for m in login_flow.match_opening(5, mode=mode) if m[:1] in (b"\xc4", b"\xca")]

    def test_tdm_has_no_bomb_sites(self):
        for mode in (1, 2):
            got = self.states(mode)
            self.assertTrue(got)
            self.assertFalse(any(BOMB_SITE in m for m in got), mode)
            self.assertEqual(sorted(len(m) for m in got), [399, 2259, 4749])

    def test_free_for_all_gets_no_team_score(self):
        # official: no UpdateTeamScore 3e in Free For All (0 in 35
        # recordings); Team Deathmatch one at EnterGame
        ops = lambda mode: [m[:1] for m in login_flow.match_opening(5, mode=mode)]
        self.assertIn(b"\x3e", ops(1))
        self.assertNotIn(b"\x3e", ops(2))
        self.assertNotIn(b"\x3e", ops(71))

    def test_search_and_destroy_keeps_them(self):
        got = self.states(5)
        self.assertTrue(any(BOMB_SITE in m for m in got))


if __name__ == "__main__":
    unittest.main()
