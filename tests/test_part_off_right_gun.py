# SPDX-License-Identifier: AGPL-3.0-only
"""A part taken off leaves the gun it was on (Dec 23, a player's report: two scopes in one on the lobby figure, right in a match).
The answer 57 names no gun: the game (0x1402DD630) takes the part off the first gun that has it in that slot."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
import test_loadout_items as T  # noqa: E402
from test_loadout_items import Base, S, attach, equip  # noqa: E402

A = S.account_id
AK12, M4, ACOG, ACOG_DF = 101, 104, 3003, 31917


class Game(T.Client):
    """The game's slots, with 57 taking off a part too: loadout by loadout, gun by gun, slot by slot, the first that holds it."""

    def feed(self, frames):
        for f in frames:
            if f[:1] == b"\x57":
                uid, slot = struct.unpack_from("<QB", f, 1)
                if lf._item_kind(uid)[0] == lf.ATTACHMENT_TYPE:
                    hit = next(((v[1], a) for L in range(10) for _s, v in sorted(self.lo[L].items())
                                for a in sorted(v[1]) if v[1][a] == uid and slot in (0xFF, a)), None)
                    if hit:
                        del hit[0][hit[1]]
                    continue
            super().feed([f])
        return self


def off(part, lo, slot):
    return b"\x57\x01" + struct.pack("<QBB", part, lo, slot)


class PartOff(Base):
    on = True

    def setUp(self):
        super().setUp()
        real = lf.match_settings
        p = mock.patch.object(lf, "match_settings", lambda: dict(real(), progression=False, equip_settle_seconds=0, part_off_right_gun=self.on))
        p.start()
        self.addCleanup(p.stop)
        lf._last_part_gun.clear()
        self.a, self.b, self.acog, self.df = (lf._uid_of_item(i) for i in (AK12, M4, ACOG, ACOG_DF))
        self.game = self.login()

    def login(self):
        lf._SAVED_EQUIPS.clear()
        return Game().feed(lf.default_equips(A) + lf.saved_equips(A))

    def put(self, *what):
        for frame in what:
            self.game.feed((lf.remove_equip if frame[:1] == b"\x57" else lf.equip_item)(S(), frame))

    def same(self, lo, gun, want):
        self.assertEqual(self.game.parts(lo, gun), want)
        self.assertEqual(self.login().parts(lo, gun), want)

    def test_two_guns_with_the_same_scope(self):
        self.put(equip(self.a, 0), equip(self.b, 1), attach(self.acog, 0, 0, self.a), attach(self.acog, 1, 0, self.b), off(self.acog, 1, 0))
        self.same(1, self.b, {})
        self.put(attach(self.df, 1, 1, self.b))
        self.same(1, self.b, {1: self.df})
        self.same(0, self.a, {0: self.acog})

    def test_the_same_gun_in_two_loadouts(self):
        self.put(equip(self.a, 1), attach(self.acog, 1, 0, self.a), equip(self.a, 3), off(self.acog, 3, 0))
        self.same(3, self.a, {})
        self.same(1, self.a, {0: self.acog})
        self.put(off(self.acog, 1, 0))
        self.same(1, self.a, {})

    def test_the_first_gun_gets_the_plain_answer(self):
        self.put(equip(self.a, 0), equip(self.b, 1), attach(self.acog, 0, 0, self.a), attach(self.acog, 1, 0, self.b))
        self.assertEqual(lf.remove_equip(S(), off(self.acog, 0, 0)), [b"\x57" + struct.pack("<QB", self.acog, 0)])


class Before(PartOff):
    on = False

    def test_two_guns_with_the_same_scope(self):
        """The fault: the scope leaves the other gun, and the next one stands beside it."""
        self.put(equip(self.a, 0), equip(self.b, 1), attach(self.acog, 0, 0, self.a), attach(self.acog, 1, 0, self.b), off(self.acog, 1, 0),
                 attach(self.df, 1, 1, self.b))
        self.assertEqual((self.game.parts(0, self.a), self.game.parts(1, self.b)), ({}, {0: self.acog, 1: self.df}))
        self.assertEqual(self.login().parts(1, self.b), {1: self.df})

    test_the_same_gun_in_two_loadouts = None


if __name__ == "__main__":
    unittest.main()
