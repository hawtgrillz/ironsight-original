# SPDX-License-Identifier: AGPL-3.0-only
"""Cyborg: the last human gets the Last man standing banner (Nov 16).

A report banner_info.xml's banner 10 ("Last man standing", gfx0000427)
goes to the one human left once the first cyborg is out, once a match
("cyborg_last_man").
"""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import ctf, cyborg, login_flow, matchstate  # noqa: E402


class LastMan(unittest.TestCase):
    def setUp(self):
        self.saved = dict(cyborg.S)
        cyborg.reset(True)
        cyborg.S["first_at"] = 1.0
        matchstate.MATCH.players.clear()
        self.p = matchstate.Player(b"L" * 16, 4242, "last", 0x2201, 0)
        matchstate.MATCH.players[self.p.launch_id] = self.p
        self.pushed = []
        self.patches = [mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: self.pushed.append((p, msgs)))]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        matchstate.MATCH.players.clear()
        cyborg.S.clear()
        cyborg.S.update(self.saved)

    def test_the_last_human_gets_banner_10_once(self):
        humans = [("player", self.p.entity, ("pid", self.p.account_id))]
        login_flow._cyborg_last_man(humans)
        login_flow._cyborg_last_man(humans)
        self.assertEqual(len(self.pushed), 1)
        who, msgs = self.pushed[0]
        self.assertIs(who, self.p)
        self.assertEqual(msgs, [ctf.banner_msg(10, 4242)])
        self.assertEqual(msgs[0][:1], b"\x1f")
        self.assertEqual(struct.unpack_from("<HII", msgs[0], 1), (ctf.BANNER_SUBTYPE, 10, 4242))

    def test_two_humans_left_nothing(self):
        humans = [("player", self.p.entity, ("pid", 4242)), ("bot", 0x2301, ("bot", 1))]
        login_flow._cyborg_last_man(humans)
        self.assertEqual(self.pushed, [])
        self.assertFalse(cyborg.S.get("last_man"))

    def test_before_the_first_cyborg_nothing(self):
        cyborg.S["first_at"] = None
        login_flow._cyborg_last_man([("player", self.p.entity, ("pid", 4242))])
        self.assertEqual(self.pushed, [])

    def test_a_bot_left_last_gets_none(self):
        login_flow._cyborg_last_man([("bot", 0x2301, ("bot", 1))])
        self.assertEqual(self.pushed, [])
        self.assertTrue(cyborg.S.get("last_man"))

    def test_setting_off(self):
        real = login_flow.match_settings
        with mock.patch.object(login_flow, "match_settings", lambda: dict(real(), cyborg_last_man=False)):
            login_flow._cyborg_last_man([("player", self.p.entity, ("pid", 4242))])
        self.assertEqual(self.pushed, [])


if __name__ == "__main__":
    unittest.main()
