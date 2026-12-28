# SPDX-License-Identifier: AGPL-3.0-only
"""UserInfo 6c 4d, the game's "Storage entries seen" notice, gets no answer
(Nov 10, players): the "6c" catch-all answered it with
EnterLobby, and a match's rewards fill Storage (dd 03) during the
end-of-match highlight, so the lobby's menus came up over it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sightline_dev import login_flow as lf  # noqa: E402
from ironsight_retail.protocol import Frame  # noqa: E402


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class StorageSeen(unittest.TestCase):
    def setUp(self):
        saved = lf.enter_lobby_reply
        self.addCleanup(setattr, lf, "enter_lobby_reply", saved)
        lf.enter_lobby_reply = lambda session: [b"\x2e"]      # what the lobby would answer
        self.handler = lf.make_login_handler(None)
        self.me = FakeSession(b"S" * 16, 31)

    def test_no_enter_lobby_for_the_storage_notice(self):
        out = [bytes(m) for m in self.handler(self.me, Frame(0, b"\x6c\x4d"))]
        self.assertFalse([m for m in out if m[:1] == b"\x2e"], out)
        # the catch-all still answers the others with EnterLobby
        other = [bytes(m) for m in self.handler(self.me, Frame(0, b"\x6c\x4e"))]
        self.assertTrue([m for m in other if m[:1] == b"\x2e"], other)

    def test_other_user_info_requests_unchanged(self):
        with open(lf.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('"6c": lambda s, p: enter_lobby_reply(s)', src)
        self.assertIn('"6c4d": lambda s, p: storage_shown(s)', src)


if __name__ == "__main__":
    unittest.main()
