# SPDX-License-Identifier: AGPL-3.0-only
"""A clan's "who may join" (Dec 18): Join from Search Clan follows the clan's
condition (0 Open, 1 / 2 / 3 Level 10 / 30 / 50, 4 Invitation Only) with the game's own refusals, GameMessage 0x73
"Failed to join the Clan: level requirement not met." and 0x74 + the clan's name "[%s] is private." An invitation
joins whatever the condition; a level this server doesn't know yet doesn't stop a join."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import clans  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_clans import A, C, Base, answer, create, info_fields, invite, w  # noqa: E402


class JoinConditions(Base):
    def made_with(self, cond):
        out = self.msg(A, create("Wolves", "hi", cond, 7))
        return info_fields(out[0])["id"]

    def join(self, cid, name="Wolves"):
        return b"\x6a\x0e" + struct.pack("<I", cid) + w(name)

    def at_level(self, level):
        self.addCleanup(setattr, lf, "_known_level", lf._known_level)
        lf._known_level = lambda aid: level

    def test_open_lets_anyone_in(self):
        self.at_level(1)
        cid = self.made_with(0)
        self.assertEqual(self.msg(C, self.join(cid))[0][:2], b"\x6a\x02")

    def test_level_30_clan(self):
        cid = self.made_with(2)
        self.at_level(29)
        self.assertEqual(self.msg(C, self.join(cid)), [clans.game_message(clans.MSG_LEVEL_TOO_LOW)])
        self.assertIsNone(clans.clan_of(C))
        lf._known_level = lambda aid: 30
        self.assertEqual(self.msg(C, self.join(cid))[0][:2], b"\x6a\x02")

    def test_invitation_only(self):
        cid = self.made_with(4)
        self.at_level(80)
        self.assertEqual(self.msg(C, self.join(cid)), [clans.game_message(clans.MSG_PRIVATE, "Wolves")])
        self.assertEqual(clans.game_message(clans.MSG_PRIVATE, "Wolves"), b"\x1f\x74\x00" + clans.wstr8("Wolves"))
        # an invitation still gets in
        self.msg(A, invite(lf._account_handle[C]))
        self.assertEqual(self.msg(C, answer(cid))[0][:2], b"\x6a\x02")

    def test_unknown_level_is_not_refused(self):
        cid = self.made_with(3)
        self.at_level(None)
        self.assertEqual(self.msg(C, self.join(cid))[0][:2], b"\x6a\x02")

    def test_full_names_the_clan(self):
        cid = self.made_with(0)
        self.addCleanup(setattr, clans, "MAX_MEMBERS", clans.MAX_MEMBERS)
        clans.MAX_MEMBERS = 1
        self.assertEqual(self.msg(C, self.join(cid)), [clans.game_message(clans.MSG_FULL, "Wolves")])

    def test_switch_off(self):
        self.settings = dict(self.settings, clan_join_conditions=False)      # (not the shared class dict)
        cid = self.made_with(4)
        self.assertEqual(self.msg(C, self.join(cid))[0][:2], b"\x6a\x02")


if __name__ == "__main__":
    unittest.main()
