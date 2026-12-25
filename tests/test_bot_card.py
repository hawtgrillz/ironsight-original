# SPDX-License-Identifier: AGPL-3.0-only
"""Bots wear the default emblem, title and dog tag and no charms (Nov 15; the medal on the Killed By
card is the killer's charm). login_flow._plain_card / _setup_bots,
"bots_plain_card"."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class PlainCard(unittest.TestCase):
    def test_the_block(self):
        charm = (232, 32150, 0)
        d = {"x2": [(322, None, 5), (10309, None, 6), (20040, None, 7)],
             "weapons": [[(112, 30527, 9), 1, [(19, 23073, 0), (37, 3031, 0), None, charm, None]],
                         None, [(220, 5001, 1), 0, []]]}
        out = login_flow._plain_card(d)
        self.assertEqual(out["x2"], [None, None, None])
        self.assertEqual(out["weapons"][0][2], [(19, 23073, 0), (37, 3031, 0), None, None, None])
        self.assertEqual(out["weapons"][2], [(220, 5001, 1), 0, []])


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.settings = dict(login_flow.match_settings())
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: self.settings
        self.a = FakeSession(b"bot-card-a000001", 9491)
        login_flow._match_mode[self.a.launch_id] = 1
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)

    def blocks(self):
        handler = login_flow.make_login_handler(None)
        list(handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(bots)
        return [login_flow.parse_loadout_block(b["block"], 0)[0] for b in bots.values() if b.get("block")]

    def charms(self, d):
        return [r for w in d["weapons"] if w and w[1] == 1 for r in w[2]
                if r is not None and r[0] in login_flow.CHARM_ATTACHMENTS]

    def test_every_bot(self):
        for d in self.blocks():
            self.assertEqual(d["x2"], [None, None, None])
            self.assertEqual(self.charms(d), [])

    def test_setting_off_as_recorded(self):
        self.settings["bots_plain_card"] = False
        ds = self.blocks()
        self.assertTrue(any(any(r is not None for r in d["x2"]) for d in ds))


if __name__ == "__main__":
    unittest.main()
