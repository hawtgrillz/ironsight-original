# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point from the game's own data (Dec 18).

Station (1024): its official Secure Point recording (33.rep, 2025-03-20) gives the opening reset, the reset between
rounds and the respawns. Before, Station played Secure Point on Team Deathmatch's reset and reset nothing between
rounds. Its reset is Team Deathmatch's rows plus the three zone objects and start_scp (Dec 18: the
trains' start goes out in Secure Point too, 7.06 s after the round goes live in 33.rep, as in Team Deathmatch).

"scp_level_respawns" (off by default): Secure Point respawns on the level's shared respawn group (.bsn group 2,
spawn_groups.json "shared"), where 3642 of 3757 official Secure Point respawns in 23 recordings were; the round starts
stay the team bases."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import scp  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
BSN = lf._bsn_spawns()
RULES = json.loads((DEV / "mode_rules.json").read_text(encoding="utf-8"))
ZONE_OBJECTS = ("00000000403e8254", "00000040403e8254", "00000080403e8254")
TRAIN_CHAIN = {b"main_train_s", b"main_train_ani", b"main_train_ani2", b"run_ani_train_anima1",
               b"run_ani_train_ani2ma2", b"main_sd_on"}


def names(rows):
    return {r[2:2 + r[1]] for r in rows if r[0] == 0x98}


def near(p, pts, tol=120.0):
    return any(math.dist(p, q) <= tol for q in pts)


class StationSecurePoint(unittest.TestCase):
    def setUp(self):
        self.e = scp.SCP_MAPS["1024"]

    def test_its_own_reset_replaces_team_deathmatchs(self):
        rows = lf.tdm_map_reset(1024, 14)
        self.assertEqual(rows, [bytes.fromhex(h) for h in self.e["reset"]])
        self.assertEqual(len(rows), 62)
        tdm = lf.tdm_map_reset(1024, 1)
        self.assertEqual(set(rows) & set(tdm), set(tdm))                # all of Team Deathmatch's
        self.assertEqual(TRAIN_CHAIN & names(tdm), TRAIN_CHAIN)        # Team Deathmatch's opening starts the trains
        self.assertEqual(TRAIN_CHAIN & names(rows), TRAIN_CHAIN)        # and Secure Point's (33.rep, +7.06 s)
        for obj in ZONE_OBJECTS:
            self.assertTrue(any(r[0] == 0xC4 and r[1:9] == bytes.fromhex(obj) for r in rows), obj)
        self.assertTrue(any(r[0] == 0xC4 and r[1:9] == scp.START_SCP_KEY for r in rows))

    def test_between_rounds(self):
        with mock.patch.dict(scp.S, {"map": "1024"}):
            rows = scp.round_reset()
        self.assertEqual(len(rows), 55)
        plain = [bytes.fromhex(h) for h in scp.SCP_MAPS["1027"]["round_reset"]
                 if not h.startswith("c4" + scp.START_SCP_KEY.hex())]
        self.assertEqual(len(plain), 39)
        self.assertTrue(set(plain) <= set(rows))                        # the rows every plain map sent
        for obj in ZONE_OBJECTS:
            self.assertTrue(any(r[0] == 0xC4 and r[1:9] == bytes.fromhex(obj) for r in rows), obj)
        self.assertIn(b"main_start_trg", names(rows))                  # Station's own round-start chain

    def test_respawns_on_the_levels_group_and_starts_in_the_bases(self):
        self.assertEqual(len(self.e["spawns"]), 13)
        for p in self.e["spawns"]:
            self.assertTrue(near(p, BSN["1024"]["respawn"]), p)
        for t in ("0", "1"):
            self.assertEqual(sorted(map(tuple, self.e["starts"][t])), sorted(map(tuple, BSN["1024"]["base"][t])))

    def test_rows_are_triggers_and_object_resets(self):
        for key in ("reset", "round_reset"):
            self.assertTrue(all(bytes.fromhex(h)[0] in (0x98, 0xC4) for h in self.e[key]), key)

    def test_still_on_the_vote(self):
        self.assertTrue(lf.map_fits_mode(14, 1024))


class LevelRespawns(unittest.TestCase):
    MAPS = sorted({int(m) for mode in ("14", "58", "64") for m in (RULES.get(mode) or {}).get("maps") or []})

    def spawns(self, m, mode, settings):
        with mock.patch.object(lf, "match_settings", lambda: settings), \
                mock.patch.object(lf, "_spawn_mode", lambda mode_=None: mode_):
            return lf.map_spawns(m, mode)

    def test_on_secure_point_respawns_on_the_levels_group(self):
        self.assertGreaterEqual(len(self.MAPS), 15)
        for m in self.MAPS:
            for mode in (14, 58, 64):
                sp = self.spawns(m, mode, {"scp_level_respawns": True})
                # (Mart: one point nobody reached; Dec 21: points in a wall or vehicle go to a clear spot)
                want = lf._with_room(m, lf._in_play(m, [list(p) for p in BSN[str(m)]["respawn"]]))
                self.assertEqual(sp["all"], want, (m, mode))
                starts = scp.SCP_MAPS[str(m)]["starts"]                 # the round starts stay the bases
                self.assertEqual(sp["team_a"], [list(p) for p in starts["1"]], m)
                self.assertEqual(sp["team_b"], [list(p) for p in starts["0"]], m)

    def test_off_as_before(self):
        for m in self.MAPS:
            on = self.spawns(m, 14, {"scp_level_respawns": True})
            off = self.spawns(m, 14, {})
            tdm = lf._tdm_maps().get(str(m), {}).get("spawns", {})
            if len(tdm.get("0", [])) >= 4 and len(tdm.get("1", [])) >= 4:     # Team Deathmatch's recorded points
                rec = lf._with_room(m, tdm["0"] + tdm["1"])
                self.assertTrue(all(near(p, rec, 1.0) for p in off["all"]), m)
            self.assertNotEqual(on["all"], off["all"], m)

    def test_other_modes_untouched(self):
        for m in self.MAPS:
            for mode in (1, 5, 53):
                self.assertEqual(self.spawns(m, mode, {"scp_level_respawns": True}), self.spawns(m, mode, {}), (m, mode))


class SearchAndDestroyFromTheLevel(unittest.TestCase):
    """Outpost's, Rust's and Tower's Search and Destroy against their level files (map_*.wpg from the game install,
    read Dec 18): the bomb lies on the level's snd_bomb node (x, z; its height is the trigger box's centre) and every
    round-start point is one of the level's team base points."""
    SND_BOMB = {"1011": (-2201.0, -4314.0), "1022": (1904.0, 4836.0), "1019": (-70.0, 4620.0), "1008": (-175.0, -4175.0)}

    def test_the_bomb_on_the_levels_node(self):
        import struct
        from sightline_dev import snd
        for m, (x, z) in self.SND_BOMB.items():
            pos = struct.unpack_from("<3h", bytes.fromhex(snd.SND_MAPS[m]["bomb"]), 0)
            self.assertLessEqual(math.hypot(pos[0] - x, pos[2] - z), 2.0, m)

    def test_round_starts_on_the_levels_bases(self):
        from sightline_dev import snd
        for m in ("1011", "1022", "1019"):
            base = BSN[m]["base"]["0"] + BSN[m]["base"]["1"]
            for side in snd.SND_MAPS[m]["spawns"].values():
                for pts in side.values():
                    self.assertEqual(len(pts), 6, m)
                    for p in pts:
                        self.assertTrue(near(p, base), (m, p))


if __name__ == "__main__":
    unittest.main()
