# SPDX-License-Identifier: AGPL-3.0-only
"""A match connection that died on the way to the player (Dec 26): Exit is answered on the lobby's connection too, and the server
notices such a connection."""
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

LAUNCH = b"d" * 16


def link(lane, launch=LAUNCH):
    s = SimpleNamespace(account_id=7, launch_id=launch, lane=lane, got=[])
    s.push = s.got.append
    return s


class Base(unittest.TestCase):
    def setUp(self):
        self.settings, self.match, self.lobby, self.log = {}, link("primary"), link("channel"), []
        for name, value in (("match_settings", lambda: dict(self.settings)), ("LEAVE_ECHO_EVERY", 0.03),
                            ("LEAVE_ECHO_FOR", 0.4), ("leave_match", lambda _s: None), ("_afk_finish_after", lambda: 60.0),
                            ("_channel_sessions", lambda: [self.lobby]),
                            ("_log_event", lambda ev, **k: self.log.append((ev, k)))):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        lf._link_stalled.pop(LAUNCH, None)
        self.addCleanup(time.sleep, 0.05)                   # the last echo's timer
        self.addCleanup(lf._exit_seen.discard, LAUNCH)
        self.addCleanup(lf._exit_seen.add, LAUNCH)


class Exit(Base):
    def test_a_dead_match_link(self):
        self.assertEqual(lf._leave_match(self.match, b"\x83"), [b"\x83"])       # the answer on the match link, as ever
        self.assertEqual(self.lobby.got, [])
        time.sleep(0.12)
        self.assertEqual(self.lobby.got[:1], [b"\x83"])

    def test_a_game_that_has_left_gets_nothing_more(self):
        lf._leave_match(self.match, b"\x83")
        lf._exit_seen.add(LAUNCH)                                               # its ExitGame 52
        time.sleep(0.1)
        self.assertEqual((self.match.got, self.lobby.got), ([], []))

    def test_not_to_another_game_of_theirs_and_off(self):
        self.lobby = link("channel", b"n" * 16)
        lf._leave_over_lobby(self.match)
        self.assertEqual(self.lobby.got, [])
        self.lobby, self.settings["leave_on_lobby_link"] = link("channel"), False
        lf._leave_over_lobby(self.match)
        self.assertEqual(self.lobby.got, [])


class Noticed(Base):
    def note(self, *doubled):
        for n, d in enumerate(doubled):
            lf._link_note(self.match, {"backoff": d, "rto_ms": 200.0 * 2 ** d, "retrans": 5, "segs_out": 9}, 100.0 + 10 * n)

    def test_once_and_when_it_is_back(self):
        self.note(0, 3, 4, 0, 5, 6, 7, 0, 0)                                    # the player's own numbers: 0 .. 3, 5, 6, 7
        self.assertEqual([e for e, _k in self.log], ["match_link_stalled", "match_link_back"])
        self.assertEqual(self.log[1][1]["seconds"], 30.0)
        self.assertEqual(self.lobby.got, [])

    def test_the_line_goes_over_the_lobbys_link(self):
        self.settings["match_link_line"] = True
        self.note(6, 7)
        self.assertTrue(self.lobby.got)
        self.assertEqual(self.match.got, [])

    def test_a_link_without_these_numbers(self):
        lf._link_note(self.match, {"rtt_ms": 40.0}, 100.0)
        self.assertEqual(self.log, [])


if __name__ == "__main__":
    unittest.main()
