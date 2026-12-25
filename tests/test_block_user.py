# SPDX-License-Identifier: AGPL-3.0-only
"""Block / ignore a player: BlockUser 74 from ironsight.exe (requests 0x14016a3f0 / 0x14028f900 /
0x140174000, replies read by NetworkManager::on_block_user 0x1402de7d0)."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import friends  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_friends import A, B, C, Base, lines, wstr  # noqa: E402


def read_block(m):
    """The reply the way 0x1402de7d0 reads it."""
    assert m[0] == 0x74
    sub = m[1]
    if sub == 0:
        aid = struct.unpack_from("<I", m, 2)[0]
        name, o = wstr(m, 6, 0x21 * 2)
        assert o == len(m)
        return sub, [(aid, name)]
    if sub == 1:
        assert len(m) == 6
        return sub, [(struct.unpack_from("<I", m, 2)[0], None)]
    assert sub == 2
    o, out = 2, []
    while o + 4 <= len(m):
        aid = struct.unpack_from("<I", m, o)[0]
        name, o = wstr(m, o + 4, 0x22 * 2)
        out.append((aid, name))
    assert o == len(m)
    return sub, out


class Block(Base):
    def block(self, aid, name, sub=0):
        return lf.block_msg(self.s[aid], bytes([0x74, sub]) + friends.wstr8(name))

    def test_block_and_unblock(self):
        (m,) = self.block(A, "bravo")
        self.assertEqual(read_block(m), (0, [(B, "Bravo")]))
        self.assertTrue(friends.blocks(A, B))
        self.assertFalse(friends.blocks(B, A))                      # one way
        frames = lf.friend_frames(A)
        lists = [read_block(f) for f in frames if f[:1] == b"\x74"]
        self.assertEqual(lists, [(2, [(B, "Bravo")])])
        self.assertFalse([f for f in lf.friend_frames(B) if f[:1] == b"\x74"])   # nothing blocked: no list
        (m,) = self.block(A, "Bravo", sub=1)
        self.assertEqual(read_block(m), (1, [(B, None)]))
        self.assertFalse(friends.blocks(A, B))
        self.assertIn("isn't on your blocked list", lines(self.block(A, "Bravo", sub=1)))

    def test_list_of_several(self):
        self.block(A, "Bravo")
        self.block(A, "Charlie")
        (m,) = [f for f in lf.friend_frames(A) if f[:1] == b"\x74"]
        self.assertEqual(read_block(m), (2, [(B, "Bravo"), (C, "Charlie")]))

    def test_self_unknown_and_again(self):
        (m,) = self.block(A, "Alpha")
        self.assertEqual(m[:1], b"\x1f")                            # "You cannot interact with yourself."
        (m,) = self.block(A, "Nobody")
        self.assertEqual(m[:1], b"\x1f")                            # "Agent %s doesn't exist."
        self.block(A, "Bravo")
        (m,) = self.block(A, "Bravo")                               # again: the same answer, still one entry
        self.assertEqual(read_block(m), (0, [(B, "Bravo")]))
        (m,) = [f for f in lf.friend_frames(A) if f[:1] == b"\x74"]
        self.assertEqual(read_block(m)[1], [(B, "Bravo")])

    def test_blocked_player_cannot_ask_or_message(self):
        self.befriend(A, B)
        self.block(A, "Bravo")
        # Bravo's Messenger message to Alpha isn't delivered
        out = self.msg(B, b"\x2c" + struct.pack("<I", A) + friends.str8("hi"))
        self.assertIn("isn't online", lines(out))
        self.assertFalse(self.s[A].got)
        # Alpha can still write to Bravo
        self.msg(A, b"\x2c" + struct.pack("<I", B) + friends.str8("hello"))
        self.assertTrue(any(m[:1] == b"\x2c" for m in self.s[B].got))
        # a new request from a blocked player is refused
        self.block(C, "Bravo")
        out = self.add(B, "Charlie")
        self.assertIn("can't take a friend request", lines(out))
        self.assertFalse(any(m[:1] == b"\x65" for m in self.s[C].got))

    def test_off_with_friends_off(self):
        self.settings = {"friends": False}
        self.assertEqual(self.block(A, "Bravo"), [])


if __name__ == "__main__":
    unittest.main()
