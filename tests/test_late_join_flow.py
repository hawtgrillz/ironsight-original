# SPDX-License-Identifier: AGPL-3.0-only
"""A player joining a match under way goes straight into it, as on the
official servers: d0, 94 00, 78 and 3b 0a, never the waiting state 3b 07 nor
94 04 and the countdown 3b 09 (66 of 66 late joins in the replays). Ours
played the countdown and the player could not move (Oct 27)."""
from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def states(out):
    return [m[:2] for m in out if m[:1] in (b"\x3b", b"\x94")]


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LateJoinFlow(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        saved_bots = login_flow.bots.BOTS_ENABLED
        login_flow.bots.BOTS_ENABLED = False
        self.addCleanup(setattr, login_flow.bots, "BOTS_ENABLED", saved_bots)
        self.first = FakeSession(b"F" * 16, 41)
        self.late = FakeSession(b"J" * 16, 42)
        # other tests use the same launch ids; one left over as finished made
        # the running match look over (flaky in the full run, Oct 30)
        saved_finished = set(login_flow._finished)
        login_flow._finished.difference_update({self.first.launch_id, self.late.launch_id})
        self.addCleanup(lambda: (login_flow._finished.clear(), login_flow._finished.update(saved_finished)))
        login_flow._round_started.difference_update({self.first.launch_id, self.late.launch_id})
        # the background thread's _reap_silent drops a player whose last UDP
        # (another test's, same launch id) is long past: the running match
        # then looked new (flaky in the full run, Oct 31)
        for d in (login_flow._udp_seen, login_flow._entered_at):
            for k in (self.first.launch_id, self.late.launch_id):
                d.pop(k, None)
        self.addCleanup(lambda: [d.pop(k, None) for d in (login_flow._round_clock, login_flow._match_mode)
                                 for k in (self.first.launch_id, self.late.launch_id)])
        self.addCleanup(lambda: [login_flow._round_started.discard(k)
                                 for k in (self.first.launch_id, self.late.launch_id)])
        self.addCleanup(lambda: [login_flow._late_opening.pop(a, None) for a in (41, 42)])

    def running_match(self, mode=1):
        other = matchstate.Player(self.first.launch_id, 41, "f", matchstate.FIRST_ENTITY + 0x10, 0, self.first)
        matchstate.MATCH.players[self.first.launch_id] = other
        login_flow._round_clock[self.first.launch_id] = time.monotonic() - 60
        login_flow._match_mode[self.first.launch_id] = mode
        login_flow._match_mode[self.late.launch_id] = mode
        return other

    def test_late_joiner_skips_the_waiting_state_and_the_countdown(self):
        other = self.running_match()
        opening = login_flow.match_opening(42, matchstate.FIRST_ENTITY, (other,), 1)
        self.assertNotIn(b"\x3b\x07", states(opening))
        self.assertEqual(opening[-1], b"\x78")
        start = login_flow.round_start(self.late)
        self.assertEqual(states(start), [b"\x94\x00", b"\x3b\x0a"])
        self.assertEqual(start[1][:1], b"\xd0")
        self.assertEqual(start[3][:1], b"\xd0")

    def test_new_match_keeps_the_countdown(self):
        opening = login_flow.match_opening(41, matchstate.FIRST_ENTITY, (), 1)
        self.assertIn(b"\x3b\x07", states(opening))
        login_flow._match_mode[self.first.launch_id] = 1
        start = login_flow.round_start(self.first)
        self.assertEqual(states(start)[:3], [b"\x94\x04", b"\x3b\x09", b"\x3b\x0a"])

    def test_the_round_goes_live_when_the_countdown_ends(self):
        # Nov 10, a player: a report (official: 3b 0a 4.0 s after 3b 09)
        from unittest import mock
        settings = dict(login_flow.match_settings(), countdown_live_wait=True)
        p = mock.patch.object(login_flow, "match_settings", lambda: settings)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(login_flow, "COUNTDOWN_LIVE_SECONDS", 0.05)
        q.start()
        self.addCleanup(q.stop)
        me = matchstate.Player(self.first.launch_id, 41, "f", matchstate.FIRST_ENTITY, 0, self.first)
        matchstate.MATCH.players[self.first.launch_id] = me
        login_flow.match_opening(41, matchstate.FIRST_ENTITY, (), 1)
        login_flow._match_mode[self.first.launch_id] = 1
        login_flow._need_sent.discard(self.first.launch_id)
        reset = login_flow.tdm_map_reset(login_flow.current_map(), 1)
        self.assertTrue(reset)
        start = login_flow.round_start(self.first)
        self.assertEqual(states(start), [b"\x94\x04", b"\x3b\x09"])     # the countdown only
        # the map's start triggers come with the 3b 0a, not the countdown
        # (official: 11-12 ms after it; Nov 11, a player: grey until the Objective)
        self.assertFalse([m for m in start if m in reset])
        self.assertEqual(login_flow.need_no_players(self.first), [])     # no 3b 0a on the first f3
        time.sleep(0.3)
        pushed = self.first.pushed
        i = max(n for n, m in enumerate(pushed) if m == b"\x3b\x0a")
        self.assertEqual((pushed[i - 1][:1], pushed[i + 1][:1]), (b"\xd0", b"\xd0"))
        self.assertEqual(pushed[i + 2:i + 2 + len(reset)], reset)
        login_flow._need_sent.discard(self.first.launch_id)

    def test_map_triggers_with_the_countdown_when_asked(self):
        from unittest import mock
        settings = dict(login_flow.match_settings(), countdown_live_wait=True, map_reset_at_live=False)
        p = mock.patch.object(login_flow, "match_settings", lambda: settings)
        p.start()
        self.addCleanup(p.stop)
        me = matchstate.Player(self.first.launch_id, 41, "f", matchstate.FIRST_ENTITY, 0, self.first)
        matchstate.MATCH.players[self.first.launch_id] = me
        login_flow.match_opening(41, matchstate.FIRST_ENTITY, (), 1)
        login_flow._match_mode[self.first.launch_id] = 1
        reset = login_flow.tdm_map_reset(login_flow.current_map(), 1)
        start = login_flow.round_start(self.first)
        self.assertEqual(start[2:2 + len(reset)], reset)
        login_flow._live_pending.pop(self.first.launch_id, None)

    def test_opened_as_new_but_the_match_got_going_meanwhile(self):
        """Loaded alongside the first player: their opening had 3b 07, so
        the countdown still comes (a game in state 7 needs it)."""
        opening = login_flow.match_opening(42, matchstate.FIRST_ENTITY, (), 1)
        self.assertIn(b"\x3b\x07", states(opening))
        self.running_match()
        start = login_flow.round_start(self.late)
        self.assertEqual(states(start)[:3], [b"\x94\x04", b"\x3b\x09", b"\x3b\x0a"])

    def entry_score(self, opening):
        m = next(m for m in opening if m[:1] == b"\x3e")
        return struct.unpack_from("<II", m, 5)

    def test_round_score_at_entry(self):
        """Nov 3, a player: joining S&D or Secure Point
        under way showed 0-0 until the round ended. The official server put
        the rounds won in the EnterGame batch's 3e (45.rep, 6:4)."""
        snd, scp = login_flow.snd, login_flow.scp
        saved = (dict(snd.S), dict(scp.S))
        self.addCleanup(lambda: (snd.S.clear(), snd.S.update(saved[0]), scp.S.clear(), scp.S.update(saved[1])))
        for mode, mod in ((5, snd), (14, scp)):
            mod.S.clear()
            mod.S.update(phase="live", score={0: 4, 1: 2})
            other = self.running_match(mode)
            self.assertEqual(self.entry_score(login_flow.match_opening(42, matchstate.FIRST_ENTITY, (other,), mode)), (4, 2))
            # a new match: 0-0 whatever the last one left
            self.assertEqual(self.entry_score(login_flow.match_opening(41, matchstate.FIRST_ENTITY, (), mode)), (0, 0))
            matchstate.MATCH.players.clear()

    def test_setting_turns_it_off(self):
        saved = login_flow.match_settings
        login_flow.match_settings = lambda: dict(saved(), late_join_flow=False)
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        other = self.running_match()
        opening = login_flow.match_opening(42, matchstate.FIRST_ENTITY, (other,), 1)
        self.assertIn(b"\x3b\x07", states(opening))
        start = login_flow.round_start(self.late)
        self.assertIn(b"\x3b\x09", states(start))


if __name__ == "__main__":
    unittest.main()
