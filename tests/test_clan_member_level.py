# SPDX-License-Identifier: AGPL-3.0-only
"""The level badge in the clan's member list (Dec 26): it was the level of the lobby before."""
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import clans, login_flow as lf  # noqa: E402
from test_clans import A, B, S, create  # noqa: E402


def levels(m):
    n, o, out = struct.unpack_from("<H", m, 6)[0], 8, {}
    for _ in range(n):
        aid = struct.unpack_from("<I", m, o)[0]
        _name, o = clans.read_wstr8(m, o + 4)
        out[aid] = struct.unpack_from("<H", m, o + 4)[0]
        o += 42
    return out


class MemberLevel(unittest.TestCase):
    def setUp(self):
        clans.use_path(os.path.join(tempfile.mkdtemp(prefix="clanlv_"), "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.known, self.main, self.s = {A: 48, B: 12}, {A: 48, B: 12}, {A: S(A), B: S(B)}

        def state(aid, cached_only=False, **_k):
            v = (self.known if cached_only else self.main).get(aid)
            return None if v is None else {"lv": v}
        for obj, name, value in ((lf, "match_settings", lambda: {"clans": True}),
                                 (lf, "progress_state", state), (lf.progress, "wallet", lambda st: {"level": st["lv"]}),
                                 (lf, "_session_of", lambda a, *_x: self.s.get(a)), (lf, "_clan_fixes", lambda: None),
                                 (lf, "_channel_sessions", lambda: list(self.s.values())), (lf, "parties_on", lambda: False)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.first = lf.clan_msg(self.s[A], create(), "Aa")
        self.cid = clans.clan_of(A)["id"]

    def frame(self, aid):
        return levels(next(m for m in lf.clan_frames(aid, "Aa" if aid == A else "Bb") if m[:2] == b"\x6a\x03"))

    def test_the_founder_has_their_level_at_once(self):
        self.assertEqual(levels(next(m for m in self.first if m[:2] == b"\x6a\x03")), {A: 48})

    def test_the_lobby_shows_the_level_of_now(self):
        self.known[A] = 49
        self.assertEqual(self.frame(A)[A], 49)

    def test_a_level_not_known_yet_is_asked_for(self):
        self.known[A], self.main[A] = None, 49
        self.assertEqual(self.frame(A)[A], 49)
        self.main[A] = None                                           # no answer: the last one known stays
        self.assertEqual(self.frame(A)[A], 49)

    def test_a_level_gained_goes_to_the_members_online(self):
        self.s[A].got.clear()
        lf._clan_level_refresh(A, 49)
        self.assertEqual(self.s[A].got, [b"\x6a\x0b" + struct.pack("<IIH", self.cid, A, 49)])
        self.assertEqual(clans.clan_of(A)["members"][str(A)]["level"], 49)
        self.s[B].got.clear()
        lf._clan_level_refresh(B, 13)                                 # in no clan
        self.assertEqual(self.s[B].got, [])


if __name__ == "__main__":
    unittest.main()
