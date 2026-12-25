# SPDX-License-Identifier: AGPL-3.0-only
"""Parties (parties.py, login_flow party_msg / party_follow): invite, accept,
leave, kick, leader, same team, the leader's Quick Match taking members
along. Off unless match_settings "parties": true."""

from pathlib import Path
import struct
import time
import threading
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import parties  # noqa: E402

A, B, C, D, E = 11, 12, 13, 14, 15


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


def _cancel_timers():
    """A follow into the match runs on a timer; it must not fire in a later test."""
    for t in threading.enumerate():
        if isinstance(t, threading.Timer):
            t.cancel()


class Base(unittest.TestCase):
    def setUp(self):
        parties.reset()
        self.addCleanup(parties.reset)
        self.addCleanup(_cancel_timers)
        self.s = {a: S(a) for a in (A, B, C, D)}
        for name, value in (("_channel_sessions", lambda: list(self.s.values())),
                            ("match_settings", lambda: {"parties": True}),
                            ("progress_state", lambda aid, cached_only=False: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.update({A: "Alpha", B: "Bravo", C: "Charlie", D: "Delta"})

    def ops(self, aid):
        return [m[:1] for m in self.s[aid].got]


class Messages(unittest.TestCase):
    def test_layouts(self):
        self.assertEqual(parties.invite_msg("P1AY", 0x06BB2E),
                         b"\xe2\x08P\x001\x00A\x00Y\x00" + struct.pack("<II", 0x06BB2E, 0) + b"\x00")
        # the official answer to the inviter (a player 5__16.rep)
        self.assertEqual(parties.invite_sent_msg("P1AY", 0x06BB2E).hex(), "e300000850003100410059002ebb0600")
        m = parties.member_msg("player8k", 0x2E12D6, 50)
        self.assertEqual(m[:18], bytes.fromhex("e41070006c00610079006500720038006b00"))
        self.assertEqual(m[-6:], struct.pack("<IH", 3, 50))


class Flow(Base):
    def test_invite_accept_and_roster(self):
        out = lf.party_msg(self.s[A], invite(B))
        self.assertEqual(out, [parties.invite_sent_msg("Bravo", B)])
        self.assertEqual(self.s[B].got, [parties.invite_msg("Alpha", A)])
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        for aid in (A, B):
            got = self.s[aid].got[-4:]
            self.assertEqual(got[0], parties.enter_party_msg())
            self.assertEqual({g[:1] for g in got[1:3]}, {b"\xe4"})
            self.assertEqual(got[3], parties.leader_msg(A))
        self.assertEqual(sorted(parties.members(A)), [A, B])
        # a third: the newcomer gets everything, the others only the newcomer
        lf.party_msg(self.s[A], invite(0, "charlie"))                 # by name
        lf.party_msg(self.s[C], answer(parties.ACCEPT, A))
        self.assertEqual(self.ops(C)[-5:], [b"\xe7", b"\xe4", b"\xe4", b"\xe4", b"\xe9"])
        # in the lobby: state 1, the party list's lobby icon (3 drew the in-game one)
        self.assertEqual(self.s[B].got[-1], parties.member_msg("Charlie", C, 1, state=parties.STATE_LOBBY))

    def test_four_at_most(self):
        # Nov 6, the owner's pick: parties of 4 at most again, as the official
        # game (Oct 29 to Nov 6 it was 3)
        self.assertEqual(parties.MAX_MEMBERS, 4)
        self.s[E] = S(E)
        lf._account_handle[E] = "Echo"
        for t in (B, C, D):
            lf.party_msg(self.s[A], invite(t))
            lf.party_msg(self.s[t], answer(parties.ACCEPT, A))
        self.assertEqual(sorted(parties.members(A)), [A, B, C, D])
        before = list(self.s[E].got)
        out = lf.party_msg(self.s[A], invite(E))
        self.assertEqual(out, [parties.invite_sent_msg("Echo", E, result=parties.RESULT_FULL)])   # the game's own text
        self.assertEqual(self.s[E].got, before)                 # no invite went out
        out = lf.party_msg(self.s[E], invite(B))
        self.assertEqual(out, [parties.invite_sent_msg("Bravo", B, result=parties.RESULT_IN_ANOTHER)])
        # "party_packets_full": false, our chat lines as before
        lf.match_settings = lambda: {"parties": True, "party_packets_full": False}
        out = b"".join(lf.party_msg(self.s[A], invite(E)))
        self.assertIn("4 players at most".encode("utf-16le"), out)
        out = b"".join(lf.party_msg(self.s[E], invite(B)))
        self.assertIn("already in a party".encode("utf-16le"), out)

    def test_parties_are_ignored_for_team_balance(self):
        # Oct 29, the owner: a party is split like anyone else
        for t in (B,):
            lf.party_msg(self.s[A], invite(t))
            lf.party_msg(self.s[t], answer(parties.ACCEPT, A))

        class O:
            def __init__(self, aid, team):
                self.account_id, self.team = aid, team
        mate = O(A, 1)
        self.assertEqual(lf._party_team(B, [mate], 0), 0)               # the balance's pick stands
        settings = lf.match_settings
        lf.match_settings = lambda: {"parties": True, "party_same_team": True}
        try:
            self.assertEqual(lf._party_team(B, [mate], 0), 1)           # the old way, on request
            self.assertEqual(lf._party_team(C, [mate], 0), 0)           # not a mate
        finally:
            lf.match_settings = settings

    def test_decline_and_stale_answers(self):
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.DECLINE, A))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))            # the invite is gone
        self.assertEqual(parties.members(A), [])
        lf.party_msg(self.s[B], answer(parties.ACCEPT, C))            # never invited
        self.assertEqual(parties.members(B), [])

    def test_leave_kick_leader_and_dissolve(self):
        for t in (B, C):
            lf.party_msg(self.s[A], invite(t))
            lf.party_msg(self.s[t], answer(parties.ACCEPT, A))
        lf.party_msg(self.s[A], b"\xe9" + struct.pack("<I", B))          # new leader
        self.assertEqual(parties.leader(A), B)
        self.assertEqual(self.s[C].got[-1], parties.leader_msg(B))
        lf.party_msg(self.s[A], b"\xee" + struct.pack("<I", C))          # not the leader any more
        self.assertIn(C, parties.members(B))
        lf.party_msg(self.s[B], b"\xee" + struct.pack("<I", C))          # the leader kicks
        name_c = lf._handle(C)
        self.assertEqual(self.s[C].got[-3], parties.kicked_msg(C, name_c))
        self.assertEqual(self.s[C].got[-1], parties.LEAVE_PARTY)
        # the others are told who was kicked, by name (Oct 31)
        lines = [m for m in self.s[B].got if m[:1] == b"\x2b"]
        self.assertTrue(any(name_c.encode("utf-16le") in m and "kicked".encode("utf-16le") in m for m in lines))
        self.assertIn(parties.kicked_msg(C, name_c), self.s[B].got)
        self.assertNotIn(C, parties.members(B))
        lf.party_msg(self.s[A], b"\xe6")                                  # two left: A leaves
        self.assertEqual(self.s[A].got[-1], parties.LEAVE_PARTY)
        self.assertEqual(self.s[B].got[-2:], [parties.left_msg(A, "Alpha"), parties.LEAVE_PARTY])
        self.assertEqual(parties.members(B), [])

    def test_quitting_the_game_leaves_the_party(self):
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        gone = self.s.pop(B)
        lf.on_disconnect(gone)
        self.assertEqual(parties.members(A), [])
        self.assertEqual(self.s[A].got[-1], parties.LEAVE_PARTY)

    def test_off_by_default(self):
        lf.match_settings = lambda: {}
        self.assertEqual(lf.party_msg(self.s[A], invite(B)), [])
        self.assertEqual(self.s[B].got, [])


class Follow(Base):
    def test_the_leaders_quick_match_brings_the_members(self):
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.s[B].got.clear()
        calls = []
        saved = lf.quick_match_enter_room
        lf.quick_match_enter_room = lambda s, p: (calls.append(s.account_id), [b"\x41member"])[1]
        self.addCleanup(setattr, lf, "quick_match_enter_room", saved)
        lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [b"\x3droom"])
        self.assertEqual(calls, [B])
        self.assertEqual(self.s[B].got, [b"\x41member", b"\x3droom"])
        calls.clear()
        lf.party_follow(self.s[B], b"\x41\x00\x01\x01", lambda s: [])      # not the leader
        self.assertEqual(calls, [])

    def test_party_lobby_page_opens_the_matching_screen_for_the_members(self):
        """Dec 23: a member on the lobby's front page never saw the players, the map vote and the countdown."""
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        before = lf.match_settings
        for on, want in ((True, [b"\x41member", b"\x3droom", b"\x4f\x01"]), (False, [b"\x41member", b"\x3droom"])):
            self.s[A].got.clear()
            self.s[B].got.clear()
            with mock.patch.object(lf, "quick_match_enter_room", lambda s, p: [b"\x41member"]), \
                    mock.patch.object(lf, "match_settings", lambda: dict(before(), party_lobby_page=on)):
                lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [b"\x3droom"])
            self.assertEqual(self.s[B].got, want)
            self.assertNotIn(b"\x4f\x01", self.s[A].got)               # the leader's own page opens by itself

    def test_a_member_playing_on_a_match_worker_is_left_there(self):
        """Nov 27 (a player): the leader queued again while their mates still played a match on worker 1;
        they were pulled into their new match (a loading screen over theirs, Esc dead)."""
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.s[B].got.clear()
        calls = []
        saved = lf.quick_match_enter_room
        lf.quick_match_enter_room = lambda s, p: (calls.append(s.account_id), [b"\x41member"])[1]
        self.addCleanup(setattr, lf, "quick_match_enter_room", saved)

        class R:
            def __init__(self, players, over=False):
                self.st = {"mode": 61, "map": 1019, "over": over, "players": players}

            def ready(self):
                return [(1, self.st)]
        logged = []
        with mock.patch.object(lf, "_router", lambda: R([{"a": B, "h": "b"}])), \
                mock.patch.object(lf, "_log_event", lambda ev, **kw: logged.append(kw)):
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [b"\x3droom"])
        self.assertEqual(calls, [])
        self.assertEqual(self.s[B].got, [])
        self.assertEqual(logged[-1]["skipped"], {str(B): "in_worker_match"})
        with mock.patch.object(lf, "_router", lambda: R([{"a": B, "h": "b"}], over=True)):
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
        self.assertEqual(calls, [B])                    # that match over: taken along
        # (Dec 15) finished there but still on the results screen: left there, taken along once back
        calls.clear()
        lf._PARTY_AFTER_RESULTS.clear()
        self.addCleanup(lf._PARTY_AFTER_RESULTS.clear)
        fin = R([{"a": B, "h": "b", "fin": True, "l": self.s[B].launch_id.hex()}])
        with mock.patch.object(lf, "_router", lambda: fin), \
                mock.patch.object(lf, "_log_event", lambda ev, **kw: logged.append(kw)):
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
        self.assertEqual(calls, [])
        self.assertEqual(logged[-1]["skipped"], {str(B): "results_screen"})
        self.assertIn(B, lf._PARTY_AFTER_RESULTS)
        # its ExitGame (Continue) came in here: past the results screen even if the worker still lists it
        lf._exit_seen.add(self.s[B].launch_id)
        self.addCleanup(lf._exit_seen.discard, self.s[B].launch_id)
        with mock.patch.object(lf, "_router", lambda: fin):
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
        self.assertEqual(calls, [B])

    def test_a_member_on_the_results_screen_follows_once_back_in_the_lobby(self):
        """Dec 15, a player: Continue after the level-up screen dropped them into the leader's new lobby
        with the top menu greyed out. Now they're taken along when their lobby comes back."""
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.s[B].got.clear()
        calls = []
        saved = lf.quick_match_enter_room
        lf.quick_match_enter_room = lambda s, p: (calls.append(s.account_id), [b"\x41member"])[1]
        self.addCleanup(setattr, lf, "quick_match_enter_room", saved)
        self.addCleanup(lf._PARTY_AFTER_RESULTS.clear)
        lf._PARTY_QUEUE[A] = (b"\x41\x00\x01\x01", time.time())
        lf._KEEP["party_enter_users"] = lambda s: [b"\x3droom"]
        lf._PARTY_AFTER_RESULTS[B] = (A, time.time())
        done = threading.Event()
        real_timer = threading.Timer

        def now_timer(delay, fn, *a, **kw):
            t = real_timer(0, lambda: (fn(), done.set()))
            return t
        with mock.patch.object(lf.threading, "Timer", now_timer), \
                mock.patch.object(lf, "_worker_match_accounts", lambda: set()):
            lf.party_follow_after_results(self.s[B])
            self.assertTrue(done.wait(5))
        self.assertEqual(calls, [B])
        self.assertEqual(self.s[B].got, [b"\x41member", b"\x3droom"])
        self.assertNotIn(B, lf._PARTY_AFTER_RESULTS)
        # too late (the leader queued over PARTY_STANDBY_WITHIN ago): nothing
        calls.clear()
        lf._PARTY_AFTER_RESULTS[B] = (A, time.time() - lf.PARTY_STANDBY_WITHIN - 5)
        lf.party_follow_after_results(self.s[B])
        self.assertEqual(calls, [])

    def test_the_leaders_searching_starts_the_members_countdown(self):
        """Oct 26: a player sat in the room for 2.5 minutes until they
        clicked "searching" themselves; only the leader's 46 counted down."""
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        saved = lf.quick_match_enter_room
        lf.quick_match_enter_room = lambda s, p: [b"\x41member"]
        self.addCleanup(setattr, lf, "quick_match_enter_room", saved)
        self.addCleanup(lf._PARTY_PULLED.clear)
        lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
        self.assertEqual([s.account_id for s in lf.party_standby_members(self.s[B])], [])   # not the leader
        self.assertEqual([s.account_id for s in lf.party_standby_members(self.s[A])], [B])
        self.assertEqual(lf.party_standby_members(self.s[A]), [])        # once per Quick Match
        # a member who already clicked "searching" keeps their own countdown
        lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
        lf._standby_started[self.s[B].launch_id] = 1.0
        self.addCleanup(lf._standby_started.pop, self.s[B].launch_id, None)
        self.assertEqual(lf.party_standby_members(self.s[A]), [])

    def test_a_member_on_their_way_gets_no_second_countdown(self):
        """Dec 24, our own test: the member's own countdown was over and their game loading when the leader's 46 came."""
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        self.addCleanup(lf._PARTY_PULLED.clear)
        with mock.patch.object(lf, "quick_match_enter_room", lambda s, p: [b"\x41member"]), mock.patch.dict(lf._PLACED, clear=True):
            lf._PLACED[B] = (time.monotonic() - 60.0, None, 1)               # the match before this one
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
            self.assertEqual([s.account_id for s in lf.party_standby_members(self.s[A])], [B])
            lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [])
            lf._PLACED[B] = (time.monotonic(), None, 1)                      # their StartGame is out
            self.assertEqual(lf.party_standby_members(self.s[A]), [])

    def test_joining_while_the_leader_plays_follows_into_the_match(self):
        """Oct 25: a player accepted 10 s after the leader queued and was
        left in the lobby with Join greyed out."""
        from sightline_dev import matchstate
        calls = []
        saved = lf.quick_match_enter_room
        lf.quick_match_enter_room = lambda s, p: (calls.append((s.account_id, p)), [b"\x41member"])[1]
        self.addCleanup(setattr, lf, "quick_match_enter_room", saved)
        lf.party_msg(self.s[A], invite(B))
        lf.party_msg(self.s[B], answer(parties.ACCEPT, A))
        lf.party_follow(self.s[A], b"\x41\x00\x01\x01", lambda s: [b"\x3droom"])
        calls.clear()
        saved_players = dict(matchstate.MATCH.players)
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        matchstate.MATCH.players.clear()

        class P:
            account_id = A
        matchstate.MATCH.players[b"A"] = P()             # the leader is in a match
        lf.party_msg(self.s[A], invite(C))
        lf.party_msg(self.s[C], answer(parties.ACCEPT, A))
        self.s[C].got.clear()
        self.assertTrue(lf._follow_into_match(A, C))
        self.assertEqual(calls, [(C, b"\x41\x00\x01\x01")])
        self.assertEqual(self.s[C].got, [b"\x41member", b"\x3droom"])
        # not when the leader isn't playing, or for the leader
        matchstate.MATCH.players.clear()
        self.assertFalse(lf._follow_into_match(A, C))
        self.assertFalse(lf._follow_into_match(A, A))


if __name__ == "__main__":
    unittest.main()
