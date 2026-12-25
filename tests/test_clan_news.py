# SPDX-License-Identifier: AGPL-3.0-only
"""Read from ironsight.exe: the Clan screen's news list (6a 07, match_settings
"clan_news"), the clan's Clan Match place and numbers (6a 02 +0x50, 6a 1c), and the clan mark (6a 26, the
picker's marks, match_settings "clan_mark_check")."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import clans  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

A, B, C = 41, 42, 43


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def w(text):
    return clans.wstr8(text, 128)


def news(m):
    """6a 07 read the way the game reads it (0x1400ebb20): u32 clan, u8 add, then records to the end."""
    assert m[:2] == b"\x6a\x07"
    cid, add = struct.unpack_from("<IB", m, 2)
    o, out = 7, []
    while o < len(m):
        kind, value = struct.unpack_from("<II", m, o)
        n = m[o + 8]
        assert n < 0x204                                  # the reader's limit (0x102 wide characters)
        text = m[o + 9:o + 9 + n].decode("utf-16-le")
        when = struct.unpack_from("<Q", m, o + 9 + n)[0]
        o += 9 + n + 8
        out.append((kind, value, text, when))
    assert o == len(m)
    return cid, add, out


def place_of_info(m):
    """6a 02's u32 at clan +0x50 (after exp, level, the u16)."""
    o = 6
    _name, o = clans.read_wstr8(m, o)
    _leader, o = clans.read_wstr8(m, o + 4)
    return struct.unpack_from("<IHHI", m, o)[3]


class Base(unittest.TestCase):
    settings = {"clans": True, "clan_news": True}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.s = {a: S(a) for a in (A, B, C)}
        self.settings = dict(type(self).settings)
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

    def clan(self, mark=8001):
        out = self.msg(A, b"\x6a\x00" + w("Wolves") + w("hi") + struct.pack("<II", 0, mark))
        cid = struct.unpack_from("<I", out[0], 2)[0]
        for aid in (B, C):
            self.msg(A, b"\x6a\x0f" + w(lf._account_handle[aid]))
            self.msg(aid, b"\x6a\x10" + struct.pack("<I", cid) + w("Wolves") + b"\x01")
        for s in self.s.values():
            s.got.clear()
        return cid

    def kinds(self, cid):
        return [(k, v, t) for k, v, t, _w in clans.get(cid).get("news", [])]


class TheList(Base):
    def test_layout_as_the_game_reads_it(self):
        cid = self.clan()
        c = clans.get(cid)
        got_cid, add, items = news(clans.news_msg(c))
        self.assertEqual((got_cid, add), (cid, 0))
        self.assertEqual([(k, t) for k, _v, t, _w in items], [(0, "Bravo"), (0, "Charlie")])
        self.assertTrue(all(abs(w_ - items[0][3]) < 60 for *_x, w_ in items))
        self.assertEqual(news(clans.news_msg(c, append=True, items=[[17, 1, "vs X", 5]]))[1:],
                         (1, [(17, 1, "vs X", 5)]))

    def test_changes_are_news(self):
        cid = self.clan()
        self.msg(A, b"\x6a\x0c" + struct.pack("<II", B, clans.GRADE_OFFICER))
        self.msg(A, b"\x6a\x05" + w("Wolfpack") + struct.pack("<I", 4) + w("new") + struct.pack("<I", 8002))
        self.msg(A, b"\x6a\x05" + w("Wolfpack") + struct.pack("<I", 4) + w("new") + struct.pack("<I", 8002))
        self.msg(A, b"\x6a\x11" + struct.pack("<I", C) + w("Charlie"))
        self.msg(A, b"\x6a\x2c" + struct.pack("<I", B))
        self.msg(A, b"\x6a\x01")                          # Alpha (no longer the leader) leaves
        self.assertEqual(self.kinds(cid)[2:], [
            (clans.NEWS_GRADE, 1, "Bravo"),
            (clans.NEWS_NAME, 0, "Wolfpack"), (clans.NEWS_SUMMARY, 0, ""), (clans.NEWS_CONDITION, 4, ""),
            (clans.NEWS_MARK, 0, ""),                     # the same Manage Clan again: nothing new
            (clans.NEWS_EXPELLED, 0, "Charlie"),
            (clans.NEWS_LEADER, 0, "Bravo"),
            (clans.NEWS_LEFT, 0, "Alpha")])

    def test_last_fifty_kept(self):
        cid = self.clan()
        for i in range(60):
            clans.update(A, summary="s%d" % i)
        items = clans.get(cid)["news"]
        self.assertEqual(len(items), clans.NEWS_MAX)
        self.assertEqual(len(news(clans.news_msg(clans.get(cid)))[2]), 50)

    def test_clan_match_line(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        b, _ = clans.create(2, "Bravo", "BBBB")
        clans.add_result(a["id"], True, 0, vs_clan=b["id"])
        clans.add_result(b["id"], False, 0, vs_clan=a["id"])
        clans.add_result(a["id"], True, 0)                # no other clan given: no line
        self.assertEqual(self.kinds(a["id"]), [(clans.NEWS_CLAN_MATCH, clans.NEWS_WIN, "vs BBBB")])
        self.assertEqual(self.kinds(b["id"]), [(clans.NEWS_CLAN_MATCH, clans.NEWS_LOSS, "vs AAAA")])


class Sending(Base):
    def test_lobby_data_carries_it(self):
        cid = self.clan()
        out = lf.clan_frames(B, "Bravo")
        self.assertEqual([m[:2] for m in out], [b"\x6a\x02", b"\x6a\x03", b"\x6a\x07"])
        self.assertEqual(len(news(out[2])[2]), 2)
        self.settings["clan_news"] = False
        self.assertEqual([m[:2] for m in lf.clan_frames(B, "Bravo")], [b"\x6a\x02", b"\x6a\x03"])
        self.assertTrue(cid)

    def test_a_change_goes_to_the_members_online(self):
        self.clan()
        self.msg(C, b"\x6a\x01")
        _cid, add, items = news(self.s[A].got[-1])
        self.assertEqual((add, items[-1][:3]), (0, (clans.NEWS_LEFT, 0, "Charlie")))
        self.assertEqual(self.s[B].got[-1], self.s[A].got[-1])

    def test_off_sends_no_news(self):
        self.settings["clan_news"] = False
        self.clan()
        self.msg(C, b"\x6a\x01")
        self.assertFalse(any(m[:2] == b"\x6a\x07" for s in self.s.values() for m in s.got))


class ClanMatch(Base):
    def battle(self, won=True):
        a = clans.clan_of(A)
        other, _ = clans.create(99, "Foxes", "FOXX")
        with mock.patch.object(lf, "rooms_on", lambda: True), \
                mock.patch.object(lf.custom_rooms, "room_of", lambda aid: {"id": 9}), \
                mock.patch.dict(lf._CLAN_BATTLES, {9: {"teams": {str(a["id"]): 1, str(other["id"]): 0},
                                                       "done": []}}):
            lf._clan_battle_result(A, won)
        return a["id"], other["id"]

    def test_the_battle_end(self):
        self.clan()
        cid, _other = self.battle(True)
        got = self.s[B].got
        self.assertEqual(got[-2], b"\x6a\x1c" + struct.pack("<IIIII", cid, 1, clans.CLAN_WIN, 0, 1))
        self.assertEqual(news(got[-1])[2][-1][:3], (clans.NEWS_CLAN_MATCH, clans.NEWS_WIN, "vs FOXX"))
        # the lobby's 6a 02 carries the place for the Clan Match tab's own row
        self.assertEqual(place_of_info(lf.clan_frames(A, "Alpha")[0]), 1)

    def test_news_off_still_sends_the_numbers(self):
        self.settings["clan_news"] = False
        self.clan()
        cid, _other = self.battle(False)
        self.assertEqual(self.s[B].got, [b"\x6a\x1c" + struct.pack("<IIIII", cid, 1, 0, 1, 0)])
        self.assertEqual(clans.get(cid).get("news", [])[2:], [])

    def test_no_battle_no_place(self):
        self.clan()
        self.assertEqual(place_of_info(lf.clan_frames(A, "Alpha")[0]), 0)


class Marks(Base):
    def test_the_pickers_marks(self):
        self.assertTrue(clans.mark_ok(8001) and clans.mark_ok(8050))
        self.assertFalse(clans.mark_ok(8051) or clans.mark_ok(7) or clans.mark_ok("x"))
        self.assertTrue(clans.mark_ok(8054, current=8054))       # a unique mark the clan already has

    def test_manage_sends_6a26_when_the_mark_changes(self):
        self.clan()
        out = self.msg(A, b"\x6a\x05" + w("Wolves") + struct.pack("<I", 0) + w("hi") + struct.pack("<I", 8010))
        self.assertEqual(out[1], b"\x6a\x26" + struct.pack("<I", 8010))
        self.assertEqual(self.s[B].got[:2], out)
        out = self.msg(A, b"\x6a\x05" + w("Wolves") + struct.pack("<I", 0) + w("hey") + struct.pack("<I", 8010))
        self.assertEqual(len(out), 1)                    # the same mark: no 6a 26

    def test_check_off_by_default(self):
        cid = self.clan(mark=8055)
        self.assertEqual(clans.get(cid)["mark"], 8055)

    def test_check_on(self):
        self.settings["clan_mark_check"] = True
        cid = self.clan(mark=8055)
        self.assertEqual(clans.get(cid)["mark"], 8001)   # not offered by the picker: the first one
        self.msg(A, b"\x6a\x05" + w("Wolves") + struct.pack("<I", 0) + w("hi") + struct.pack("<I", 9999))
        self.assertEqual(clans.get(cid)["mark"], 8001)   # kept
        clans.update(A, mark=8056)                       # given by hand (data/clans.json)
        out = self.msg(A, b"\x6a\x05" + w("Wolves") + struct.pack("<I", 0) + w("x") + struct.pack("<I", 8056))
        self.assertEqual(len(out), 1)
        self.assertEqual(clans.get(cid)["mark"], 8056)   # its own unique mark stays allowed


if __name__ == "__main__":
    unittest.main()
