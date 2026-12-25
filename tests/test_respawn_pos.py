# SPDX-License-Identifier: AGPL-3.0-only
"""A respawned player is where the new life starts until their game reports a
state (Nov 15, Snowball: the server still had them where they had died, on the
box). login_flow._respawn_player, "respawn_pos_known"."""
from pathlib import Path
import struct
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


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RespawnPos(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        login_flow.bots._PLAYERS.clear()
        self.addCleanup(login_flow.bots._PLAYERS.clear)
        # the respawn renames the slot's entity (bots._RENAMED): others' tests
        # use that id (0x4B1) and must find it as it was
        renamed = dict(login_flow.bots._RENAMED)
        self.addCleanup(lambda: (login_flow.bots._RENAMED.clear(), login_flow.bots._RENAMED.update(renamed)))
        login_flow.bots._STATE["finished"] = False
        self.settings = dict(login_flow.match_settings())
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: self.settings
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"respawn-pos-a001", 9481)
        login_flow._match_mode[self.a.launch_id] = 1
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)

    def respawn(self):
        ent = self.pa.entity
        login_flow.bots._PLAYERS[ent].update(pos=[99999.0, 5.0, 99999.0], dead=True)
        self.a.pushed.clear()
        login_flow._respawn_everywhere(ent)
        p = matchstate.MATCH.by_launch(self.a.launch_id)
        own = next(m for m in self.a.pushed if m[:1] == b"\x8d")
        block = own[6:]
        tail = login_flow.bots.tail_len(block, len(block))
        at = list(struct.unpack_from("<3f", block, len(block) - tail + 8))
        return login_flow.bots._PLAYERS[p.entity]["pos"], at

    def test_the_new_life_is_at_its_spawn(self):
        pos, at = self.respawn()
        self.assertEqual(pos, at)

    def test_setting_off_the_old_place(self):
        self.settings["respawn_pos_known"] = False
        pos, at = self.respawn()
        self.assertEqual(pos, [99999.0, 5.0, 99999.0])


if __name__ == "__main__":
    unittest.main()
