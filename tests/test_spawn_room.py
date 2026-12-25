# SPDX-License-Identifier: AGPL-3.0-only
"""No spawn point without room to stand (Dec 21: one player stuck on Dam by the yellow truck, another on Observatory). tools/spawn_room.py found
them; login_flow.BLOCKED_SPAWNS puts them back on the level's own spot."""
from pathlib import Path
import json
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, sight3d  # noqa: E402

DATA = Path(lf.__file__).parent
CARS = json.loads((DATA / "map_cars.json").read_text(encoding="utf-8"))["maps"]
MODES = (1, 2, 4, 5, 14, 53, 55, 56, 57, 64)
MAPS = {i: n for n, i in lf.PVP_MAPS.items() if n not in lf.MAP_ALIASES and str(i) in lf._bsn_spawns()}


def points(sp):
    return [p for v in (sp or {}).values() if isinstance(v, list) for p in v if isinstance(p, (list, tuple))]


class SpawnRoom(unittest.TestCase):
    def settings(self, **kw):
        p = mock.patch.object(lf, "match_settings", lambda: kw)
        p.start()
        self.addCleanup(p.stop)

    def test_nobody_spawns_on_a_blocked_point(self):
        for kw in ({}, {"ffa_level_respawns": True}, {"tdm_side_respawns": True}):
            self.settings(**kw)
            for mid in MAPS:
                for mode in MODES:
                    for p in points(lf.map_spawns(mid, mode)):
                        for x, y, z, *_to in lf.BLOCKED_SPAWNS.get(mid, ()):
                            self.assertFalse(abs(p[0] - x) <= 10 and abs(p[2] - z) <= 10 and abs(p[1] - y) <= 60,
                                             (MAPS[mid], mode, p))

    def test_nobody_spawns_against_a_car(self):
        self.settings()
        for mid in MAPS:
            boxes = [b for bs in CARS.get(str(mid), {}).values() for b in bs]
            for mode in MODES:
                for p in points(lf.map_spawns(mid, mode)):
                    for x0, x1, y0, y1, z0, z1 in boxes:
                        if y1 < p[1] + 40 or y0 > p[1] + 165:
                            continue
                        d = math.hypot(max(x0 - p[0], 0, p[0] - x1), max(z0 - p[2], 0, p[2] - z1))
                        self.assertGreaterEqual(d, 35, (MAPS[mid], mode, p))

    def test_the_filed_points_are_all_real_and_still_as_many(self):
        self.settings()
        for mid, bad in lf.BLOCKED_SPAWNS.items():
            b = lf._bsn_spawns()[str(mid)]
            filed = {tuple(p) for p in b["respawn"] + b["ffa"]}
            for p in bad:
                self.assertIn(p[:3], filed, MAPS[mid])
        sp = lf.map_spawns(1009, 55)
        b = lf._bsn_spawns()["1009"]
        self.assertEqual(len(sp["all"]), len(b["respawn"]) + len(b["ffa"]))
        self.assertIn([370, 11, -4743], [[int(v) for v in p] for p in sp["all"]])

    def test_the_new_spots_are_clear_in_the_level(self):
        """A body 50 cm around (the shield up), 45 to 160 cm over the floor, touches nothing on the new spots; on the
        filed ones it did."""
        ring = [(r * math.cos(a), r * math.sin(a)) for r in (0, 25, 50) for a in (k * math.pi / 8 for k in range(16))]

        def hit(g, p):
            return any(g.solid_at((p[0] + dx, p[1] + h, p[2] + dz)) for dx, dz in ring for h in range(45, 161, 12))
        for mid in (1009, 1004):          # (Ironwork's is a car: the test above)
            g = sight3d.read(str(DATA / "map_sight" / (MAPS[mid] + ".bin")), cache=False)
            for p in lf.BLOCKED_SPAWNS[mid]:
                new = lf._with_room(mid, [list(p[:3])])[0]
                self.assertEqual(new[1], p[1])
                self.assertLess(math.hypot(new[0] - p[0], new[2] - p[2]), 130)
                self.assertFalse(hit(g, new), (MAPS[mid], new))
                self.assertTrue(hit(g, p), (MAPS[mid], p))

    def test_ffa_and_gun_game_on_the_original_points(self):
        self.settings(ffa_level_respawns=True)
        for mode in (2, 55):
            sp = lf.map_spawns(1024, mode)
            self.assertEqual(len(sp["all"]), len(lf._bsn_spawns()["1024"]["respawn"]))
        self.assertGreater(len(lf.map_spawns(1024, 45)["all"]), 19)      # Battle Royale as before
        for mid in MAPS:                                                  # enough for a full match everywhere
            n = len(points({"all": (lf.map_spawns(mid, 2) or {}).get("all") or []}))
            self.assertGreaterEqual(n, 4 if mid in lf.DUEL_MAP_IDS else 11, MAPS[mid])


if __name__ == "__main__":
    unittest.main()
