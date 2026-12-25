# SPDX-License-Identifier: AGPL-3.0-only
"""Friends (friends.py, login_flow friend_msg / friend_frames; Oct 29, the owner): the lists at the lobby, Add Friend
and its answer, Remove Friend, friend chat, presence. The messages are read
back the way ironsight.exe reads them (lobby parser 0x1402df790)."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import friends  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import shared  # noqa: E402

A, B, C = 41, 42, 43


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def wstr(p, o, cap):
    """The game's wstr8 read (0x1404a8120): u8 byte length, then UTF-16."""
    n = p[o]
    assert n <= cap, (n, cap)
    return p[o + 1:o + 1 + n].decode("utf-16-le"), o + 1 + n


def read_record(p, o):
    """A friend record (0x61 / 0x5f): name (33), u32 id, u16 level, u64 seen, clan (66)."""
    name, o = wstr(p, o, 33)
    aid, level, seen = struct.unpack_from("<IHQ", p, o)
    clan, o = wstr(p, o + 14, 66)
    return dict(name=name, id=aid, level=level, seen=seen, clan=clan), o


def read_list(m):
    assert m[0] == 0x61
    n = struct.unpack_from("<H", m, 1)[0]
    o, out = 3, []
    for _ in range(n):
        r, o = read_record(m, o)
        out.append(r)
    assert o == len(m)
    return out


def read_requests(m):
    assert m[0] == 0x63
    n = struct.unpack_from("<H", m, 1)[0]
    o, out = 3, []
    for _ in range(n):
        aid = struct.unpack_from("<I", m, o)[0]
        name, o = wstr(m, o + 4, 402)
        t = struct.unpack_from("<Q", m, o)[0]
        clan, o = wstr(m, o + 8, 66)
        out.append((aid, name, t, clan))
    assert o == len(m)
    return out


def read_added(m):
    """ResponseAddFriend for an add: the lobby parser's part (code, record,
    u32 state), then the scene's (u16 code, wstr8 name, u32 id)."""
    assert m[0] == 0x5F
    code = struct.unpack_from("<H", m, 1)[0]
    rec, o = read_record(m, 3)
    state = struct.unpack_from("<I", m, o)[0]
    code2 = struct.unpack_from("<H", m, o + 4)[0]
    name, o = wstr(m, o + 6, 0x192)
    aid = struct.unpack_from("<I", m, o)[0]
    assert o + 4 == len(m)
    # the scene reading from the start instead gets the same answer
    assert (struct.unpack_from("<H", m, 1)[0], rec["name"], rec["id"]) == (code2, name, aid)
    return code, rec, state


def lines(msgs):
    out = []
    for m in msgs:
        if m[:1] == b"\x2b":
            n1 = m[2]
            o = 3 + n1
            out.append(m[o + 1:o + 1 + m[o]].decode("utf-16le"))
    return " | ".join(out)


class Base(unittest.TestCase):
    settings = {"friends": True}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        friends.use_path(os.path.join(self.tmp, "friends.json"))
        self.addCleanup(friends.use_path, None)
        saved_remote = shared.remote()
        shared.set_remote(None)
        self.addCleanup(shared.set_remote, saved_remote)
        self.s = {a: S(a) for a in (A, B, C)}
        self.online = {A, B, C}
        for name, value in (("_channel_sessions", lambda: [self.s[a] for a in sorted(self.online)]),
                            ("match_settings", lambda: dict(self.settings)),
                            ("progress_state", lambda aid, cached_only=False, fresh=False: None),
                            ("is_banned", lambda aid, handle=None: False)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.update({A: "Alpha", B: "Bravo", C: "Charlie"})
        for a in (A, B, C):
            friends.note(a, name=lf._account_handle[a], level=5, state=friends.STATE_LOBBY, region="nae")

    def msg(self, aid, p):
        return lf.friend_msg(self.s[aid], p, lambda s: lf._account_handle[s.account_id])

    def add(self, aid, name):
        return self.msg(aid, b"\x65" + friends.wstr8(name))

    def answer(self, aid, other, yes=True):
        code = friends.ACCEPT if yes else friends.DECLINE
        return self.msg(aid, b"\x5f" + struct.pack("<HI", code, other) + friends.wstr8("x"))

    def befriend(self, a, b):
        self.add(a, lf._account_handle[b])
        self.answer(b, a)
        for x in self.s.values():
            x.got.clear()


class Requests(Base):
    def test_ask_and_accept(self):
        self.assertEqual(self.add(A, "bravo"), [])                 # names match case-blind
        (m,) = self.s[B].got
        self.assertEqual(m[0], 0x65)
        aid = struct.unpack_from("<I", m, 1)[0]
        name, o = wstr(m, 5, 33)
        t = struct.unpack_from("<Q", m, o)[0]
        clan, o = wstr(m, o + 8, 66)
        self.assertEqual((aid, name, clan, o), (A, "Alpha", "", len(m)))
        self.assertGreater(t, 0)
        # Bravo's lobby lists the request
        frames = lf.friend_frames(B)
        reqs = [read_requests(f) for f in frames if f[0] == 0x63][0]
        self.assertEqual([(r[0], r[1]) for r in reqs], [(A, "Alpha")])
        self.s[B].got.clear()
        out = self.answer(B, A)
        code, rec, state = read_added(out[0])
        # the level filed for Alpha (5): no progression here, and an unknown
        # level no longer files 1 over it (Nov 5: a level 31 friend
        # showed rank 1 in the Messenger)
        self.assertEqual((code, rec["name"], rec["id"], rec["level"], state),
                         (friends.RESULT_ADDED, "Alpha", A, 5, friends.STATE_LOBBY))
        (m,) = self.s[A].got
        code, rec, state = read_added(m)
        self.assertEqual((code, rec["name"], rec["id"]), (friends.RESULT_ACCEPTED, "Bravo", B))
        self.assertEqual(friends.friends_of(A), [B])
        self.assertEqual(friends.friends_of(B), [A])
        self.assertEqual(read_requests([f for f in lf.friend_frames(B) if f[0] == 0x63][0]), [])

    def test_decline(self):
        self.add(A, "Bravo")
        self.assertEqual(self.answer(B, A, yes=False), [])
        self.assertIn("Bravo declined your friend request", lines(self.s[A].got))
        self.assertEqual(friends.friends_of(A), [])
        self.assertEqual(self.answer(B, A), [])                     # nothing left to accept

    def test_both_ask(self):
        self.add(A, "Bravo")
        out = self.add(B, "Alpha")
        self.assertEqual(read_added(out[0])[0], friends.RESULT_ADDED)
        self.assertIn("You and Alpha are friends now", lines(out))
        self.assertEqual(read_added(self.s[A].got[-1])[0], friends.RESULT_ACCEPTED)
        self.assertEqual(friends.friends_of(A), [B])

    def test_refusals(self):
        self.assertEqual(self.add(A, "Nobody"), [friends.game_message(friends.MSG_NO_AGENT, "Nobody")])
        self.assertEqual(self.add(A, "Alpha"), [friends.game_message(friends.MSG_SELF, "Alpha")])
        self.add(A, "Bravo")
        self.assertIn("still waiting", lines(self.add(A, "Bravo")))
        self.answer(B, A)
        self.assertEqual(self.add(A, "Bravo"), [friends.game_message(friends.MSG_ALREADY, "Bravo")])

    def test_full(self):
        saved = friends.MAX_FRIENDS
        friends.MAX_FRIENDS = 1
        self.addCleanup(setattr, friends, "MAX_FRIENDS", saved)
        self.befriend(A, B)
        self.assertIn("friend list is full", lines(self.add(A, "Charlie")))
        self.add(C, "Alpha")
        self.assertIn("friend list is full", lines(self.answer(A, C)))

    def test_requests_expire(self):
        friends.request(A, B, now=1000.0)
        self.assertEqual(friends.view(B, now=1000.0 + 86400)["requests"][0]["id"], A)
        self.assertEqual(friends.view(B, now=1000.0 + (friends.REQUEST_DAYS + 1) * 86400)["requests"], [])

    def test_kept_on_disk(self):
        self.befriend(A, B)
        friends.use_path(os.path.join(self.tmp, "friends.json"))      # read again
        self.assertEqual(friends.friends_of(B), [A])


class Lists(Base):
    def test_lobby_frames(self):
        self.befriend(A, B)
        self.befriend(A, C)
        self.online.discard(C)
        friends.note(C, state=friends.STATE_OFFLINE, region="nae", now=1234.0)
        frames = lf.friend_frames(A)
        self.assertEqual([f[0] for f in frames], [0x61, 0x64, 0x63])
        lst = read_list(frames[0])
        self.assertEqual([(r["id"], r["name"], r["level"]) for r in lst], [(B, "Bravo", 5), (C, "Charlie", 5)])
        self.assertEqual(lst[1]["seen"], 1234)
        aid, state, level = struct.unpack_from("<IIH", frames[1], 1)
        self.assertEqual((aid, state, level, len(frames[1])), (B, friends.STATE_LOBBY, 5, 11))
        # Bravo, online here, hears Alpha come in
        self.assertEqual(self.s[B].got, [friends.state_msg(A, friends.STATE_LOBBY, 5)])     # the filed level
        self.assertEqual(self.s[C].got, [])

    def test_off_by_default(self):
        self.settings = {}
        self.assertEqual(self.add(A, "Bravo"), [])
        self.assertEqual(self.s[B].got, [])
        self.assertFalse(lf.friends_on())

    def test_presence(self):
        self.befriend(A, B)
        lf.friend_presence(A, friends.STATE_PLAYING, background=False)
        self.assertEqual(self.s[B].got, [friends.state_msg(A, friends.STATE_PLAYING, 5)])
        self.assertEqual(friends.person(A)["state"], friends.STATE_PLAYING)
        lf.friend_presence(A, friends.STATE_OFFLINE, background=False)
        self.assertEqual(friends.person(A)["state"], friends.STATE_OFFLINE)
        self.assertGreater(friends.person(A)["seen"], 0)

    def test_offline_in_one_region_online_in_another(self):
        friends.note(A, state=friends.STATE_LOBBY, region="deu")
        friends.note(A, state=friends.STATE_OFFLINE, region="nae")     # the old launch's goodbye
        self.assertEqual(friends.person(A)["state"], friends.STATE_LOBBY)


class Levels(Base):
    def test_unknown_level_keeps_the_filed_one(self):
        """A server without the account's progress yet (a region before the
        main server's copy) filed level 1 over the real one."""
        friends.note(A, level=31)
        lf._friend_note(A, friends.STATE_LOBBY)                 # progress unknown here
        self.assertEqual(friends.person(A)["level"], 31)
        self.assertEqual(lf._friend_level(A), 31)

    def test_known_level_is_filed(self):
        from unittest import mock
        with mock.patch.object(lf, "_known_level", return_value=33):
            lf._friend_note(A, friends.STATE_LOBBY)
        self.assertEqual(friends.person(A)["level"], 33)


class Search(Base):
    """The Messenger's player search: CheckExistCallsign 6b <wstr8>, read
    back as the game's lobby parser case 0x6b does (u8 found, u16 level,
    u32, wstr8 up to 66 bytes, u32). Nov 4, a player: no answer, no result."""

    def read(self, m):
        self.assertEqual(m[0], 0x6B)
        found, level, _aid = struct.unpack_from("<BHI", m, 1)
        name, o = wstr(m, 8, 66)
        self.assertEqual(o + 4, len(m))
        return found, level, name

    def test_found_case_blind(self):
        (m,) = self.msg(A, b"\x6b" + friends.wstr8("bravo"))
        found, level, name = self.read(m)
        self.assertEqual((found, name), (1, "Bravo"))
        self.assertGreaterEqual(level, 1)

    def test_not_there(self):
        (m,) = self.msg(A, b"\x6b" + friends.wstr8("Nobody"))
        self.assertEqual(self.read(m), (0, 1, "Nobody"))


class RemoveAndChat(Base):
    def test_remove(self):
        self.befriend(A, B)
        self.assertEqual(self.msg(A, b"\x60" + struct.pack("<I", B)), [friends.removed_msg(B)])
        self.assertEqual(self.s[B].got, [friends.removed_msg(A)])
        self.assertEqual(friends.friends_of(B), [])
        self.assertEqual(self.msg(A, b"\x60" + struct.pack("<I", B)),
                         [friends.game_message(friends.MSG_NOT_FRIEND, "Bravo")])

    def test_chat(self):
        self.befriend(A, B)
        text = "hi there"
        # the sender's game chat gets it as a sent whisper (type 5) to Bravo
        # (Nov 11: whispers showed in the Messenger, not the other way)
        (own,) = self.msg(A, b"\x2c" + struct.pack("<I", B) + friends.str8(text))
        name, o = wstr(own, 2, 66)
        said, o = wstr(own, o, 400)
        self.assertEqual((own[:2], name, said, own[o:]), (b"\x2b\x05", "Bravo", text, b"\x00"))
        (m,) = self.s[B].got
        frm = struct.unpack_from("<I", m, 1)[0]
        n = m[5]
        self.assertEqual((m[0], frm, m[6:6 + n].decode(), len(m)), (0x2C, A, text, 6 + n))
        # not a friend
        self.assertEqual(self.msg(C, b"\x2c" + struct.pack("<I", A) + friends.str8("yo")),
                         [friends.game_message(friends.MSG_NOT_FRIEND, "Alpha")])
        # a friend online on another server: kept for that server to collect
        self.online.discard(B)
        self.assertEqual(len(self.msg(A, b"\x2c" + struct.pack("<I", B) + friends.str8("x"))), 1)
        self.assertEqual([bytes.fromhex(m) for m in friends.collect([B])[str(B)]], [friends.chat_msg(A, "x")])
        # setting off: Messenger lines stay in the Messenger
        self.settings = dict(self.settings, messenger_chat_copy=False)
        self.assertEqual(self.msg(A, b"\x2c" + struct.pack("<I", B) + friends.str8("x")), [])
        self.settings = dict(self.settings, messenger_chat_copy=True)
        # a friend offline
        friends.note(B, state=friends.STATE_OFFLINE, region="nae")
        self.assertIn("isn't online", lines(self.msg(A, b"\x2c" + struct.pack("<I", B) + friends.str8("x"))))

    def test_str8_keeps_whole_characters(self):
        m = friends.str8("é" * 150)
        self.assertLessEqual(m[0], friends.CHAT_BYTES)
        m[1:1 + m[0]].decode("utf-8")


class CrossServer(Base):
    """Nov 4, a player: a request accepted on one region never reached the
    inviter's game on the other; their list and their status stayed as they
    were until the inviter restarted. The main server keeps such messages
    (friends.post) for the player's server to collect (_friend_mail_tick)."""

    def collect_here(self):
        lf._friend_mail.update(next=0.0, busy=False)
        lf._friend_mail_tick(background=False)

    def setUp(self):
        super().setUp()
        friends._MAIL.clear()
        self.addCleanup(friends._MAIL.clear)
        lf._friend_mail.update(next=0.0, busy=False)

    def test_an_accept_reaches_the_inviter_on_another_server(self):
        self.add(A, "Bravo")
        self.online.discard(A)              # A is on the other region now, still online there
        self.s[A].got.clear()
        mine = self.answer(B, A)
        self.assertEqual(read_added(mine[0])[1]["id"], A)       # B's own list at once
        self.assertEqual(self.s[A].got, [])
        self.online.add(A)                  # A's server collects
        self.collect_here()
        (m,) = self.s[A].got
        code, rec, _state = read_added(m)
        self.assertEqual((code, rec["id"], rec["name"]), (friends.RESULT_ACCEPTED, B, "Bravo"))
        self.s[A].got.clear()
        self.collect_here()
        self.assertEqual(self.s[A].got, [])                     # taken once

    def test_presence_and_removal_reach_a_friend_elsewhere(self):
        self.befriend(A, B)
        self.online.discard(B)
        lf.friend_presence(A, friends.STATE_PLAYING, background=False)
        self.assertEqual(self.msg(A, b"\x60" + struct.pack("<I", B)), [friends.removed_msg(B)])
        self.online.add(B)
        self.collect_here()
        self.assertEqual(self.s[B].got, [friends.state_msg(A, friends.STATE_PLAYING, lf._friend_level(A)),
                                         friends.removed_msg(A)])

    def test_nothing_kept_for_someone_offline(self):
        self.befriend(A, B)
        self.online.discard(B)
        friends.note(B, state=friends.STATE_OFFLINE, region="nae")
        lf.friend_presence(A, friends.STATE_PLAYING, background=False)
        self.assertEqual(friends._MAIL, {})

    def test_old_mail_goes(self):
        friends.post([[B, "6400"]], now=1000.0)
        self.assertEqual(friends.collect([B], now=1000.0 + friends.MAIL_SECONDS + 1), {})
        friends.post([[B, "zz"], ["x", "64"]])                  # not hex / not an account: dropped
        self.assertEqual(friends._MAIL, {})

    def test_collecting_keeps_a_regions_cached_reads(self):
        calls = []

        def remote(module, fn, args, kwargs):
            calls.append(fn)
            return {"id": B, "name": "Bravo", "state": 1} if fn == "person" else {}
        saved = shared.remote()
        shared.set_remote(remote)
        self.addCleanup(shared.set_remote, saved)
        friends.person(B)
        friends.collect([A])
        friends.person(B)
        self.assertEqual(calls, ["person", "collect"])

    def test_regions_may_call_them(self):
        self.assertEqual(shared.serve("deu", "friends", "post", [[[B, "6401"]]], {}), 1)
        self.assertEqual(shared.serve("deu", "friends", "collect", [[B]], {}), {str(B): ["6401"]})
        self.assertEqual(shared.serve("deu", "friends", "online_named", ["bravo"], {})["id"], B)


class ViewInfoAnyRegion(Base):
    """Nov 22, a player: View Info from the Messenger opened an empty card for
    a friend this server's accounts don't hold (played on another region)."""

    def test_named(self):
        self.assertEqual(friends.named(" bravo")["id"], B)
        friends.note(B, state=friends.STATE_OFFLINE, region="nae")
        self.assertEqual(friends.named("Bravo")["id"], B)          # offline too
        self.assertEqual(friends.named("nobody"), {})
        self.assertEqual(friends.named(""), {})
        self.assertEqual(shared.serve("deu", "friends", "named", ["bravo"], {})["id"], B)

    def test_view_info_falls_back_to_the_shared_list(self):
        self.settings = dict(getattr(self, "settings", {}), friends=True)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.pop(B, None)                    # not an account of this server
        self.addCleanup(setattr, lf, "_account_id_by_handle", lf._account_id_by_handle)
        lf._account_id_by_handle = lambda name: None
        seen = []
        self.addCleanup(setattr, lf, "view_info_msg", lf.view_info_msg)
        lf.view_info_msg = lambda aid, handle: seen.append((aid, handle)) or b"card"
        req = b"\x6c\x60" + friends.wstr8("Bravo")
        self.assertEqual(lf.view_info(self.s[A], req), [b"card"])
        self.assertEqual(seen, [(B, "Bravo")])
        self.settings["view_info_any_region"] = False
        self.assertEqual(lf.view_info(self.s[A], req), [])


class WhisperAway(CrossServer):
    """Nov 11, a player: friends work between two servers, whispers
    don't. A whisper to someone on another server goes through the main
    server's mail, like friend messages."""

    def whisper(self, aid, to, text):
        t, g = text.encode("utf-16le"), to.encode("utf-16le")
        p = b"\x2b" + bytes([4, len(t)]) + t + bytes([len(g)]) + g + b"\x00"
        # in place (only this one: threading.Thread swapped for the whole
        # process ran other tests' late timers' threads too, and their
        # messages reached Bravo now and then)
        saved = lf._in_background
        lf._in_background = lambda fn, name: fn()
        try:
            return lf.chat_command(self.s[aid], p, lambda s: lf._account_handle[s.account_id])
        finally:
            lf._in_background = saved
            lf._chat_last.clear()

    def test_online_named(self):
        self.assertEqual(friends.online_named("BRAVO ")["id"], B)
        friends.note(B, state=friends.STATE_OFFLINE, region="nae")
        self.assertEqual(friends.online_named("Bravo"), {})
        self.assertEqual(friends.online_named(""), {})

    def test_a_whisper_reaches_another_server(self):
        self.online.discard(B)                       # Bravo is on Europe
        out = self.whisper(A, "bravo", "gg")
        self.assertEqual(len(out), 1)                # the sender's own line only
        self.assertEqual(self.s[A].got, [])          # no "isn't online"
        self.online.add(B)
        self.collect_here()
        (m,) = self.s[B].got
        self.assertEqual(m[:2], b"\x2b\x04")
        self.assertIn("gg".encode("utf-16le"), m)
        self.assertIn("Alpha".encode("utf-16le"), m)

    def test_nobody_online_by_that_name(self):
        out = self.whisper(A, "Zulu", "hello")
        self.assertEqual(len(out), 1)
        (line,) = self.s[A].got
        self.assertIn("Zulu isn't online right now.".encode("utf-16le"), line)
        self.assertEqual(friends._MAIL, {})

    def test_setting_off(self):
        self.settings = {"friends": True, "whisper_regions": False}
        self.online.discard(B)
        out = self.whisper(A, "Bravo", "gg")
        self.assertIn("isn't on this server right now.".encode("utf-16le"), out[-1])
        self.assertEqual(friends._MAIL, {})


class Shared(unittest.TestCase):
    def test_regions_call_the_main_server(self):
        self.assertIn("friends", shared.ALLOWED)
        tmp = tempfile.mkdtemp()
        friends.use_path(os.path.join(tmp, "friends.json"))
        self.addCleanup(friends.use_path, None)
        self.assertEqual(shared.serve("deu", "friends", "request", [1, 2], {}), "sent")
        self.assertEqual(shared.serve("deu", "friends", "answer", [2, 1, True], {}), "added")
        self.assertEqual(shared.serve("deu", "friends", "friends_of", [1], {}), [2])
        with self.assertRaises(ValueError):
            shared.serve("deu", "friends", "_save", [], {})

    def test_the_rules_route_them(self):
        import inspect
        src = inspect.getsource(lf)
        for op in ('"65"', '"5f"', '"60"', '"2c"'):
            self.assertIn(op + ": lambda s, p: friend_msg(s, p, handle_of)", src)


if __name__ == "__main__":
    unittest.main()
