# SPDX-License-Identifier: AGPL-3.0-only
"""Chat 2b relay (Oct 23: chat never reached anyone)."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

# the Oct 23 lobby test: type 0, "gamers?", empty whisper target, 0
SAMPLE = bytes.fromhex("2b000e670061006d006500720073003f0000")
NAMES = {}


def name_of(s):
    return NAMES[s.launch_id]


class Chan:
    lane = "channel"

    def __init__(self, launch, name):
        self.launch_id = launch
        self.account_id = 1
        self.peer = ("127.0.0.1", 1)
        self.got = []
        self.push = self.got.append
        NAMES[launch] = name


def chat(kind, text, target=""):
    t, g = text.encode("utf-16le"), target.encode("utf-16le")
    return b"\x2b" + bytes([kind, len(t)]) + t + bytes([len(g)]) + g + b"\x00"


def parse(msg):
    kind = msg[1]
    n = msg[2]; name = msg[3:3 + n].decode("utf-16le"); o = 3 + n
    m = msg[o]; text = msg[o + 1:o + 1 + m].decode("utf-16le")
    return kind, name, text


class Chat(unittest.TestCase):
    def setUp(self):
        login_flow._live_sessions.clear()
        login_flow._chat_last.clear()
        matchstate.MATCH.players.clear()
        self.a, self.b, self.c = Chan(b"a" * 16, "Zorv."), Chan(b"b" * 16, "player-455bea"), Chan(b"c" * 16, "player-b8f415")
        for s in (self.a, self.b, self.c):
            login_flow._live_sessions[id(s)] = s
        # (Dec 21) nobody is an admin by default any more: this server names one
        p = mock.patch.object(login_flow, "DEFAULT_ADMINS", ("Zorv.",))
        p.start()
        self.addCleanup(p.stop)

    def test_lobby_chat_reaches_everyone_and_the_sender(self):
        out = login_flow.chat_command(self.a, SAMPLE, name_of)
        self.assertEqual(parse(out[0]), (0, "Zorv.", "gamers?"))
        self.assertEqual([parse(m) for m in self.b.got], [(0, "Zorv.", "gamers?")])
        self.assertEqual(len(self.c.got), 1)
        self.assertEqual(self.a.got, [])            # the sender gets it as the reply

    def test_whisper_only_to_the_target(self):
        out = login_flow.chat_command(self.a, chat(4, "hi", "player-455bea"), name_of)
        self.assertEqual(len(self.b.got), 1)
        self.assertEqual(self.c.got, [])
        self.assertEqual(parse(self.b.got[0])[0], 4)          # a whisper to the target
        # the sender's own copy as the sent-whisper line, which the game
        # doesn't file as someone to answer (Oct 31), naming
        # who it went to (Nov 1: it read as a whisper to
        # yourself), as the target's name is written, and nothing else:
        # the Up/Down picker offers the senders of sent lines too, and
        # "To a player" went back as a whisper to "To a player" (Nov 2)
        self.assertEqual(parse(self.b.got[0]), (4, "Zorv.", "hi"))
        self.assertEqual(parse(out[0]), (5, "player-455bea", "hi"))

    def test_a_whisper_to_nobody_names_who_was_typed(self):
        out = login_flow.chat_command(self.a, chat(4, "hi", "Nobody"), name_of)
        self.assertEqual(parse(out[0]), (5, "Nobody", "hi"))

    def test_no_whisper_to_yourself_or_to_nobody(self):
        """Oct 29 (a player): a report"""
        out = login_flow.chat_command(self.a, chat(4, "hi", "zorv."), name_of)
        self.assertEqual([parse(m)[2] for m in out], ["You can't whisper to yourself."])
        self.assertEqual((self.b.got, self.c.got), ([], []))
        login_flow._chat_last.clear()
        out = login_flow.chat_command(self.a, chat(4, "hi", "Nobody"), name_of)
        self.assertEqual(parse(out[-1])[2], "Nobody isn't on this server right now.")

    def test_server_lines_are_not_answerable(self):
        """Oct 31 (a player): arrow-up offered to whisper to Server.
        Server lines go out as type 5, which the game doesn't file, and a
        whisper to Server is answered with a line."""
        out = login_flow.chat_command(self.a, chat(4, "hi", "Server"), name_of)
        self.assertEqual([parse(m)[:2] for m in out], [(6, "Server")])
        self.assertIn("can't be answered", parse(out[0])[2])
        self.assertEqual((self.b.got, self.c.got), ([], []))
        self.assertEqual(login_flow._server_line("x")[1], 6)     # the System line (Nov 4)

    def test_server_lines_as_the_system_line(self):
        """Nov 2 (a player): type 5 lines are on the Whisper channel too,
        whose senders the Up/Down picker offers, so Server still came up.
        "server_line_type": 6 sends the game's System line instead; other
        values fall back to 5."""
        from unittest import mock
        for setting, kind in ((6, 6), (4, 4), (5, 5), ("6", 6), (9, 6), ("x", 6)):
            with mock.patch.object(login_flow, "match_settings", lambda: {"server_line_type": setting}):
                self.assertEqual(parse(login_flow._server_line("hello")), (kind, "Server", "hello"))

    def test_match_chat_stays_in_the_match(self):
        class P:
            def __init__(self, launch): self.launch_id = launch
        matchstate.MATCH.players[self.a.launch_id] = P(self.a.launch_id)
        matchstate.MATCH.players[self.b.launch_id] = P(self.b.launch_id)
        login_flow.chat_command(self.a, chat(0, "gg"), name_of)
        self.assertEqual(len(self.b.got), 1)
        self.assertEqual(self.c.got, [])            # in the lobby, not in that match

    def _match(self, teams):
        class P:
            def __init__(self, launch, team): self.launch_id, self.team = launch, team
        for s, team in zip((self.a, self.b, self.c), teams):
            matchstate.MATCH.players[s.launch_id] = P(s.launch_id, team)

    def test_team_chat_stays_on_the_team(self):
        """Oct 26, a player: team chat reached the other team."""
        self._match((1, 1, 0))
        login_flow.chat_command(self.a, chat(1, "push B"), name_of)
        self.assertEqual([parse(m) for m in self.b.got], [(1, "Zorv.", "push B")])
        self.assertEqual(self.c.got, [])            # the other team

    def test_common_chat_reaches_both_teams(self):
        self._match((1, 1, 0))
        login_flow.chat_command(self.a, chat(0, "gg"), name_of)
        self.assertEqual(len(self.b.got), 1)
        self.assertEqual(len(self.c.got), 1)

    def test_party_chat_without_a_party(self):
        self._match((1, 1, 0))
        out = login_flow.chat_command(self.a, chat(2, "hello"), name_of)
        self.assertEqual(self.b.got + self.c.got, [])
        self.assertEqual(parse(out[0]), (2, "Zorv.", "hello"))
        self.assertIn("party", parse(out[1])[2])

    def test_party_chat_to_the_party(self):
        self.a.account_id, self.b.account_id, self.c.account_id = 11, 12, 13
        orig = login_flow.parties.members
        login_flow.parties.members = lambda aid: [11, 13] if aid in (11, 13) else []
        try:
            login_flow.chat_command(self.a, chat(2, "hello"), name_of)
        finally:
            login_flow.parties.members = orig
        self.assertEqual(self.b.got, [])
        self.assertEqual(len(self.c.got), 1)

    def test_commands_are_not_relayed(self):
        out = login_flow.chat_command(self.a, chat(0, "/kill"), name_of)
        self.assertEqual(out, [])
        self.assertEqual(self.b.got, [])

    def test_only_admins_have_commands(self):
        """Oct 24 night: /kill and /points were free kills and points for
        anyone, /net and /map changed the server for everyone."""
        self.assertTrue(login_flow.chat_admin(self.a, name_of))       # the owner.
        self.assertFalse(login_flow.chat_admin(self.b, name_of))
        out = login_flow.chat_command(self.b, chat(0, "/points"), name_of)
        self.assertEqual(parse(out[0]), (0, "player-455bea", "/points"))      # just chat

    def test_flood_limit(self):
        login_flow.chat_command(self.a, chat(0, "one"), name_of)
        login_flow.chat_command(self.a, chat(0, "two"), name_of)
        self.assertEqual(len(self.b.got), 1)


if __name__ == "__main__":
    unittest.main()
