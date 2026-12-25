# SPDX-License-Identifier: AGPL-3.0-only
"""A match only spectators are in goes on, and a spectator isn't taken out as silent (match setting "spectator_quiet")."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, matchstate  # noqa: E402


class Player:
    def __init__(self, team, n):
        self.team, self.entity, self.account_id = team, 0x7E10 + n, 70 + n
        self.launch_id, self.handle, self.session = bytes([n]) * 8, f"p{n}", None


class SpectatorQuiet(unittest.TestCase):
    def setUp(self):
        self.on = True
        self.people = {}
        now = time.monotonic()
        real = lf.match_settings
        self.dropped = []
        self.calls = []
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(real(), spectator_quiet=self.on)),
                  mock.patch.object(matchstate.MATCH, "players", self.people),
                  mock.patch.object(lf, "player_team", lambda p: p.team),
                  mock.patch.object(lf, "_drop_player", self.dropped.append),
                  mock.patch.object(lf, "udp_never_out", lambda p, s: self.dropped.append(p)),
                  mock.patch.object(lf, "_push_tcp", lambda p, m: None),
                  mock.patch.object(lf, "_broadcast", lambda m: None),
                  mock.patch.object(lf, "periodic_updates", lambda p: []),
                  mock.patch.object(lf, "_run_match_ticks", lambda: self.calls.append("ticks")),
                  mock.patch.object(bots, "combat_tick", lambda *a: self.calls.append("combat")),
                  mock.patch.object(bots, "regen_tick", lambda: []),
                  mock.patch.object(bots, "run_timers", lambda: None),
                  mock.patch.object(bots, "is_live", lambda: False),
                  mock.patch.object(bots, "go_live", lambda s: self.calls.append(("live", s))),
                  mock.patch.dict(lf._round_clock, {}), mock.patch.dict(lf._udp_seen, {}),
                  mock.patch.dict(lf._entered_at, {}), mock.patch.dict(lf._bot_pump, {})):
            p.start()
            self.addCleanup(p.stop)
        self.now = now

    def put(self, team, n, silent=100.0):
        p = Player(team, n)
        self.people[p.launch_id] = p
        lf._round_clock[p.launch_id] = self.now - 100
        lf._entered_at[p.launch_id] = self.now - 110
        lf._udp_seen[p.launch_id] = self.now - silent
        return p

    def test_silent_spectator_stays(self):
        self.put(lf.SPECTATOR_TEAM, 1)
        gone = self.put(1, 2)
        lf._reap_silent(self.now)
        self.assertEqual(self.dropped, [gone])

    def test_off_as_before(self):
        self.on = False
        p = self.put(lf.SPECTATOR_TEAM, 1)
        lf._reap_silent(self.now)
        self.assertEqual(self.dropped, [p])
        self.assertEqual(lf._watched_beat(self.now), 0)

    def test_spectators_alone_drive_the_match(self):
        p = self.put(lf.SPECTATOR_TEAM, 1)
        self.assertEqual(lf._watched_beat(self.now), 1)
        self.assertEqual(self.calls, [("live", 0.0), "combat", "ticks"])
        self.assertEqual(lf._bot_pump[p.launch_id]["rx"], self.now)

    def test_players_drive_it_themselves(self):
        self.put(lf.SPECTATOR_TEAM, 1)
        self.put(0, 2)
        self.assertEqual(lf._watched_beat(self.now), 0)
        self.assertEqual(self.calls, [])

    def test_nothing_before_the_round(self):
        p = self.put(lf.SPECTATOR_TEAM, 1)
        del lf._round_clock[p.launch_id]
        self.assertEqual(lf._watched_beat(self.now), 0)


if __name__ == "__main__":
    unittest.main()
