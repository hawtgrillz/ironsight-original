# SPDX-License-Identifier: AGPL-3.0-only
"""The map's RemoveStaticObject C0 goes out in the opening, before JoinGame."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class MapC0(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self._cm, self._ms = login_flow.current_map, login_flow.match_settings
        login_flow.current_map = lambda: 1015
        login_flow.match_settings = lambda: {"map": 1015}

    def tearDown(self):
        login_flow.current_map, login_flow.match_settings = self._cm, self._ms
        matchstate.MATCH.players.clear()

    def opening(self):
        s = FakeSession(b"M" * 16, 5)
        login_flow._match_mode[s.launch_id] = 1
        h = login_flow.make_login_handler(None)
        return list(h(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))

    def test_c0_before_join(self):
        out = self.opening()
        ops = [m[0] for m in out]
        self.assertIn(0xC0, ops)
        self.assertLess(ops.index(0xC0), ops.index(0x78))
        c0 = out[ops.index(0xC0)]
        self.assertEqual(int.from_bytes(c0[1:5], "little"), 55)       # Bio Lab: 55 objects
        self.assertEqual(len(c0), 5 + 55 * 12)

    def test_switch_off(self):
        login_flow.match_settings = lambda: {"map": 1015, "send_map_c0": False}
        self.assertNotIn(0xC0, [m[0] for m in self.opening()])


if __name__ == "__main__":
    unittest.main()
