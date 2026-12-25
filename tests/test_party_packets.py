# SPDX-License-Identifier: AGPL-3.0-only
"""The party messages the original server sent and ours didn't (Dec 18): a decline told to the inviter, the game's own e3 codes, FailEnterParty
e8, ChangePartyUserInfo f4, and the Team Separation option 70 06 passed to the members. Match setting
"party_packets_full" (default on)."""

from pathlib import Path
import struct
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import friends, login_flow as lf, matchstate, parties  # noqa: E402

A, B, C, D = 21, 22, 23, 24


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def invite(target_id, name=""):
    return b"\xe2" + struct.pack("<I", target_id) + parties.wstr8(name)


def answer(code, inviter):
    return b"\xe3" + struct.pack("<HI", code, inviter)


def option(on):
    return b"\x70\x06" + struct.pack("<IB", 0, 1 if on else 0)


def _cancel_timers():
    for t in threading.enumerate():
        if isinstance(t, threading.Timer):
            t.cancel()


class Base(unittest.TestCase):
    def setUp(self):
        parties.reset()
        self.addCleanup(parties.reset)
        self.addCleanup(_cancel_timers)
        self.s = {a: S(a) for a in (A, B, C, D)}
        self.settings = {"parties": True}
        self.logged = []
        for p in (mock.patch.object(lf, "_channel_sessions", lambda: list(self.s.values())),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "progress_state", lambda aid, cached_only=False: None),
                  mock.patch.object(lf, "_known_level", lambda aid: {A: 10, B: 20, C: 30, D: 40}.get(aid)),
                  mock.patch.object(lf, "clan_tag", lambda aid: ""),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: self.logged.append((ev, kw))),
                  mock.patch.dict(lf._account_handle, {A: "Alpha", B: "Bravo", C: "Charlie", D: "Delta"}),
                  mock.patch.dict(matchstate.MATCH.players, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def join(self, leader, *who):
        for t in who:
            lf.party_msg(self.s[leader], invite(t))
            lf.party_msg(self.s[t], answer(parties.ACCEPT, leader))
        for a in self.s:
            self.s[a].got.clear()


class Invites(Base):
    def test_a_decline_is_told_to_the_inviter(self):
        lf.party_msg(self.s[A], invite(B))
        self.s[A].got.clear()
        self.assertEqual(lf.party_msg(self.s[B], answer(parties.DECLINE, A)), [])
        self.assertEqual(self.s[A].got, [parties.invite_sent_msg("Bravo", B, result=parties.RESULT_DECLINED)])
        self.assertEqual(self.s[A].got[0][:3], b"\xe3\x7c\x27")
        # a second (stale) decline, or one for an invite never made, tells nobody
        lf.party_msg(self.s[B], answer(parties.DECLINE, A))
        lf.party_msg(self.s[C], answer(parties.DECLINE, A))
        self.assertEqual(len(self.s[A].got), 1)

    def test_decline_off(self):
        self.settings["party_packets_full"] = False
        lf.party_msg(self.s[A], invite(B))
        self.s[A].got.clear()
        lf.party_msg(self.s[B], answer(parties.DECLINE, A))
        self.assertEqual(self.s[A].got, [])

    def test_full_and_in_another_party_are_the_games_codes(self):
        self.join(A, B, C, D)                       # 4: full
        self.s[25] = S(25)
        lf._account_handle[25] = "Echo"
        out = lf.party_msg(self.s[A], invite(25))
        self.assertEqual(out[0][:3], b"\xe3\x78\x27")
        self.assertEqual(self.s[25].got, [])        # no invite went out
        out = lf.party_msg(self.s[25], invite(B))
        self.assertEqual(out, [parties.invite_sent_msg("Bravo", B, result=parties.RESULT_IN_ANOTHER)])


class FailedAccept(Base):
    def test_an_invite_that_is_gone(self):
        self.assertEqual(lf.party_msg(self.s[B], answer(parties.ACCEPT, A)),
                         [parties.enter_fail_msg(parties.ENTER_FAIL_GONE)])
        self.assertEqual(parties.enter_fail_msg(0x2779), b"\xe8\x79\x27\x00\x00")

    def test_already_in_a_party(self):
        self.join(A, B)
        lf.party_msg(self.s[C], invite(B))          # refused at invite time, so make the invite by hand
        parties._INVITES[(C, B)] = time.monotonic()
        self.assertEqual(lf.party_msg(self.s[B], answer(parties.ACCEPT, C)),
                         [parties.enter_fail_msg(parties.RESULT_ALREADY_IN)])

    def test_the_party_filled_up_meanwhile(self):
        self.join(A, B, C)
        lf.party_msg(self.s[A], invite(D))
        self.s[25] = S(25)
        lf.party_msg(self.s[A], invite(25))
        lf.party_msg(self.s[25], answer(parties.ACCEPT, A))     # the fourth place goes first
        self.assertEqual(lf.party_msg(self.s[D], answer(parties.ACCEPT, A)),
                         [parties.enter_fail_msg(parties.RESULT_FULL)])

    def test_off_says_nothing(self):
        self.settings["party_packets_full"] = False
        self.assertEqual(lf.party_msg(self.s[B], answer(parties.ACCEPT, A)), [])


class MemberState(Base):
    def test_layout_is_e4s_record(self):
        e4 = parties.member_msg("Bravo", B, 20)
        f4 = parties.update_msg("Bravo", B, 20, state=parties.STATE_LOBBY)
        self.assertEqual(f4[:1], b"\xf4")
        self.assertEqual(f4[1:-6], e4[1:-6])
        self.assertEqual(f4[-6:], struct.pack("<IH", 1, 20))

    def test_into_a_match_and_back(self):
        self.join(A, B, C)
        lf.friend_presence(B, friends.STATE_PLAYING, background=False)
        want = parties.update_msg("Bravo", B, 20, state=parties.STATE_PLAYING)
        self.assertEqual(self.s[A].got, [want])
        self.assertEqual(self.s[C].got, [want])
        self.assertEqual(self.s[B].got, [])          # not to themself
        lf.friend_presence(B, friends.STATE_LOBBY, background=False)
        self.assertEqual(self.s[A].got[-1][-6:], struct.pack("<IH", parties.STATE_LOBBY, 20))
        lf.friend_presence(B, friends.STATE_OFFLINE, background=False)   # leaving is e5's
        self.assertEqual(len(self.s[A].got), 2)

    def test_none_alone_or_off(self):
        lf._party_presence(A, parties.STATE_PLAYING, background=False)
        self.join(A, B)
        self.settings["party_packets_full"] = False
        lf._party_presence(A, parties.STATE_PLAYING, background=False)
        self.assertEqual(self.s[B].got, [])


class RosterState(Base):
    """ e4's state picks the member's icon (PartyListButton.ChangeStateIcon: 3 = FRIEND_STATE_GAME, the
    in-game icon; 1 = lobby): the member's real state, not 3 for everyone."""

    def states(self, aid):
        out = {}
        for m in self.s[aid].got:
            if m[:1] == b"\xe4":
                who = struct.unpack_from("<I", m, 2 + m[1])[0]
                out[who] = struct.unpack_from("<I", m, len(m) - 6)[0]
        return out

    def test_lobby_and_in_a_match(self):
        class P:
            account_id = A
        matchstate.MATCH.players[b"x" * 16] = P()        # A is playing (the dict is restored after the test)
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.assertEqual(self.states(B), {A: parties.STATE_PLAYING, B: parties.STATE_LOBBY})

    def test_a_match_on_a_worker_counts(self):
        with mock.patch.object(lf, "_worker_match_accounts", lambda: {A}):
            lf.party_msg(self.s[A], invite(B))
            lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.assertEqual(self.states(B)[A], parties.STATE_PLAYING)

    def test_off_keeps_3(self):
        self.settings["party_packets_full"] = False
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.assertEqual(set(self.states(B).values()), {parties.MEMBER_STATE})


class TeamOption(Base):
    def test_the_leaders_option_reaches_everyone(self):
        self.join(A, B, C)
        self.assertEqual(lf.party_option(self.s[A], option(True)), [])
        for a in (A, B, C):
            self.assertEqual(self.s[a].got, [b"\x70\x06\x00\x00\x00\x00\x01"])
        self.assertTrue(parties.option(B))
        # a newcomer hears it too
        lf.party_msg(self.s[A], invite(D))
        lf.party_msg(self.s[D], answer(parties.ACCEPT, A))
        self.assertIn(parties.option_msg(True), self.s[D].got)
        lf.party_option(self.s[A], option(False))
        self.assertEqual(self.s[B].got[-1], parties.option_msg(False))

    def test_a_member_cannot_change_it(self):
        self.join(A, B)
        lf.party_option(self.s[A], option(True))
        self.assertEqual(lf.party_option(self.s[B], option(False)), [parties.option_msg(True)])
        self.assertTrue(parties.option(A))

    def test_alone_it_stands_and_off_nothing(self):
        self.assertEqual(lf.party_option(self.s[A], option(True)), [parties.option_msg(True)])
        self.settings["party_packets_full"] = False
        self.assertEqual(lf.party_option(self.s[A], option(True)), [])

    def test_the_party_size_is_unchanged(self):
        self.join(A, B)
        lf.party_option(self.s[A], option(True))
        self.assertEqual(lf.party_limit(A, C), parties.MAX_MEMBERS)


if __name__ == "__main__":
    unittest.main()
