# SPDX-License-Identifier: AGPL-3.0-only
"""Block, part 2: a blocked player's chat lines, whispers, party invites and room invites don't reach the
player who blocked them. The game doesn't hide them itself (its chat packet handler, lobby scene 0x1402b4e50 case
0x2b, adds every line), so the server leaves them out. Also the lobby chat's "/block <name>" (02 42 <wstr8>)."""

from pathlib import Path
import struct
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import friends  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import parties  # noqa: E402
from test_custom_room import CREATE_TDM  # noqa: E402
from test_friends import A, B, C, Base, lines  # noqa: E402
from test_block_user import read_block  # noqa: E402


def chat(kind, text, target=""):
    return b"\x2b" + bytes([kind]) + lf._chat_wstr(text) + lf._chat_wstr(target) + b"\x00"


def said(msgs):
    """The chat lines (2b) in msgs: (type, sender, text)."""
    out = []
    for m in msgs:
        if m[:1] == b"\x2b":
            n = m[2]
            who = m[3:3 + n].decode("utf-16le")
            o = 3 + n
            out.append((m[1], who, m[o + 1:o + 1 + m[o]].decode("utf-16le")))
    return out


class Blocked(Base):
    settings = {"friends": True, "parties": True, "custom_rooms": True, "bots_per_team": 0,
                "room_default_bots": None}

    def setUp(self):
        super().setUp()
        parties.reset()
        cr.reset()
        self.addCleanup(parties.reset)
        self.addCleanup(cr.reset)
        saved = dict(lf._BLOCKED)
        self.addCleanup(lambda: (lf._BLOCKED.clear(), lf._BLOCKED.update(saved)))
        for name, value in (("_live_match", lambda launch: None), ("set_map", lambda m: None),
                            ("_chat_last", {})):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        for s in self.s.values():
            self.addCleanup(lf._match_mode.pop, s.launch_id, None)
            self.addCleanup(lf._rooms.pop, s.launch_id, None)
        self.addCleanup(lambda: [t.cancel() for t in threading.enumerate() if isinstance(t, threading.Timer)])

    def say(self, aid, payload):
        return lf.relay_chat(self.s[aid], payload, lambda s: lf._account_handle[s.account_id])

    def block(self, aid, name):
        return lf.block_msg(self.s[aid], b"\x74\x00" + friends.wstr8(name))

    def clear(self):
        for s in self.s.values():
            s.got.clear()

    def test_lobby_chat_skips_the_blocker_only(self):
        self.block(A, "Bravo")
        self.say(B, chat(lf.CHAT_COMMON, "hello all"))
        self.assertEqual(said(self.s[A].got), [])
        self.assertEqual(said(self.s[C].got), [(lf.CHAT_COMMON, "Bravo", "hello all")])
        # Alpha's own lines still reach Bravo (a block is one way)
        self.clear()
        lf._chat_last.clear()
        self.say(A, chat(lf.CHAT_COMMON, "hi"))
        self.assertEqual(said(self.s[B].got), [(lf.CHAT_COMMON, "Alpha", "hi")])

    def test_whisper_to_a_blocker_is_answered_as_away(self):
        self.block(A, "Bravo")
        out = self.say(B, chat(lf.CHAT_WHISPER, "psst", "Alpha"))
        self.assertEqual(said(self.s[A].got), [])
        self.assertIn("Alpha isn't online right now.", lines(out))
        # unblocked: it goes through again
        lf.block_msg(self.s[A], b"\x74\x01" + friends.wstr8("Bravo"))
        lf._chat_last.clear()
        self.say(B, chat(lf.CHAT_WHISPER, "psst", "Alpha"))
        self.assertEqual(said(self.s[A].got), [(lf.CHAT_WHISPER, "Bravo", "psst")])

    def test_whisper_to_a_blocker_on_another_server(self):
        friends.block(A, B)
        self.online.discard(A)                    # Alpha isn't on this server; the main server knows where
        posted = []
        for name, value in (("_in_background", lambda fn, name: fn()),):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.addCleanup(setattr, friends, "post", friends.post)
        friends.post = lambda items, now=None: posted.extend(items) or len(items)
        self.addCleanup(setattr, friends, "online_named", friends.online_named)
        friends.online_named = lambda name: {"id": A, "region": "eu"}
        self.say(B, chat(lf.CHAT_WHISPER, "psst", "Alpha"))
        self.assertEqual(posted, [])                                   # not kept for Alpha's server
        self.assertIn("Alpha isn't online right now.", lines(self.s[B].got))
        friends.unblock(A, B)
        lf._chat_last.clear()
        self.say(B, chat(lf.CHAT_WHISPER, "psst", "Alpha"))
        self.assertEqual([to for to, _m in posted], [A])

    def test_the_list_from_the_lobby_fills_the_check(self):
        friends.block(A, B)                       # filed elsewhere (another server, an earlier session)
        lf._BLOCKED.clear()
        self.say(B, chat(lf.CHAT_COMMON, "before"))
        self.assertEqual(said(self.s[A].got), [(lf.CHAT_COMMON, "Bravo", "before")])
        lf.friend_frames(A)                       # the lobby's lists bring it in
        self.clear()
        lf._chat_last.clear()
        self.say(B, chat(lf.CHAT_COMMON, "after"))
        self.assertEqual(said(self.s[A].got), [])

    def test_party_invite_from_a_blocked_player(self):
        self.block(A, "Bravo")
        out = lf.party_msg(self.s[B], b"\xe2" + struct.pack("<I", A) + parties.wstr8("Alpha"))
        self.assertEqual(out, [parties.invite_sent_msg("Alpha", A, result=parties.RESULT_DECLINED)])
        self.assertFalse([m for m in self.s[A].got if m[:1] == b"\xe2"])
        # Charlie can still invite Alpha
        out = lf.party_msg(self.s[C], b"\xe2" + struct.pack("<I", A) + parties.wstr8("Alpha"))
        self.assertEqual(out, [parties.invite_sent_msg("Alpha", A)])
        self.assertTrue([m for m in self.s[A].got if m[:1] == b"\xe2"])

    def test_room_invite_from_a_blocked_player(self):
        self.block(A, "Bravo")
        lf.create_room(self.s[B], CREATE_TDM, "Bravo")
        out = lf.room_invite(self.s[B], b"\x73\x00" + cr.wstr8("Alpha"), lambda aid: b"\x50", "Bravo")
        self.assertIn("can't take a room invitation from you", lines(out))
        self.assertFalse([m for m in self.s[A].got if m[:2] == b"\x73\x00"])
        out = lf.room_invite(self.s[B], b"\x73\x00" + cr.wstr8("Charlie"), lambda aid: b"\x50", "Bravo")
        self.assertIn("Invitation sent to Charlie", lines(out))

    def test_lobby_block_command(self):
        # the lobby chat's "/block Bravo": 02 42 <wstr8 name>, through the dispatcher's longest match
        src = Path(lf.__file__).read_text(encoding="utf-8")
        self.assertIn('"0242": lambda s, p: block_msg(s, b"\\x74\\x00" + p[2:])', src)
        handler = lambda s, p: lf.block_msg(s, b"\x74\x00" + p[2:])    # the rule as written
        (m,) = handler(self.s[A], b"\x02\x42" + friends.wstr8("Bravo"))
        self.assertEqual(read_block(m), (0, [(B, "Bravo")]))
        self.assertTrue(lf._blocked_by(A, B))


if __name__ == "__main__":
    unittest.main()
