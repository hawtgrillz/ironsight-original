# SPDX-License-Identifier: AGPL-3.0-only
"""spawn_groups.json and map_objects.json, our own tables (Dec 23, tools/make_map_tables.py), against what the game's
levels hold and what the official servers sent."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_map_tables as mm  # noqa: E402
import protocol_diff  # noqa: E402
from nav_from_replays import map_of  # noqa: E402
from sightline_dev import login_flow as lf, map_tables  # noqa: E402

DEV = ROOT / "sightline_dev"
CORPUS = ROOT / "tests" / "corpus"
# the current levels' group sizes: shared (without the Missions' points), the third group, breakables
LEVEL = {1001: (26, 22, 13), 1004: (17, 28, 88), 1005: (16, 33, 122), 1006: (12, 129, 162), 1007: (17, 0, 90),
         1008: (19, 27, 53), 1009: (14, 40, 124), 1011: (20, 101, 35), 1013: (22, 27, 270), 1014: (11, 26, 6),
         1015: (30, 22, 55), 1016: (13, 32, 28), 1017: (13, 114, 5), 1019: (11, 7, 2), 1020: (17, 33, 8),
         1021: (20, 6, 171), 1022: (18, 4, 5), 1023: (6, 0, 6), 1024: (19, 32, 71), 1025: (22, 27, 20),
         1026: (4, 0, 3), 1027: (17, 0, 64), 1028: (17, 3, 35)}


class Tables(unittest.TestCase):
    def test_every_map_and_its_group_sizes(self):
        self.assertEqual(set(map_tables.spawns()), {str(m) for m in LEVEL})
        for m, (shared, third, things) in LEVEL.items():
            row = map_tables.spawns()[str(m)]
            self.assertEqual((len(row["respawn"]), len(row["ffa"]), len(map_tables.full_health(m))),
                             (shared, third, things), m)
            for t in "01":
                self.assertGreaterEqual(len(row["base"][t]), 1 if m in lf.DUEL_MAP_IDS else 6, m)
            self.assertEqual(shared, len({tuple(p) for p in row["respawn"]}), m)      # (Haruyama's third group has one twice)
        self.assertEqual({n: i for n, i in lf.PVP_MAPS.items() if i in LEVEL and n in mm.LEVELS}, mm.LEVELS)

    def test_starts_on_the_spot_and_respawns_moved(self):
        # rust.bsn: spawn99 (-2416, 605, -325) in the shared group, spawn11 (1953.1, 607.2, 5363.1) a start
        self.assertIn([-2466, 605, -275], map_tables.spawns()["1022"]["respawn"])
        self.assertIn([1953, 607, 5363], map_tables.spawns()["1022"]["base"]["0"])

    def test_no_mission_point_among_the_respawns(self):
        rows = json.loads((DEV / "spawn_groups.json").read_text(encoding="utf-8"))
        for name in ("mart", "airport"):
            row, back = rows["levels"][name], map_tables.spawns()[str(rows["ids"][name])]["respawn"]
            self.assertGreaterEqual(len(row["mission"]), 5)
            self.assertFalse([p for p in row["mission"] if [p[0] - 50, p[1], p[2] + 50] in back], name)

    def test_object_keys(self):
        self.assertEqual(map_tables.object_key("dom_a").hex(), "000000004032ce50")
        for m in LEVEL:
            self.assertTrue(all(hp > 0 for hp in map_tables.full_health(m).values()), m)


@unittest.skipUnless(any(CORPUS.glob("*.rep")), "needs the official recordings")
class AgainstTheRecordings(unittest.TestCase):
    def test_the_official_messages_are_ours(self):
        """Every C0 in the recordings here: our list, object for object; health ours, or less on a thing already hit."""
        seen = set()
        for path in sorted(CORPUS.glob("*.rep")):
            m = map_of(str(path))
            for match in protocol_diff.official_matches([str(path)]):
                for _t, side, op, payload in match["msgs"]:
                    if (side, op) != ("S", 0xC0):
                        continue
                    ours, theirs = map_tables.objects_message(m), bytes(payload)
                    self.assertEqual(len(ours), len(theirs), m)
                    for i in range(5, len(ours), 12):
                        self.assertEqual(ours[i:i + 8], theirs[i:i + 8], m)
                        self.assertLessEqual(struct.unpack_from("<f", theirs, i + 8)[0],
                                             struct.unpack_from("<f", ours, i + 8)[0], m)
                    seen.add(m)
        self.assertGreaterEqual(len(seen), 4)

    def test_official_respawns_are_on_the_shared_points(self):
        """Free for All, Gun Game and Team Deathmatch: the respawns (bd) in the recordings here are on the shared points
        (Team Deathmatch: a few in a team's own base, moved the same way, or at the start on the spot itself)."""
        for name in ("ffa_02_map01024.rep", "gungame_55_map01001.rep", "tdm_01_map01019.rep"):
            path, on, off = str(CORPUS / name), 0, 0
            row = map_tables.spawns()[str(map_of(path))]
            pts = list(row["respawn"])
            if name.startswith("tdm"):
                pts += [q for t in "01" for x, y, z in row["base"][t] for q in ([x, y, z], [x - 50, y, z + 50])]
            for match in protocol_diff.official_matches([path]):
                for _t, side, op, payload in match["msgs"]:
                    if (side, op) != ("S", 0xBD):
                        continue
                    raw = bytes(payload)
                    here = any(abs(v[0] - p[0]) < 1.5 and abs(v[1] - p[1]) < 1.5 and abs(v[2] - p[2]) < 1.5
                               for i in range(1, len(raw) - 11) for v in [struct.unpack_from("<3f", raw, i)] for p in pts)
                    on, off = on + here, off + (not here)
            self.assertGreaterEqual(on, 20, name)
            self.assertLessEqual(off, 0.1 * on, name)            # (Tower: 6 of 81 stood 30-45 cm beside one)


class Settings(unittest.TestCase):
    def with_settings(self, **kw):
        p = mock.patch.object(lf, "match_settings", lambda: kw)
        p.start()
        self.addCleanup(p.stop)

    def test_downtown_s_list_waits_for_its_setting(self):
        self.with_settings()
        self.assertEqual(lf.map_c0(1021), [])
        self.assertEqual(lf.map_c0(1019), [map_tables.objects_message(1019)])
        self.with_settings(send_map_c0_new=True)
        self.assertEqual(struct.unpack_from("<BI", lf.map_c0(1021)[0]), (0xC0, 171))

    def test_official_health_behind_a_setting(self):
        p = mock.patch.object(lf, "current_map", lambda: 1009)
        p.start()
        self.addCleanup(p.stop)
        key = map_tables.object_key("dest99")                      # one of Dam's monitors
        self.with_settings()
        self.assertEqual(lf.static_start_hp(key), 71.0)
        self.with_settings(static_hp_official=True)
        self.assertEqual(lf.static_start_hp(key), 10.0)
        self.assertEqual(lf.static_start_hp(b"\1\2\3\4\5\6\7\x50"), 71.0)      # not one of the map's: by kind


class Generator(unittest.TestCase):
    def test_groups_by_name(self):
        rows = mm.groups([("spawn4", 0, (1.4, 2, 3)), ("naf_ctf_1", 0, (4, 5, 6)), ("mis2_sp01", 0, (7, 7, 7)),
                          ("def_a3", 1, (1, 1, 1)), ("check_1", 2, (2, 2, 2)), ("respawn5", 2, (3, 3, 3)),
                          ("aispawn2", 3, (4, 4, 4)), ("vsp0", 5, (5, 5, 5))])
        self.assertEqual(rows, {"naf": [[1, 2, 3]], "naf_more": [[4, 5, 6]], "eden": [[1, 1, 1]], "shared": [[3, 3, 3]],
                                "anyone": [[4, 4, 4]], "mission": [[7, 7, 7], [2, 2, 2]]})

    def test_the_duel_maps_from_a_pc_s_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "duel.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"duel": {"spawns": [["spawn6", 0, 9.0, 8.0, 7.0]], "breakables": [["exp_1", "m.b3d"]]},
                           "airport_duel": {"error": "FileNotFoundError: "}}, fh)
            got = mm.duel_maps(path, None)
            self.assertEqual(got["duel"][:2], ({"naf": [[9, 8, 7]]}, [("exp_1", "m.b3d")]))
            self.assertNotIn("airport_duel", got)                  # no level file of Airport to take it from

    def test_the_pc_reader_fails_kindly(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "o.json")
            p = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "duel_tables.py"), tmp, out],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn("error", json.loads(Path(out).read_text(encoding="utf-8"))["duel"])


if __name__ == "__main__":
    unittest.main()
