# SPDX-License-Identifier: AGPL-3.0-only
"""Clans (clans.py, login_flow clan_msg / clan_frames): create, the lobby's
clan data, invite and answer, leave and disband, expel, grades and a new
leader, Manage Clan, the notice, the clan tag. Off unless match_settings
"clans": true."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import clans  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

A, B, C = 31, 32, 33


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def w(text):
    return clans.wstr8(text, 128)


def create(name="Wolves", summary="hi", cond=0, mark=7):
    return b"\x6a\x00" + w(name) + w(summary) + struct.pack("<II", cond, mark)


def invite(name):
    return b"\x6a\x0f" + w(name)


def answer(cid, yes=1, name="Wolves"):
    return b"\x6a\x10" + struct.pack("<I", cid) + w(name) + bytes([yes])


def info_fields(m):
    """6a 00 / 02 read the way the game reads it (0x1402DB68C)."""
    o = 2
    cid = struct.unpack_from("<I", m, o)[0]
    name, o = clans.read_wstr8(m, o + 4)
    o += 4
    leader, o = clans.read_wstr8(m, o)
    exp, level, _x, _y, points, losses, wins, cond = struct.unpack_from("<IHHIIIII", m, o)
    o += 28
    summary, o = clans.read_wstr8(m, o)
    mark, created = struct.unpack_from("<IQ", m, o)
    assert o + 12 == len(m)
    return dict(id=cid, name=name, leader=leader, level=level, wins=wins, cond=cond,
                summary=summary, mark=mark, created=created)


def members(m):
    """6a 03 read the way the game reads it (0x1400EA0E0)."""
    cid, n = struct.unpack_from("<IH", m, 2)
    o, out = 8, []
    for _ in range(n):
        aid = struct.unpack_from("<I", m, o)[0]
        name, o = clans.read_wstr8(m, o + 4)
        grade, level, _a, seen, state, joined = struct.unpack_from("<IHIQIQ", m, o)
        o += 30 + 12
        out.append((aid, name, grade, state))
    assert o == len(m)
    return cid, out


class Base(unittest.TestCase):
    settings = {"clans": True}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.s = {a: S(a) for a in (A, B, C)}
        for name, value in (("_channel_sessions", lambda: list(self.s.values())),
                            ("match_settings", lambda: dict(self.settings)),
                            ("progress_state", lambda aid, cached_only=False: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.update({A: "Alpha", B: "Bravo", C: "Charlie"})

    def msg(self, aid, p):
        return lf.clan_msg(self.s[aid], p, lf._account_handle[aid])

    def made(self):
        out = self.msg(A, create())
        return info_fields(out[0])["id"]

    def joined(self, aid, cid):
        self.msg(A, invite(lf._account_handle[aid]))
        return self.msg(aid, answer(cid))


class Create(Base):
    def test_create_and_the_lobby_data(self):
        out = self.msg(A, create("Wolves", "We hunt", 1, 7))
        self.assertEqual(out[0][:2], b"\x6a\x00")
        f = info_fields(out[0])
        self.assertEqual((f["name"], f["leader"], f["summary"], f["cond"], f["mark"], f["level"]),
                         ("Wolves", "Alpha", "We hunt", 1, 7, 1))
        cid, ms = members(out[1])
        self.assertEqual((cid, ms), (f["id"], [(A, "Alpha", clans.GRADE_LEADER, clans.STATE_LOBBY)]))
        # the next login: 6a 02 and the members
        frames = lf.clan_frames(A, "Alpha")
        self.assertEqual([m[:2] for m in frames], [b"\x6a\x02", b"\x6a\x03"])
        self.assertEqual(info_fields(frames[0])["id"], f["id"])
        self.assertEqual(lf.clan_tag(A), "Wolves")
        self.assertEqual(lf.clan_frames(B, "Bravo"), [])

    def test_refusals(self):
        self.made()
        self.assertEqual(self.msg(A, create("Other")), [clans.game_message(clans.MSG_ALREADY_IN_CLAN)])
        self.assertEqual(self.msg(B, create("wolves")), [clans.game_message(clans.MSG_NAME_TAKEN, "wolves")])
        self.assertEqual(self.msg(B, create("ab")), [clans.game_message(clans.MSG_NAME_RULES)])
        self.assertEqual(self.msg(B, b"\x6a\x01"), [clans.game_message(clans.MSG_NOT_IN_CLAN)])

    def test_kept_on_disk(self):
        cid = self.made()
        clans.use_path(os.path.join(self.tmp, "clans.json"))     # read back
        self.assertEqual(clans.clan_of(A)["id"], cid)


class Search(Base):
    def test_search_list_reads_back(self):
        self.made()
        self.msg(B, create("Ravens", "caw"))
        out = self.msg(C, b"\x6a\x04" + w("") + struct.pack("<HH", 0, 0))
        m = out[0]
        self.assertEqual(m[:2], b"\x6a\x04")
        o, names = 2, []
        while True:                                   # read the way 0x1400EAFA0 does
            cid = struct.unpack_from("<I", m, o)[0]
            o += 4
            if cid == 0:
                break
            name, o = clans.read_wstr8(m, o)
            o += 4
            leader, o = clans.read_wstr8(m, o)
            o += struct.calcsize("<IHIIHHI")
            _summary, o = clans.read_wstr8(m, o)
            o += 12
            names.append((name, leader))
        self.assertEqual(o, len(m))
        self.assertEqual(sorted(names), [("Ravens", "Bravo"), ("Wolves", "Alpha")])
        out = self.msg(C, b"\x6a\x04" + w("rav") + struct.pack("<HH", 0, 0))
        self.assertIn("Ravens".encode("utf-16-le"), out[0])
        self.assertNotIn("Wolves".encode("utf-16-le"), out[0])


class Invite(Base):
    def test_invite_accept_and_the_others_hear(self):
        cid = self.made()
        self.assertEqual(self.msg(A, invite("bravo")), [])
        self.assertEqual(self.s[B].got, [clans.invite_msg(clans.get(cid))])
        out = self.msg(B, answer(cid))
        self.assertEqual([m[:2] for m in out], [b"\x6a\x02", b"\x6a\x03"])
        self.assertEqual(len(members(out[1])[1]), 2)
        self.assertEqual(self.s[A].got[-1][:2], b"\x6a\x0e")       # "Bravo has joined the Clan."
        self.assertIn("Bravo".encode("utf-16-le"), self.s[A].got[-1])

    def test_invite_refusals(self):
        cid = self.made()
        self.assertEqual(self.msg(A, invite("Nobody")), [clans.game_message(clans.MSG_NO_AGENT, "Nobody")])
        self.assertEqual(self.msg(B, invite("Charlie")), [clans.game_message(clans.MSG_NOT_IN_CLAN)])
        self.msg(A, invite("Bravo"))
        self.assertEqual(self.msg(A, invite("Bravo")), [clans.game_message(clans.MSG_ALREADY_INVITED)])
        self.assertEqual(self.msg(C, answer(cid)), [clans.game_message(clans.MSG_NO_INVITE)])
        self.assertEqual(self.msg(B, answer(cid, yes=0)), [])            # declined
        self.assertEqual(self.msg(B, answer(cid)), [clans.game_message(clans.MSG_NO_INVITE)])


class JoinFromSearch(Base):
    """Oct 27, a player's report. The Search Clan list's
    Join sends 6a 0e <clan> <clan name> (logged: 6a0e ea030000 + the clan's
    name, from a player in no clan); ours read it as an expel."""

    def join(self, cid, name="Wolves"):
        return b"\x6a\x0e" + struct.pack("<I", cid) + w(name)

    def test_join(self):
        cid = self.made()
        out = self.msg(C, self.join(cid))
        self.assertEqual([m[:2] for m in out], [b"\x6a\x02", b"\x6a\x03"])
        self.assertEqual(info_fields(out[0])["name"], "Wolves")
        self.assertEqual(sorted(a for a, *_ in members(out[1])[1]), [A, C])
        self.assertEqual(self.s[A].got[-1][:2], b"\x6a\x0e")        # "Charlie has joined the Clan."
        self.assertEqual(clans.clan_of(C)["id"], cid)

    def test_refusals(self):
        cid = self.made()
        self.assertEqual(self.msg(A, self.join(cid)), [clans.game_message(clans.MSG_ALREADY_IN_CLAN)])
        out = self.msg(C, self.join(cid + 50, "Nowhere"))
        self.assertEqual(len(out), 1)
        self.assertNotEqual(out[0][:2], b"\x6a\x02")
        self.assertIsNone(clans.clan_of(C))
        # by name when the id doesn't match
        self.assertEqual(self.msg(C, self.join(cid + 50, "wolves"))[0][:2], b"\x6a\x02")


class Members(Base):
    def setUp(self):
        super().setUp()
        self.cid = self.made()
        self.joined(B, self.cid)
        self.joined(C, self.cid)
        for s in self.s.values():
            s.got.clear()

    def test_leave_and_disband(self):
        # 6a 01 names who is out: the game clears its own clan only when it
        # is its player (Oct 25, the owner: ours sent 0, their game kept the clan)
        self.assertEqual(self.msg(C, b"\x6a\x01"), [b"\x6a\x01" + struct.pack("<II", self.cid, C)])
        self.assertEqual(self.s[A].got[-1], clans.out_msg(self.cid, C))      # C taken off A's list
        self.assertEqual(sorted(clans.get(self.cid)["members"]), [str(A), str(B)])
        self.assertEqual(self.msg(A, b"\x6a\x01"), [clans.out_msg(self.cid, A)])  # the leader: disband
        self.assertEqual(self.s[B].got[-1], clans.out_msg(self.cid, B))      # B is out too
        self.assertIsNone(clans.get(self.cid))
        self.assertEqual(self.msg(A, b"\x6a\x00" + w("NewClan") + w("") + bytes(8))[0][:2], b"\x6a\x00")

    def test_expel_needs_authority(self):
        p = b"\x6a\x0e" + struct.pack("<I", C) + w("Charlie")
        self.assertEqual(self.msg(B, p), [clans.game_message(clans.MSG_NO_AUTHORITY)])
        self.assertEqual(self.msg(A, p), [clans.out_msg(self.cid, C)])
        self.assertEqual(self.s[C].got[-1], clans.out_msg(self.cid, C))
        self.assertEqual(self.s[B].got[-1], clans.out_msg(self.cid, C))
        self.assertIsNone(clans.clan_of(C))

    def test_grades_and_a_new_leader(self):
        out = self.msg(A, b"\x6a\x0c" + struct.pack("<II", B, clans.GRADE_OFFICER))
        self.assertEqual(out, [clans.grade_msg(self.cid, B, clans.GRADE_OFFICER)])
        self.assertEqual(self.s[C].got[-1], out[0])
        # the hand-over: 6a 2c, sent by the "[transfer] clan leadership?" popup's Yes
        out = self.msg(A, b"\x6a\x2c" + struct.pack("<I", C))
        self.assertIn(clans.grade_msg(self.cid, C, clans.GRADE_LEADER), out)
        self.assertIn(clans.grade_msg(self.cid, A, clans.GRADE_OFFICER), out)
        self.assertEqual(clans.get(self.cid)["leader"], C)
        self.assertEqual(self.msg(A, b"\x6a\x0c" + struct.pack("<II", B, 0)),
                         [clans.game_message(clans.MSG_NO_AUTHORITY)])

    def test_kick_is_6a_11(self):
        # Nov 20, a player's report. The member menu's Kick sends
        # 6a 11 <u32 member> <wstr8 name> (0x14015BB60 case 4); it takes them out and leaves the leader as it was
        p = b"\x6a\x11" + struct.pack("<I", C) + w("Charlie")
        self.assertEqual(self.msg(B, p), [clans.game_message(clans.MSG_NO_AUTHORITY)])
        self.assertEqual(self.msg(A, p), [clans.out_msg(self.cid, C)])
        self.assertEqual(self.s[C].got[-1], clans.out_msg(self.cid, C))
        self.assertEqual(self.s[B].got[-1], clans.out_msg(self.cid, C))
        self.assertIsNone(clans.clan_of(C))
        clan = clans.get(self.cid)
        self.assertEqual(clan["leader"], A)
        self.assertEqual(clan["members"][str(A)]["grade"], clans.GRADE_LEADER)
        # an officer kicks members too, not the leader
        self.msg(A, b"\x6a\x0c" + struct.pack("<II", B, clans.GRADE_OFFICER))
        self.assertEqual(self.msg(B, b"\x6a\x11" + struct.pack("<I", A) + w("Alpha")),
                         [clans.game_message(clans.MSG_NO_AUTHORITY)])
        self.assertEqual(clans.get(self.cid)["leader"], A)

    def test_the_leader_fix_from_the_settings(self):
        # what the old reading did: C became the leader, A an officer
        clans.set_grade(A, C, clans.GRADE_LEADER)
        self.assertEqual(clans.get(self.cid)["leader"], C)
        self.settings = {"clans": True, "clan_leader_fixes": [{"id": "fix1", "clan": "wolves", "leader": "alpha"}]}
        saved = (set(lf._CLAN_FIXES_TRIED), dict(lf._CLAN_FIXES_LAST))
        self.addCleanup(lambda: (lf._CLAN_FIXES_TRIED.clear(), lf._CLAN_FIXES_TRIED.update(saved[0]),
                                 lf._CLAN_FIXES_LAST.clear(), lf._CLAN_FIXES_LAST.update(saved[1])))
        lf._CLAN_FIXES_TRIED.discard("fix1")
        lf._CLAN_FIXES_LAST.pop("fix1", None)
        lf.clan_frames(B, "Bravo")
        clan = clans.get(self.cid)
        self.assertEqual(clan["leader"], A)
        self.assertEqual(clan["members"][str(A)]["grade"], clans.GRADE_LEADER)
        self.assertEqual(clan["members"][str(C)]["grade"], clans.GRADE_MEMBER)
        self.assertIn(clans.grade_msg(self.cid, A, clans.GRADE_LEADER), self.s[B].got)
        # once only, even if the clan changes hands again later
        clans.set_grade(A, B, clans.GRADE_LEADER)
        lf._CLAN_FIXES_TRIED.discard("fix1")
        lf._CLAN_FIXES_LAST.pop("fix1", None)
        lf.clan_frames(C, "Charlie")
        self.assertEqual(clans.get(self.cid)["leader"], B)
        self.assertEqual(clans.fix_leader("Wolves", "Alpha", "fix1"), (None, "done"))
        self.assertEqual(clans.fix_leader("Nobody", "Alpha", "fix2"), (None, "no clan"))
        self.assertEqual(clans.fix_leader("Wolves", "Zed", "fix3"), (None, "no member"))

    def test_manage_and_notice(self):
        p = b"\x6a\x05" + w("Wolfpack") + struct.pack("<I", 2) + w("New summary") + struct.pack("<I", 9)
        out = self.msg(A, p)
        self.assertEqual(out[0][:2], b"\x6a\x05")
        # a new mark also goes as 6a 26 (the lobby's 6a 05 reader skips the mark)
        self.assertEqual(out[1:], [clans.mark_msg(9)])
        self.assertEqual(self.s[B].got[-2:], out)
        clan = clans.get(self.cid)
        self.assertEqual((clan["name"], clan["condition"], clan["summary"], clan["mark"]),
                         ("Wolfpack", 2, "New summary", 9))
        self.assertEqual(self.msg(B, p), [clans.game_message(clans.MSG_NO_AUTHORITY)])
        self.msg(B, b"\x6a\x06" + w("gg tonight"))
        self.assertIn("gg tonight".encode("utf-16-le"), self.s[C].got[-1])

    def test_online_state_and_disconnect(self):
        _cid, ms = members(lf.clan_frames(B, "Bravo")[1])
        self.assertEqual({a: st for a, _n, _g, st in ms}, {A: 1, B: 1, C: 1})
        self.assertEqual(self.s[A].got[-1], clans.state_msg(self.cid, B, clans.STATE_LOBBY))
        gone = self.s.pop(C)
        lf.on_disconnect(gone)
        self.assertEqual(self.s[A].got[-1], clans.state_msg(self.cid, C, clans.STATE_OFFLINE))

    def test_the_tag_in_the_party_panel(self):
        from sightline_dev import parties
        self.assertIn("Wolves".encode("utf-16-le"),
                      parties.member_msg("Bravo", B, 3, lf.clan_tag(B)))


class ClanBattle(Base):
    settings = {"clans": True, "custom_rooms": True, "bots_per_team": 0}

    def setUp(self):
        super().setUp()
        from sightline_dev import custom_rooms
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_custom_room import CREATE_TDM
        self.cr, self.create_tdm = custom_rooms, CREATE_TDM
        custom_rooms.reset()
        self.addCleanup(custom_rooms.reset)
        for name, value in (("set_map", lambda m: None), ("_live_match", lambda launch: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        for s in self.s.values():
            self.addCleanup(lf._match_mode.pop, s.launch_id, None)
            self.addCleanup(lf._rooms.pop, s.launch_id, None)
        self.wolves = self.made()                      # Alpha
        self.ravens = info_fields(self.msg(B, create("Ravens"))[0])["id"]   # Bravo
        lf._CLAN_BATTLES.clear()

    def room(self, *joiners):
        lf.create_room(self.s[A], self.create_tdm, "Alpha")
        rid = self.cr.room_of(A)["id"]
        for aid in joiners:
            lf.room_enter(self.s[aid], b"\x31" + struct.pack("<II", rid, 1) + b"\x00",
                          lambda a: b"\x50", lf._account_handle[aid])
        return rid

    def test_two_clans_play_each_other_and_the_result_counts(self):
        rid = self.room(B)
        lf.room_start(self.s[A], lambda a: b"\x50")
        room = self.cr.get(rid)
        self.assertEqual(room["teams"], {A: lf.ROOM_TEAM_EDEN, B: lf.ROOM_TEAM_NAF})
        self.assertTrue(any(b"\x2b" == m[:1] and "Wolves vs Ravens".encode("utf-16-le") in m
                            for m in self.s[B].got))

        class P:
            def __init__(self, aid):
                self.account_id, self.launch_id = aid, bytes([aid]) * 16
        lf._award_match(P(A), True)
        lf._award_match(P(A), True)                         # once per clan
        lf._award_match(P(B), False)
        self.assertEqual((clans.get(self.wolves)["wins"], clans.get(self.wolves)["losses"]), (1, 0))
        self.assertEqual((clans.get(self.ravens)["wins"], clans.get(self.ravens)["losses"]), (0, 1))

    def test_search_and_destroy_is_a_clan_battle_too(self):
        # Dec 17: the game's Clan Match was 5 v 5 with Search and Destroy Classic's rules (mode 59)
        rid = self.room(B)
        room = self.cr.get(rid)
        room["mode"] = 59
        self.assertEqual(lf._clan_battle_setup(room), {self.wolves: lf.ROOM_TEAM_EDEN, self.ravens: lf.ROOM_TEAM_NAF})

        class P:
            def __init__(self, aid):
                self.account_id, self.launch_id = aid, bytes([aid]) * 16
        lf._award_match(P(A), True)
        lf._award_match(P(B), False)
        self.assertEqual((clans.get(self.wolves)["wins"], clans.get(self.wolves)["points"]), (1, 20))
        self.assertEqual((clans.get(self.ravens)["losses"], clans.get(self.ravens)["points"]), (1, 0))

    def test_not_a_clan_battle(self):
        self.room(C)                                        # Charlie has no clan
        lf.room_start(self.s[A], lambda a: b"\x50")
        self.assertEqual(lf._CLAN_BATTLES, {})


class Off(Base):
    settings = {}

    def test_off_by_default(self):
        self.assertEqual(self.msg(A, create()), [])
        self.assertEqual(lf.clan_frames(A, "Alpha"), [])
        self.assertEqual(lf.clan_tag(A), "")


if __name__ == "__main__":
    unittest.main()
