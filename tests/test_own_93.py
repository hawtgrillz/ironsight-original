# SPDX-License-Identifier: AGPL-3.0-only
"""The player's own FinishSetCharacter 93 only in answer to the client's 93
(Oct 26):
the opening passed on the recording's own 93 as well, so the game set the
character's weapons up twice on the first life and Quick Reload counted
twice."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)
AID = 5


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class OwnFinishSet(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = False

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved

    def own_93s(self, settings):
        login_flow.match_settings = lambda: dict({"map": 1017}, **settings)
        own = b"\x93" + struct.pack("<I", AID)
        return [m for m in login_flow.match_opening(AID, mode=1) if m == own]

    def test_not_in_the_opening(self):
        self.assertEqual(self.own_93s({}), [])

    def test_the_old_way_had_it(self):
        self.assertEqual(len(self.own_93s({"opening_own_93": True})), 1)

    def test_the_answer_to_the_client(self):
        class S:
            launch_id = b"\x01" * 16
            account_id = AID
        p = matchstate.Player(S.launch_id, AID, "p", 0x4000, 0, None)
        matchstate.MATCH.players[S.launch_id] = p
        login_flow.match_settings = lambda: {}
        self.assertEqual(login_flow.finish_set_character(S()), [b"\x93" + struct.pack("<I", AID)])


if __name__ == "__main__":
    unittest.main()
