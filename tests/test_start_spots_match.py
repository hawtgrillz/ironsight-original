# SPDX-License-Identifier: AGPL-3.0-only
"""Everyone starts on a point of their own, through the real join path (Dec 22; "starts_apart"): AI Team Deathmatch's
sixth bot, a player on NAF, the second player of a side, and a player whose game takes longer to load than a reserved
point is held (bots.RESERVE_SECONDS)."""
import math
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

bots, ms = lf.bots, lf.matchstate
REPLAY = Path(_REPLAY_17)
TITAN, ISLAND = 1001, 1014


class S:
    def __init__(self, n):
        self.account_id, self.launch_id, self.push = 9000 + n, bytes([n]) * 8, None


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class StartSpots(unittest.TestCase):
    def setUp(self):
        self.settings = {"bots_per_team": 6, "starts_apart": True}
        real = lf.match_settings
        self.map = TITAN
        for p in (mock.patch.object(lf, "REPLAY_PATH", str(REPLAY)),
                  mock.patch.object(lf, "match_settings", side_effect=lambda: dict(real(), **self.settings)),
                  mock.patch.object(lf, "current_map", side_effect=lambda: self.map),
                  mock.patch.object(ms.MATCH, "players", {}),
                  mock.patch.object(bots, "USE_SIGHT3D", False),
                  mock.patch.object(bots, "BOTS_ENABLED", True),
                  mock.patch.dict(bots._PLAYERS, {}, clear=True),
                  mock.patch.dict(bots._RESERVED, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        lf.new_match()

    def join(self, n, team, mode):
        s = S(n)
        p, others = ms.MATCH.join(s.launch_id, s.account_id, "p%d" % n, s)
        p.team = team
        lf._match_mode[s.launch_id] = mode
        self.addCleanup(lf._match_mode.pop, s.launch_id, None)
        bots.reset_player(p.entity)
        bots._PLAYERS.setdefault(p.entity, {})["team"] = team
        told = None
        if others:
            lf._bots_make_room(team, mode)
            told = self.told(p)
        out = lf.match_opening(s.account_id, p.entity, others, mode)
        enter = next(m for m in out if m[:1] == b"\x77")
        at = self.place(enter, 23)
        if told is not None:
            self.assertEqual(told, at)              # the others see them where they are
        return p, at

    def place(self, m, block_at):
        _d, end = lf.parse_loadout_block(m, block_at)
        return tuple(round(v) for v in struct.unpack_from("<3f", m, end - bots.tail_len(m, end) + 8))

    def told(self, p):
        m = lf.add_player_for(p)[0]
        return self.place(m, lf._parse_add_player(m) + 4)

    def closest(self, *places):
        pts = [tuple(b["spawn"]) for b in bots._STATE["bots"].values()] + list(places)
        self.assertGreater(len(pts), 6)
        return min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[:i])

    def test_ai_team_deathmatch(self):
        self.map = ISLAND
        _p, at = self.join(1, 1, 17)
        self.assertGreater(self.closest(at), 90)

    def test_ai_team_deathmatch_on_naf(self):
        self.map = ISLAND
        _p, at = self.join(1, 0, 17)
        self.assertGreater(self.closest(at), 90)

    def test_a_player_on_naf(self):
        _p, at = self.join(1, 0, 1)
        self.assertGreater(self.closest(at), 90)

    def test_two_on_one_side(self):
        _p, one = self.join(1, 1, 7)
        _q, two = self.join(2, 1, 7)
        self.assertGreater(self.closest(one, two), 90)

    def test_two_on_one_side_the_first_still_loading(self):
        p, one = self.join(1, 1, 7)
        now = time.monotonic
        with mock.patch.object(bots.time, "monotonic", side_effect=lambda: now() + bots.RESERVE_SECONDS + 5):
            _q, two = self.join(2, 1, 7)
            self.assertEqual(self.told(p), one)
        self.assertGreater(self.closest(one, two), 90)

    def test_one_on_each_side(self):
        _p, one = self.join(1, 1, 1)
        _q, two = self.join(2, 0, 1)
        self.assertGreater(self.closest(one, two), 90)


if __name__ == "__main__":
    unittest.main()
