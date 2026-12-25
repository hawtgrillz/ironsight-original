# SPDX-License-Identifier: AGPL-3.0-only
"""The first spawn faces the way official spawns faced (Nov 14; the
EnterGame block kept the recorded player's own facing, -4 degrees)."""
import os
import struct
import unittest
from unittest import mock

from sightline_dev import bots
from sightline_dev import login_flow as lf
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAY = _REPLAY_17

SPAWNS = {"team_a": [[100.0, 0.0, 200.0]], "team_b": [[-100.0, 0.0, -200.0]],
          "all": [[100.0, 0.0, 200.0], [-100.0, 0.0, -200.0]]}


def _rot(body, block_at):
    _d, end = lf.parse_loadout_block(body, block_at)
    return struct.unpack_from("<3f", body, end - bots.tail_len(body, end) + 20)


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class FirstSpawnFacing(unittest.TestCase):
    def setUp(self):
        saved_path, saved_t = lf.REPLAY_PATH, dict(lf._TEMPLATE)
        lf.REPLAY_PATH = REPLAY
        lf._TEMPLATE.clear()

        def restore():
            lf.REPLAY_PATH = saved_path
            lf._TEMPLATE.clear()
            lf._TEMPLATE.update(saved_t)
        self.addCleanup(restore)
        af = lf._templates().get("af")
        if not af:
            self.skipTest("no recorded AddPlayer here")
        ent = lf._parse_add_player(af)
        self.body, self.block_at = af, ent + 4
        saved = {k: bots._STATE.get(k) for k in ("spawn_yaw_hook", "spawn_pool", "spread_start")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        bots._STATE["spread_start"] = False
        for p in (mock.patch.object(lf, "map_spawns", lambda *a, **k: SPAWNS),
                  mock.patch.object(lf, "_join_spawn", lambda *a, **k: [100.0, 0.0, 200.0]),
                  mock.patch.object(lf, "current_map", lambda: 1007)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_official_spawns_facing(self):
        with mock.patch.object(lf, "spawn_yaw", lambda m, pos: 135.0), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf._spawn_player(self.body, self.block_at, 0, 1, 0x4B1)
        self.assertEqual(_rot(out, self.block_at), (0.0, 135.0, 0.0))

    def test_else_the_middle_of_the_spawns(self):
        bots._STATE["spawn_yaw_hook"] = lambda pos: None
        bots._STATE["spawn_pool"] = {"all": [[100.0, 0.0, 2200.0], [100.0, 0.0, 4200.0]]}
        with mock.patch.object(lf, "spawn_yaw", lambda m, pos: None), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf._spawn_player(self.body, self.block_at, 0, 1, 0x4B1)
        self.assertAlmostEqual(_rot(out, self.block_at)[1], 0.0, places=3)     # straight ahead (+z)

    def test_off(self):
        before = _rot(self.body, self.block_at)
        with mock.patch.object(lf, "spawn_yaw", lambda m, pos: 135.0), \
                mock.patch.object(lf, "match_settings", lambda: {"first_spawn_facing": False}):
            out = lf._spawn_player(self.body, self.block_at, 0, 1, 0x4B1)
        self.assertEqual(_rot(out, self.block_at), before)


if __name__ == "__main__":
    unittest.main()
