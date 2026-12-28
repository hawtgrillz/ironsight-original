# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 27, two matches with a spectator: the spectator's game had loaded first, alone, and started round 1's countdown while
the players were still loading. Match setting "load_wait_players"."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_load_wait import Base, REPLAY, login_flow, matchstate, states  # noqa: E402

START = [b"\x94\x04", b"\x3b\x09"]


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class SpectatorFirst(Base):
    """a watches, b plays and is on the way."""
    LAUNCHES = (b"spect-first-lna1", b"spect-first-lnb1")
    ACCOUNTS = (9261, 9262)

    def setUp(self):
        super().setUp()
        self.settings.update(load_wait_max=0.4, start_after_loaded_s=0, load_wait_players=True, spectator_round_start=True)
        for t in (login_flow._SCREEN_COMING, login_flow._COMING):
            saved = dict(t)
            t.clear()
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        self.teams = {self.a.account_id: login_flow.SPECTATOR_TEAM, self.b.account_id: 1}
        for p in (mock.patch.object(login_flow, "room_team", lambda a: self.teams.get(a)),
                  mock.patch.object(login_flow, "_player_of", lambda s: matchstate.MATCH.by_launch(s.launch_id)),
                  mock.patch.object(login_flow, "COMING_SECONDS", 1.2)):
            p.start()
            self.addCleanup(p.stop)
        self.players = {s: matchstate.MATCH.players.pop(s.launch_id) for s in (self.a, self.b)}      # nobody is in yet
        for s, p in self.players.items():
            p.team = self.teams[s.account_id]
            login_flow.note_coming(s.account_id)

    def enter(self, s):
        matchstate.MATCH.players[s.launch_id] = self.players[s]
        login_flow._load_wait_join(s, False)

    def watch(self):
        """The spectator comes in and has loaded (a9)."""
        self.enter(self.a)
        return login_flow.spectator_loaded(self.a)

    def test_the_players_are_waited_for(self):
        self.assertEqual(states(self.watch()), [])
        time.sleep(0.6)                                             # past the usual wait
        self.assertEqual(self.a.pushed, [])
        self.assertTrue(login_flow._load_waiting_view(self.a.launch_id))          # "Awaiting other players"
        self.enter(self.b)
        self.assertEqual(login_flow.round_start_when_loaded(self.b), [])
        time.sleep(0.2)                                             # the usual wait counts from the player
        self.assertEqual(self.b.pushed, [])
        self.loaded(self.b)
        for s in (self.a, self.b):                                  # both at once
            self.assertEqual(states(s.pushed)[:2], START)


    def test_a_player_who_never_loads(self):
        self.watch()
        self.enter(self.b)
        time.sleep(0.8)
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_nobody_comes(self):
        self.watch()
        time.sleep(0.8)
        self.assertEqual(self.a.pushed, [])
        time.sleep(0.9)
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_the_player_leaves_before_coming_in(self):
        self.watch()
        self.assertEqual(self.a.pushed, [])
        login_flow.screen_gone(self.b.account_id)
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_only_spectators_on_the_way(self):
        self.teams[self.b.account_id] = login_flow.SPECTATOR_TEAM
        self.watch()
        self.assertEqual(states(self.a.pushed)[:2], START)

    def test_a_player_first_and_a_match_without_spectators(self):
        self.enter(self.b)
        login_flow.round_start_when_loaded(self.b)
        self.loaded(self.b)
        self.assertEqual(states(self.b.pushed)[:2], START)           # as before: a player's game that has loaded

    def test_off_as_before(self):
        self.settings["load_wait_players"] = False
        self.watch()
        self.assertEqual(states(self.a.pushed)[:2], START)


if __name__ == "__main__":
    unittest.main()
