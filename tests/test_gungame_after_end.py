# SPDX-License-Identifier: AGPL-3.0-only
"""A player queueing in just after a match ended gets a new match without the
players still on its results (Nov 15, Gun Game,
Observatory): they left the podium, queued at once and started with the old gun, and a player in
the new match stood frozen. The one still on the results was counted in:
the Gun Game went on from the old match's levels and that player was
announced into the new match ("finished_not_in_match")."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import gungame as gg, login_flow, matchstate  # noqa: E402
try:  # the round thread off while this module drives the match by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

REPLAY = Path(_REPLAY_17)
ENTER_GG = bytes.fromhex("770000000000000000370000000000")


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class AfterTheEnd(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        self.settings = dict(login_flow.match_settings(), gungame=True)
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: self.settings
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(gg.reset)
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        self.addCleanup(login_flow.bots._STATE.update, finished=False)
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"gg-after-end-a01", 9411)       # the one still on the results
        self.b = FakeSession(b"gg-after-end-b01", 9412)       # queued in at once
        for s in (self.a, self.b):
            login_flow._finished.discard(s.launch_id)
            login_flow._match_mode[s.launch_id] = 55
            self.addCleanup(login_flow._match_mode.pop, s.launch_id, None)
            self.addCleanup(login_flow._finished.discard, s.launch_id)
            self.addCleanup(login_flow._round_clock.pop, s.launch_id, None)
        list(self.handler(self.a, Frame(0, ENTER_GG)))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        login_flow._round_clock[self.a.launch_id] = 0.0
        # the match is decided: A won it and is on its podium
        self.key_a = login_flow.bots._stat_key(self.pa.entity)
        gg.S["points"][self.key_a] = gg.WIN_POINTS
        login_flow.bots._STATE["finished"] = True
        login_flow._finished.add(self.a.launch_id)
        self.a.pushed.clear()

    def a_shown(self, out):
        ent = struct.pack("<I", self.pa.entity)
        return any(m[:1] == b"\xaf" and ent in m for m in out)

    def first_gun(self, out):
        enter = next(m for m in out if m[:1] == b"\x77")
        d, _ = login_flow.parse_loadout_block(enter, 23)
        return [w[0][0] for w in d["weapons"][:4] if w]

    def test_a_new_match_without_the_one_on_the_results(self):
        out_b = list(self.handler(self.b, Frame(0, ENTER_GG)))
        self.assertFalse(self.a_shown(out_b))                       # nobody frozen in B's match
        self.assertEqual(self.a.pushed, [])                           # and B not in A's ended one
        self.assertEqual(gg.S["points"], {})                          # a new Gun Game
        self.assertEqual(self.first_gun(out_b), [gg.sets()[gg.S["set"]][0]["base"]])
        self.assertFalse(login_flow.bots._STATE["finished"])

    def test_setting_off_the_old_way(self):
        self.settings["finished_not_in_match"] = False
        out_b = list(self.handler(self.b, Frame(0, ENTER_GG)))
        self.assertTrue(self.a_shown(out_b))
        self.assertEqual(gg.S["points"].get(self.key_a), gg.WIN_POINTS)   # the old match's levels


if __name__ == "__main__":
    unittest.main()
