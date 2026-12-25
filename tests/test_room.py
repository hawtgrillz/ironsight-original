# SPDX-License-Identifier: AGPL-3.0-only
"""Quick Play waiting room countdown and map selection from chat."""

from pathlib import Path
import json
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow  # noqa: E402


class Session:
    account_id = 1
    launch_id = b"R" * 16

    def __init__(self):
        self.pushed = []

    def push(self, payload):
        self.pushed.append(payload)


class RoomTests(unittest.TestCase):
    def setUp(self):
        login_flow._QP.clear()                    # no countdown of another test's room to join
        self.tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"standby_seconds": 1, "admins": "all"}, self.tmp)
        self.tmp.close()
        login_flow.SETTINGS_PATH = self.tmp.name
        self.handler = login_flow.make_login_handler(None)

    def test_map_from_chat_and_start_after_countdown(self):
        s = Session()
        list(self.handler(s, Frame(0, b"\x2b\x00" + "/map dam".encode("utf-16le"))))
        self.assertEqual(login_flow.current_map(), 1009)
        out = list(self.handler(s, Frame(0, b"\x46")))
        self.assertEqual(out, [b"\x46\x01\x00\x00\x00"])
        time.sleep(1.4)
        self.assertEqual(len(s.pushed), 1)
        self.assertEqual(s.pushed[0][0], 0x50)
        self.assertIn((1009).to_bytes(4, "little"), s.pushed[0])

    def test_leaving_the_room_cancels_the_start(self):
        s = Session()
        list(self.handler(s, Frame(0, b"\x46")))
        list(self.handler(s, Frame(0, b"\x32")))
        time.sleep(1.4)
        self.assertEqual(s.pushed, [])


if __name__ == "__main__":
    unittest.main()


class RoomUserListTest(unittest.TestCase):
    def test_room_users_layout(self):
        from sightline_dev import login_flow
        msgs = login_flow.room_users("Zorv")
        self.assertEqual(msgs[0][0], 0x3D)
        self.assertEqual(msgs[1], b"\x38" + login_flow._wstr("Zorv"))
        # first record: name, clan, team, state, level ...
        b = msgs[0]
        n = b[1]
        self.assertEqual(b[2:2 + n].decode("utf-16-le"), "Zorv")
        o = 2 + n
        self.assertEqual(b[o], 0)          # empty clan
        self.assertEqual(b[o + 1:o + 3], bytes([1, 2]))  # EDEN, room master


class RoomBotCount(unittest.TestCase):
    """Nov 10, a player's report"""

    def count_bots(self, msgs):
        return msgs[0].count("[BOT] ".encode("utf-16-le"))

    def test_the_list_leaves_the_players_places(self):
        from unittest import mock
        from sightline_dev import login_flow as lf
        st = dict(lf.match_settings(), bots_per_team=6, team_cap=6, room_bots_as_match=True)
        with mock.patch.object(lf, "match_settings", lambda: st):
            self.assertEqual(self.count_bots(lf.room_users("Zorv", mode=1)), 11)          # TDM: 1 + 11 = 12
            self.assertEqual(self.count_bots(lf.room_users("Zorv", ["Zorv", "Rv"], mode=1)), 10)
            st["room_bots_as_match"] = False
            self.assertEqual(self.count_bots(lf.room_users("Zorv", mode=1)), 12)
