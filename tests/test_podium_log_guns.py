# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player ('weird bot'): a bot on the podium held a gun with its sight backwards.
The podium log names each of the three's gun and its attachments, so the next one can be traced."""
import copy
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import bots, matchstate  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402


@unittest.skipUnless(os.path.exists(_REPLAY_17), "needs the recorded replay")
class PodiumGuns(unittest.TestCase):
    def setUp(self):
        saved = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        lf.REPLAY_PATH = _REPLAY_17
        saved_bots = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved_bots)))
        saved_players = dict(matchstate.MATCH.players)
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        matchstate.MATCH.players.clear()
        self.events = []
        log = lf._log_event
        self.addCleanup(setattr, lf, "_log_event", log)
        lf._log_event = lambda ev, **kw: self.events.append((ev, kw))

    def test_a_bot_s_gun_and_parts(self):
        d = copy.deepcopy(lf._recorded_block())
        d = lf._class_block(d, {"gun": 62, "item": 1234, "parts": [[11, 3005], None, [102, 3100], None, None]})
        bots._STATE["bots"].clear()
        bots._STATE["bots"][0x5001] = {"id": struct.pack("<I", 0x7701), "block": lf.build_loadout_block(d),
                                       "name": "Ava"}
        lf._log_podium(1, None)
        ev, kw = next(e for e in self.events if e[0] == "podium")
        row = next(r for r in kw["top"] if r["bot"])
        self.assertEqual(row["gun"], 62)
        self.assertEqual(row["parts"][:3], [11, None, 102])


if __name__ == "__main__":
    unittest.main()
