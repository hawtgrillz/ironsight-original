# SPDX-License-Identifier: AGPL-3.0-only
"""Block, part 3: a blocked player's clan invitation (6a 0f) doesn't reach the player who blocked them.
The game shows any 6a invitation it gets (it checks its blocked list only for its own invites, 0x1401678e0)."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sightline_dev import clans  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_clans import A, B, C, Base, invite, answer  # noqa: E402


def lines(msgs):
    out = []
    for m in msgs:
        if m[:1] == b"\x2b":
            n1 = m[2]
            o = 3 + n1
            out.append(m[o + 1:o + 1 + m[o]].decode("utf-16le"))
    return " | ".join(out)


class BlockedClanInvite(Base):
    def setUp(self):
        super().setUp()
        saved = dict(lf._BLOCKED)
        self.addCleanup(lambda: (lf._BLOCKED.clear(), lf._BLOCKED.update(saved)))

    def test_blocker_gets_no_invitation(self):
        cid = self.made()                                  # Alpha's clan
        lf._BLOCKED[B] = {A}                               # Bravo blocked Alpha
        out = self.msg(A, invite("Bravo"))
        self.assertIn("can't take a clan invitation from you", lines(out))
        self.assertEqual(self.s[B].got, [])
        self.assertEqual(self.msg(B, answer(cid)), [clans.game_message(clans.MSG_NO_INVITE)])   # nothing filed
        # someone else still can be invited; and after an unblock, Bravo too
        self.assertEqual(self.msg(A, invite("Charlie")), [])
        self.assertEqual(self.s[C].got, [clans.invite_msg(clans.get(cid))])
        lf._BLOCKED[B].discard(A)
        self.assertEqual(self.msg(A, invite("Bravo")), [])
        self.assertEqual(self.s[B].got, [clans.invite_msg(clans.get(cid))])

    def test_one_way(self):
        lf._BLOCKED[A] = {B}                               # Alpha blocked Bravo: Alpha can still invite Bravo
        cid = self.made()
        self.assertEqual(self.msg(A, invite("Bravo")), [])
        self.assertEqual(self.s[B].got, [clans.invite_msg(clans.get(cid))])


if __name__ == "__main__":
    unittest.main()
