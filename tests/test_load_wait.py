# SPDX-License-Identifier: AGPL-3.0-only
"""A new match starts for everyone at once, when every player has loaded
(Nov 11, with the original's screenshot). Official: 94 04 + 3b 09 to all once the
last game sent its f3 0x48 (or the wait ran out); "load_wait"."""
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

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


class Base(unittest.TestCase):
    LAUNCHES = (b"A" * 16, b"B" * 16)
    ACCOUNTS = (61, 62)

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        saved_bots = login_flow.bots.BOTS_ENABLED
        login_flow.bots.BOTS_ENABLED = False
        self.addCleanup(setattr, login_flow.bots, "BOTS_ENABLED", saved_bots)
        self.settings = dict(login_flow.match_settings(), load_wait=True, load_wait_max=0.4, countdown_live_wait=False)
        p = mock.patch.object(login_flow, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)
        login_flow._LOAD_WAIT.clear()
        self.addCleanup(login_flow._LOAD_WAIT.clear)
        self.a = FakeSession(self.LAUNCHES[0], self.ACCOUNTS[0])
        self.b = FakeSession(self.LAUNCHES[1], self.ACCOUNTS[1])
        for i, s in enumerate((self.a, self.b)):
            for table in (login_flow._round_started, login_flow._need_sent, login_flow._finished):
                table.discard(s.launch_id)
            login_flow._match_mode[s.launch_id] = 1
            # no UDP record from another test's player with the same launch:
            # a tick still running from an earlier test (the silent-player
            # check) dropped them from the match half way through this one
            # (MATCH.by_launch None in loaded(), now and then in the full suite)
            login_flow._udp_seen.pop(s.launch_id, None)
            login_flow._entered_at.pop(s.launch_id, None)
            login_flow._udp_never_out.discard(s.launch_id)
            matchstate.MATCH.players[s.launch_id] = matchstate.Player(
                s.launch_id, s.account_id, "p%d" % i, matchstate.FIRST_ENTITY + 0x10 * i, i, s)
            self.addCleanup(lambda s=s: [t.pop(s.launch_id, None) for t in (login_flow._match_mode, login_flow._round_clock)])
            self.addCleanup(lambda s=s: [t.discard(s.launch_id) for t in (login_flow._round_started, login_flow._need_sent)])

    def loaded(self, s):
        ent = matchstate.MATCH.by_launch(s.launch_id).entity
        login_flow._load_wait_note(s, b"\xf3" + struct.pack("<IB", ent, login_flow.LOAD_DONE) + b"\x00")


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LoadWait(Base):
    def test_the_round_starts_when_the_last_one_has_loaded(self):
        login_flow._load_wait_join(self.a, False)
        login_flow._load_wait_join(self.b, False)
        self.assertEqual(login_flow.round_start_when_loaded(self.a), [])      # A in: waits for B
        self.loaded(self.a)
        self.assertEqual(login_flow.need_no_players(self.a), [])            # not live either
        self.assertEqual(self.a.pushed, [])
        self.assertEqual(login_flow.round_start_when_loaded(self.b), [])
        self.loaded(self.b)                                                  # the last one: both start
        for s in (self.a, self.b):
            self.assertEqual(states(s.pushed)[:2], [b"\x94\x04", b"\x3b\x09"], s.launch_id)
        self.assertEqual(login_flow.round_start_when_loaded(self.a), [])     # once only

    def test_the_wait_runs_out(self):
        login_flow._load_wait_join(self.a, False)
        login_flow._load_wait_join(self.b, False)                            # B never finishes loading
        login_flow.round_start_when_loaded(self.a)
        self.loaded(self.a)
        self.assertEqual(self.a.pushed, [])
        time.sleep(0.7)
        self.assertEqual(states(self.a.pushed)[:2], [b"\x94\x04", b"\x3b\x09"])
        out = login_flow.round_start_when_loaded(self.b)                     # B comes in later: at once
        self.assertIn(b"\x3b\x09", states(out))

    def test_a_late_joiner_and_the_setting_off_start_at_once(self):
        login_flow._load_wait_join(self.a, True)
        self.assertIn(b"\x94\x04", states(login_flow.round_start_when_loaded(self.a)))
        self.settings["load_wait"] = False
        login_flow._LOAD_WAIT.clear()
        login_flow._load_wait_join(self.b, False)
        self.assertIn(b"\x94\x04", states(login_flow.round_start_when_loaded(self.b)))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class CountdownJoiner(Base):
    """Nov 11, a player (the test server, two clips): a second player came in during
    the first one's start countdown, got the late joiners' at-once start and
    walked about while everyone else, bots included, still counted down. They
    aren't a late joiner now: they count down, live with the others."""
    # launches of their own: other tests' timers work on A*16 / B*16
    LAUNCHES = (b"countdown-join-a", b"countdown-join-b")
    ACCOUNTS = (9061, 9062)

    def setUp(self):
        super().setUp()
        self.settings.update(countdown_live_wait=True, load_wait=False)
        for s in (self.a, self.b):
            self.addCleanup(login_flow._live_pending.pop, s.launch_id, None)
            self.addCleanup(login_flow._live_end.pop, s.launch_id, None)

    def started(self, s):
        out = login_flow.round_start(s)
        self.assertEqual(states(out)[:2], [b"\x94\x04", b"\x3b\x09"])
        self.assertNotIn(b"\x3b\x0a", states(out))
        return out

    def test_a_joiner_in_the_countdown_goes_live_with_the_others(self):
        self.started(self.a)
        others = [p for p in matchstate.MATCH.players.values() if p.launch_id != self.b.launch_id]
        self.assertTrue(login_flow._all_counting_down(others, 1))           # not a late joiner
        time.sleep(1.0)
        self.started(self.b)
        end_a, end_b = login_flow._live_end[self.a.launch_id], login_flow._live_end[self.b.launch_id]
        self.assertAlmostEqual(end_a, end_b, delta=0.05)                     # the same moment
        time.sleep(end_b - time.monotonic() + 0.3)
        for s in (self.a, self.b):
            self.assertIn(b"\x3b\x0a", states(s.pushed), s.launch_id)

    def test_after_the_others_are_live_at_once(self):
        self.started(self.a)
        login_flow._live_pending.pop(self.a.launch_id, None)                 # A is live
        others = [p for p in matchstate.MATCH.players.values() if p.launch_id != self.b.launch_id]
        self.assertFalse(login_flow._all_counting_down(others, 1))           # B is a late joiner
        self.started(self.b)
        self.assertLess(login_flow._live_end[self.b.launch_id] - time.monotonic(),
                        login_flow.JOIN_LIVE_MIN_SECONDS + 0.05)

    def test_alone_a_full_countdown(self):
        login_flow._round_clock.pop(self.b.launch_id, None)
        self.started(self.a)
        self.assertGreater(login_flow._live_end[self.a.launch_id] - time.monotonic(), 3.5)


def read_load_user(m):
    """LoadUser 2a as the game reads it (0x1402eb810): wstr8 name (32 bytes
    at most), u8 percent."""
    assert m[0] == 0x2A
    n = m[1]
    assert n <= 32 and n % 2 == 0
    return m[2:2 + n].decode("utf-16-le"), m[2 + n], len(m) - (3 + n)


class LoadingList(Base):
    """Nov 11, a player's clip of the original start: the grey waiting view lists
    the players still loading ("Loading" and a bar), from the server's
    LoadUser 2a <name> <percent>; each loading game sends LoadingPercent 94
    <percent> on its lobby lane at every 10 %."""
    LAUNCHES = (b"loading-list-a01", b"loading-list-b01")
    ACCOUNTS = (9071, 9072)
    LOADER = 9073

    def setUp(self):
        super().setUp()
        self.settings.update(loading_list=True)
        saved = dict(login_flow._account_handle)
        self.addCleanup(lambda: (login_flow._account_handle.clear(), login_flow._account_handle.update(saved)))
        login_flow._account_handle[self.LOADER] = "loader01"
        login_flow._load_pct.clear()
        self.addCleanup(login_flow._load_pct.clear)
        self.loader = FakeSession(b"loading-list-c01", self.LOADER)     # on its loading screen: lobby lane only

    def rows(self, s):
        return [read_load_user(m) for m in s.pushed if m[:1] == b"\x2a"]

    def test_the_waiting_players_see_each_step(self):
        login_flow._load_wait_join(self.a, False)
        login_flow._load_wait_join(self.b, False)
        self.assertEqual(login_flow.loading_percent(self.loader, b"\x94\x1e"), [])
        login_flow.loading_percent(self.loader, b"\x94\x28")
        for s in (self.a, self.b):
            self.assertEqual(self.rows(s), [("loader01", 30, 0), ("loader01", 40, 0)])
        self.assertEqual(self.loader.pushed, [])
        # a player entering the wait now gets the row in its opening batch
        self.assertEqual([read_load_user(m) for m in login_flow.loading_rows(exclude=self.ACCOUNTS[0])],
                         [("loader01", 40, 0)])

    def test_not_once_the_round_started_or_off(self):
        login_flow._load_wait_join(self.a, False)
        login_flow._LOAD_WAIT["released"] = True
        login_flow.loading_percent(self.loader, b"\x94\x32")
        self.assertEqual(self.rows(self.a), [])
        login_flow._LOAD_WAIT.clear()
        login_flow._load_wait_join(self.a, False)
        self.settings["loading_list"] = False
        login_flow.loading_percent(self.loader, b"\x94\x3c")
        self.assertEqual(self.rows(self.a), [])
        self.assertEqual(login_flow.loading_rows(), [])

    def test_the_match_lanes_94_and_a_player_already_in(self):
        login_flow._load_wait_join(self.a, False)
        login_flow.loading_percent(self.b, b"\x94")                   # the match lane's: no percent
        self.assertEqual(self.rows(self.a), [])
        login_flow.loading_percent(self.b, b"\x94\x64")               # B is in the match: not a loading row
        self.assertEqual(login_flow.loading_rows(exclude=self.ACCOUNTS[0]), [])
        long = FakeSession(b"loading-list-d01", 9074)
        login_flow._account_handle[9074] = "a" * 40
        login_flow.loading_percent(long, b"\x94\x50")
        self.assertEqual(self.rows(self.a)[-1], ("a" * 16, 80, 0))       # the game's 32-byte field


if __name__ == "__main__":
    unittest.main()
