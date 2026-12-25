# SPDX-License-Identifier: AGPL-3.0-only
"""Bots spawn facing the way official spawns faced (Oct 31: they
spawned looking behind)."""
import struct
import unittest

from sightline_dev import bots


class SpawnFacing(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("spawn_yaw_hook", "spawn_pool")}
        self.addCleanup(lambda: bots._STATE.update(self.saved))

    def test_official_yaw_first(self):
        bots._STATE["spawn_yaw_hook"] = lambda pos: -95.0
        self.assertEqual(bots.spawn_facing((0, 0, 0)), -95.0)
        self.assertEqual(bots._face_u16(-95.0), round((360 - 95) / 360 * 65536) & 0xFFFF)

    def test_else_the_middle_of_the_spawns(self):
        bots._STATE["spawn_yaw_hook"] = lambda pos: None
        bots._STATE["spawn_pool"] = {"all": [[0, 0, 1000], [0, 0, 3000]]}
        # from (0, 0, 0) the middle (0, 2000) is straight ahead (+z): yaw 0
        self.assertAlmostEqual(bots.spawn_facing((0, 0, 0)), 0.0, places=3)
        # from (0, 0, 4000) it's behind (-z): 180
        self.assertAlmostEqual(abs(bots.spawn_facing((0, 0, 4000))), 180.0, places=1)

    def test_set_spawn_writes_the_block_and_the_state_yaw(self):
        bots._STATE["spawn_yaw_hook"] = lambda pos: 90.0
        blk = bytearray(200)
        struct.pack_into("<f", blk, 0, 1.0)
        ent = 0x7E01
        with bots._STATE["lock"]:
            bots._STATE["bots"][ent] = {"block": None, "team": 0}
        self.addCleanup(bots._STATE["bots"].pop, ent, None)
        bots.set_spawn(ent, (10, 20, 30))
        b = bots._STATE["bots"][ent]
        self.assertEqual(b["spawn_yaw"], bots._face_u16(90.0))


if __name__ == "__main__":
    unittest.main()
