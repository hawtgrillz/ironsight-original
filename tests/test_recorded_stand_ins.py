# SPDX-License-Identifier: AGPL-3.0-only
"""Two of the 100% list's stand-ins replaced by the official recordings (Dec 17).

Outpost (1011), Secure Point: its official recording (56.rep, 2025-05-30) gives the map reset the server sent with the
first 3b 0a, the reset between rounds and the respawn points. Before, Outpost played Secure Point on Team
Deathmatch's reset without the three zone objects and start_scp. (Dec 18: its barri_01 barricade chain runs
in Secure Point too, 1.04 s after the round goes live in 56.rep, past the reader's 500 ms: the reset holds all of
Team Deathmatch's 140 rows.) Its 12 round starts in the recording are the .bsn team bases scp_maps.json already had.

Paloo (1027), Capture the Flag: three official recordings (32.rep, 79.rep, lp 00.rep) give its reset (exactly Team
Deathmatch's 30 outline triggers, so that stand-in was right) and its respawns: the two team bases, 32-46 m from the
own flag. Before, the respawns were Team Deathmatch's points on each flag's side."""
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import ctf, scp  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ZONE_OBJECTS = ("00000000403e8254", "00000040403e8254", "00000080403e8254")


class OutpostSecurePoint(unittest.TestCase):
    def setUp(self):
        self.e = scp.SCP_MAPS["1011"]

    def test_its_own_reset_replaces_team_deathmatchs(self):
        rows = lf.tdm_map_reset(1011, 14)
        self.assertEqual(rows, [bytes.fromhex(h) for h in self.e["reset"]])
        self.assertGreaterEqual(len(rows), 30)
        tdm = lf.tdm_map_reset(1011, 1)
        self.assertNotEqual(rows, tdm)
        self.assertEqual(set(rows) & set(tdm), set(tdm))                    # all of Team Deathmatch's
        names = {r[2:2 + r[1]] for r in rows if r[0] == 0x98}
        tdm_names = {r[2:2 + r[1]] for r in tdm if r[0] == 0x98}
        chain = {b"on_wait_barri_01", b"main_barri_01", b"exec_lua_func_barri_01ef1", b"end_wait_barri_01"}
        self.assertEqual(chain & tdm_names, chain)                        # Team Deathmatch runs the barricade chain
        self.assertEqual(chain & names, chain)                            # and Secure Point (56.rep, +1.04 s)
        for obj in ZONE_OBJECTS:                                          # the three zones are reset
            self.assertTrue(any(r[0] == 0xC4 and r[1:9] == bytes.fromhex(obj) for r in rows), obj)
        self.assertTrue(any(r[0] == 0xC4 and r[1:9] == scp.START_SCP_KEY for r in rows))

    def test_between_rounds(self):
        with mock.patch.dict(scp.S, {"map": "1011"}):
            rows = scp.round_reset()
        self.assertEqual(len(rows), 14)
        self.assertTrue(all(r[0] == 0xC4 for r in rows))
        for obj in ZONE_OBJECTS:
            self.assertTrue(any(r[1:9] == bytes.fromhex(obj) for r in rows), obj)

    def test_respawns_and_starts(self):
        with mock.patch.dict(scp.S, {"map": "1011"}):
            sp = scp.official_spawns()
            starts = [scp.start_points(t) for t in (0, 1)]
        self.assertGreaterEqual(len(sp), 8)
        self.assertEqual(len(starts[0]), 6)
        self.assertEqual(len(starts[1]), 6)
        # both teams respawn anywhere: points on both halves of the map (z < 0 and z > 0)
        self.assertTrue(any(p[2] < 0 for p in sp) and any(p[2] > 0 for p in sp))

    def test_rows_are_triggers_and_object_resets(self):
        for key in ("reset", "round_reset"):
            self.assertTrue(all(bytes.fromhex(h)[0] in (0x98, 0xC4) for h in self.e[key]), key)


class PalooCaptureTheFlag(unittest.TestCase):
    def setUp(self):
        self.m = ctf.CTF_MAPS["1027"]
        self.flag = {0: self.m["objects"]["naf_flag"]["pos"], 1: self.m["objects"]["edn_flag"]["pos"]}

    def test_reset_is_team_deathmatchs(self):
        rows = lf.tdm_map_reset(1027, 53)
        self.assertEqual(rows, [bytes.fromhex(h) for h in self.m["reset"]])
        self.assertEqual(len(rows), 30)
        self.assertEqual(set(rows), set(lf.tdm_map_reset(1027, 1)))

    def test_respawns_are_the_team_bases(self):
        sp = ctf.team_spawns(1027, lf._all_tdm_points(1027))
        self.assertEqual(sp, {0: self.m["spawns"]["0"], 1: self.m["spawns"]["1"]})
        for t in (0, 1):
            self.assertGreaterEqual(len(sp[t]), 4)
            for p in sp[t]:
                own = math.hypot(p[0] - self.flag[t][0], p[2] - self.flag[t][2])
                other = math.hypot(p[0] - self.flag[1 - t][0], p[2] - self.flag[1 - t][2])
                self.assertLess(own, 5000)                  # 32-46 m from the own flag
                self.assertLess(own, other)

    def test_midfield_point_stays_out(self):
        # A player's report (Dec 17): no respawn on the carriers' route through the middle (spawn_exclude)
        sp = lf._map_spawns(1027, 53)
        for key in ("team_a", "team_b"):
            self.assertGreaterEqual(len(sp[key]), ctf.MIN_SIDE_POINTS)
            for q in self.m.get("spawn_exclude") or []:
                self.assertFalse([p for p in sp[key] if math.hypot(p[0] - q[0], p[2] - q[2]) <= ctf.SPAWN_EXCLUDE_CM])


if __name__ == "__main__":
    unittest.main()
