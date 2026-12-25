# SPDX-License-Identifier: AGPL-3.0-only
"""The start of a match (Dec 22): no bot stands inside the player ("starts_apart"), and no yellow outline before the match is
live ("no_outline_before_start")."""
import math
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class StartPlaces(unittest.TestCase):
    def setUp(self):
        self.ms = {"map": 1014, "bots_per_team": 6}
        for p in (mock.patch.object(login_flow, "match_settings", lambda: self.ms), mock.patch.object(bots, "BOTS_ENABLED", True),
                  mock.patch.object(login_flow, "REPLAY_PATH", str(REPLAY))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.clear)
        self.clear()

    def clear(self):
        matchstate.MATCH.players.clear()
        bots._STATE["bots"].clear()
        bots._PLAYERS.clear()
        bots._RESERVED.clear()
        bots._STATE["starts_apart"] = False
        bots._STATE["live_at"] = None

    def nearest(self, mode):
        """(cm to the nearest bot, the smallest distance between two bots)"""
        self.clear()
        login_flow.new_match()
        m = next(x for x in login_flow.match_opening(5, mode=mode) if x[0] == 0x77)
        _d, end = login_flow.parse_loadout_block(m, 23)
        me = struct.unpack_from("<3f", m, end - bots.tail_len(m, end) + 8)
        at = [b["pos"] for b in bots._STATE["bots"].values()]
        self.assertEqual(len(at), 12)
        return min(math.dist(me, p) for p in at), min(math.dist(p, q) for i, p in enumerate(at) for q in at[:i])

    def test_the_sixth_bot_stood_inside_the_player(self):
        self.assertLess(self.nearest(17)[0], 2)

    def test_nobody_on_the_same_spot(self):
        self.ms["starts_apart"] = True
        for mp in (1001, 1014, 1024):
            self.ms["map"] = mp
            for mode in (1, 17, 18):
                me, others = self.nearest(mode)
                self.assertGreater(me, 60, (mp, mode))
                self.assertGreater(others, 60, (mp, mode))

    def test_a_player_whose_point_is_taken(self):
        side = [[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [300.0, 0.0, 0.0]]
        bots._STATE["starts_apart"] = True
        bots._STATE["bots"][7] = {"hp": 100, "pos": [0, 0, 0], "team": 1}
        self.assertEqual(bots.start_apart(side[0], side, 99), side[1])
        self.assertIs(bots.start_apart(side[1], side, 99), side[1])           # a neighbour a metre away is no reason
        bots._STATE["starts_apart"] = False
        self.assertIs(bots.start_apart(side[0], side, 99), side[0])

    def two_at_once(self, mode, teams):
        """(cm to the nearest bot for each of two players, their points as told) when the second is announced to the first
        before the first one's opening has set the bots up."""
        self.clear()
        login_flow.new_match()
        spawns = login_flow.map_spawns(mode=mode)
        ents = (1201, 1217)
        for i, e in enumerate(ents):
            matchstate.MATCH.players[f"p{i}"] = mock.Mock(entity=e, account_id=5 + i, launch_id=f"p{i}", team=teams[i])
        told = login_flow._join_spawn(spawns, teams[1], 1, ents[1], False)
        bots._STATE["bots"].clear()
        with mock.patch.object(login_flow, "_player_name", lambda *a, **k: "P", create=True):
            login_flow._setup_bots(login_flow._replay_records(login_flow.REPLAY_PATH), 0, mode=mode, humans=2)
        first = login_flow._join_spawn(spawns, teams[0], 0, ents[0], False)
        self.assertEqual(told, login_flow._join_spawn(spawns, teams[1], 1, ents[1], False))   # still theirs
        at = [b["pos"] for b in bots._STATE["bots"].values()]
        self.assertGreaterEqual(len(at), 10)
        return [min(math.dist(p, b) for b in at) for p in (first, told)] + [math.dist(first, told)]

    def test_two_players_who_load_at_the_same_moment(self):
        self.ms["map"] = 1001
        self.assertLess(self.two_at_once(4, (1, 0))[1], 2)           # (our own test, sweep_04: a bot in the second one's camera)
        self.ms["starts_apart"] = True
        for mp in (1001, 1006, 1014, 1024):
            self.ms["map"] = mp
            for mode in (1, 4, 7, 5):
                for teams in ((1, 0), (0, 1), (1, 1), (0, 0)):
                    self.assertGreater(min(self.two_at_once(mode, teams)), 60, (mp, mode, teams))

    def test_no_outline_before_the_start(self):
        ent = matchstate.FIRST_ENTITY
        self.assertEqual([m[:1] for m in login_flow.join_protection(ent) + login_flow.joined_and_moving(ent)], [b"\xba", b"\xba"])
        self.ms["no_outline_before_start"] = True
        self.assertEqual(login_flow.join_protection(ent), [])
        self.assertTrue(bots._protected(bots._PLAYERS[ent]))                    # still unhittable
        self.assertEqual(login_flow.joined_and_moving(ent), [])
        bots._STATE["live_at"] = time.monotonic() - 1                           # who joins a live match gets it as before
        self.assertEqual([m[:1] for m in login_flow.join_protection(ent) + login_flow.joined_and_moving(ent)], [b"\xba", b"\xba"])


if __name__ == "__main__":
    unittest.main()
