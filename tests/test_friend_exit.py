# SPDX-License-Identifier: AGPL-3.0-only
"""Back in the lobby, friends see it (Nov 5). Only the lobby's friend list said "lobby", and
a game coming back from a match it left doesn't ask for it again: the test
server, Playing from a Tower match left at once until the next
match."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import friends  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16


class ExitToLobby(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.settings = {}
        for name, value in (("friend_presence", lambda aid, state, background=True: self.calls.append((aid, state))),
                            ("match_settings", lambda: dict(self.settings)),
                            ("_router", lambda: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.s = S(41)
        self.addCleanup(lf._exit_seen.discard, self.s.launch_id)

    def test_exit_game_says_lobby(self):
        self.assertEqual(lf.exit_game(self.s), [])
        self.assertEqual(self.calls, [(41, friends.STATE_LOBBY)])

    def test_switch(self):
        self.settings["friend_lobby_on_exit"] = False
        lf.exit_game(self.s)
        self.assertEqual(self.calls, [])


class PartyLeaveEarly(unittest.TestCase):
    """Nov 11, a player: back to the lobby before the match
    ended = out of the party; a leader too, the lead passes on
    ("party_leave_on_exit")."""

    def setUp(self):
        from sightline_dev import matchstate, parties
        self.parties, self.matchstate = parties, matchstate
        self.settings = {"parties": True, "party_leave_on_exit": True}
        self.pushed = []
        for name, value in (("friend_presence", lambda aid, state, background=True: None),
                            ("match_settings", lambda: dict(self.settings)),
                            ("_router", lambda: None),
                            ("_drop_player", lambda p: None),
                            ("_push_aid", lambda aid, msgs: self.pushed.append((aid, list(msgs))))):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        parties.reset()
        self.addCleanup(parties.reset)
        for a in (51, 52, 53):
            if a != 51:
                parties.invite(51, a)
                parties.accept(a, 51)
        saved = dict(matchstate.MATCH.players)
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved)))
        self.s = S(51)
        matchstate.MATCH.players[self.s.launch_id] = matchstate.Player(self.s.launch_id, 51, "a", 0x700, 0, None)
        self.addCleanup(lf._exit_seen.discard, self.s.launch_id)
        self.addCleanup(lf._finished.discard, self.s.launch_id)

    def test_the_leader_leaves_early_and_the_lead_passes(self):
        lf.exit_game(self.s)
        self.assertIsNone(self.parties.leader(51))
        self.assertEqual(self.parties.leader(52), 52)
        self.assertEqual(sorted(self.parties.members(52)), [52, 53])

    def told(self):
        return sum("left your party".encode("utf-16-le") in m for aid, msgs in self.pushed if aid == 51 for m in msgs)

    def test_the_line_about_it(self):
        lf.exit_game(self.s)
        self.assertEqual(self.told(), 1)

    def test_the_line_about_it_can_be_off(self):
        self.settings["party_left_line"] = False
        lf.exit_game(self.s)
        self.assertIsNone(self.parties.leader(51))
        self.assertEqual(self.told(), 0)

    def test_a_finished_match_keeps_the_party(self):
        lf._finished.add(self.s.launch_id)
        lf.exit_game(self.s)
        self.assertEqual(self.parties.leader(52), 51)

    def test_setting_off(self):
        self.settings["party_leave_on_exit"] = False
        lf.exit_game(self.s)
        self.assertEqual(self.parties.leader(52), 51)


if __name__ == "__main__":
    unittest.main()
