# SPDX-License-Identifier: AGPL-3.0-only
"""The Stalker drone (Oct 25): the server picks its target, 99 01 <obj> 7 <target> <ms>."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, drones  # noqa: E402

OBJ, OWNER = 0x6A25, 0x401


def state(s):
    return b"\x99\x01" + struct.pack("<II", OBJ, s)


class Stalker(unittest.TestCase):
    def setUp(self):
        self.addCleanup(drones._OBJ.pop, OBJ, None)
        drones._OBJ[OBJ] = {"owner": OWNER, "drone": 24, "called": True,
                            "last12": struct.pack("<3h3h", 1000, 0, 1000, 0, 0, 0)}
        self.saved = dict(bots._PLAYERS), dict(bots._STATE["bots"]), bots._STATE.get("ffa")
        self.addCleanup(self.restore)
        bots._PLAYERS.clear()
        bots._STATE["bots"].clear()
        bots._STATE["ffa"] = False
        bots._PLAYERS[OWNER] = {"team": 1, "pos": [0, 0, 0]}
        self.addCleanup(setattr, bots, "_GRID", bots._GRID)
        bots._GRID = None                      # line of sight: open ground
        saved_3d = bots._STATE.get("sight3d")   # a map grid another test opened would block the sight lines
        self.addCleanup(bots._STATE.__setitem__, "sight3d", saved_3d)
        bots._STATE["sight3d"] = None

    def restore(self):
        bots._PLAYERS.clear(); bots._PLAYERS.update(self.saved[0])
        bots._STATE["bots"].clear(); bots._STATE["bots"].update(self.saved[1])
        bots._STATE["ffa"] = self.saved[2]

    def test_nothing_until_it_searches(self):
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 100, "pos": [1500, 0, 1000]}
        self.assertEqual(drones.stalker_targets(bots.stalker_victim), [])
        drones.object_state(state(3))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim), [])

    def test_searching_picks_the_nearest_enemy_once(self):
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 100, "pos": [2500, 0, 1000]}
        bots._STATE["bots"][0x2002] = {"team": 0, "hp": 100, "pos": [1600, 0, 1000]}
        bots._STATE["bots"][0x2003] = {"team": 1, "hp": 100, "pos": [1100, 0, 1000]}     # a teammate
        bots._PLAYERS[0x411] = {"team": 0, "pos": [4000, 0, 1000]}                      # too far
        drones.object_state(state(4))
        out = drones.stalker_targets(bots.stalker_victim)
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<III", out[0], 2), (OBJ, 7, 0x2002))
        self.assertEqual(len(out[0]), 18)
        self.assertEqual(drones.stalker_targets(bots.stalker_victim), [])     # it has one
        drones.object_state(state(5))                                         # chasing
        bots._STATE["bots"][0x2002]["hp"] = 0                                 # the target dies
        drones.object_state(state(3))
        drones.object_state(state(4))                                         # searching again
        out = drones.stalker_targets(bots.stalker_victim)
        self.assertEqual(struct.unpack_from("<I", out[0], 10)[0], 0x2001)

    def test_no_enemy_in_reach(self):
        drones.object_state(state(4))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim), [])

    def test_other_drones_are_not_stalkers(self):
        drones._OBJ[OBJ]["drone"] = 35
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 100, "pos": [1500, 0, 1000]}
        drones.object_state(state(4))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim), [])


class Crawler(Stalker):
    def setUp(self):
        super().setUp()
        drones._OBJ[OBJ].update(drone=20, called_at=100.0)

    def test_searching_picks_the_nearest_enemy_once(self):
        bots._STATE["bots"][0x2002] = {"team": 0, "hp": 100, "pos": [1600, 0, 1000]}
        drones.object_state(state(4))
        out = drones.stalker_targets(bots.stalker_victim, now=101.0)
        self.assertEqual(struct.unpack_from("<III", out[0], 2), (OBJ, 6, 0x2002))

    def test_no_enemy_in_reach(self):
        drones.object_state(state(4))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim, now=101.0), [])
        out = drones.stalker_targets(bots.stalker_victim, now=105.5)          # its 5 s are up
        self.assertEqual(struct.unpack_from("<III", out[0], 2), (OBJ, 6, 0))
        drones.object_state(state(4))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim, now=106.0), [])   # once

    def test_nothing_until_it_searches(self):
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 100, "pos": [1500, 0, 1000]}
        self.assertEqual(drones.stalker_targets(bots.stalker_victim, now=101.0), [])

    def test_only_someone_close(self):
        # official picks: 14-695 cm from the Crawler; a Stalker's reach is 20 m
        bots._STATE["bots"][0x2002] = {"team": 0, "hp": 100, "pos": [2200, 0, 1000]}     # 12 m away
        drones.object_state(state(4))
        self.assertEqual(drones.stalker_targets(bots.stalker_victim, now=101.0), [])
        bots._STATE["bots"][0x2002]["pos"] = [1500, 0, 1300]                             # 5.8 m
        out = drones.stalker_targets(bots.stalker_victim, now=101.2)
        self.assertEqual(struct.unpack_from("<III", out[0], 2), (OBJ, 6, 0x2002))


if __name__ == "__main__":
    unittest.main()
