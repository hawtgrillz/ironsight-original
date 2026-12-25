# SPDX-License-Identifier: AGPL-3.0-only
"""Mart's doors and moving parts. In the 17 official Mart recordings (CTF, Secure Point, Search and
Destroy, TDM) the only map objects the server drove were the opening layers (main_start_trg, main_mis_*_off,
switch_outline_*), the modes' own objectives and two animated objects; no F-press chain (input_f_*), no walk-up door
(<door>_enter / _leave), no mov_obj / run_ani of a map part. So Mart's moving parts are kept in step the way
Station's are (map_anims: AllAnimationInfo cb), and it has nothing for map_triggers or map_zones to play. Its doors
are the Mission's (Demolition, 32: mission_doors.json)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import map_anims, map_triggers  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

MART, STATION = 1006, 1024


class MartParts(unittest.TestCase):
    def test_its_two_animated_objects_go_out_like_stations(self):
        for mp, n in ((MART, 2), (STATION, 3)):
            objs = map_anims.objects(mp)
            self.assertEqual(len(objs), n)
            m = map_anims.msg(mp, 10.0)
            self.assertEqual(m[:1], b"\xcb")
            for o in objs:
                self.assertIn(bytes.fromhex(o["id"]), m)

    def test_nothing_pressed_or_walked_into(self):
        self.assertNotIn(str(MART), map_triggers.DATA)
        self.assertNotIn(str(MART), map_triggers._load(map_triggers.ZONES_PATH))
        self.assertIn(str(STATION), map_triggers.DATA)            # Station's elevators, for contrast

    def test_the_opening_and_the_missions_doors(self):
        names = [m[2:2 + m[1]].decode("latin1") for m in lf.tdm_map_reset(MART, 1) if m[:1] == b"\x98"]
        for n in ("main_start_trg", "main_mis_tr_off", "main_mis_bl_off", "main_mis_no_off", "main_hud_on_off"):
            self.assertIn(n, names)
        doors = lf._load_json_cached(lf.MISSION_DOORS_PATH, {}).get("maps", {}).get(str(MART)) or {}
        self.assertIn(32, doors.get("modes") or [])
        self.assertTrue(doors.get("doors"))


if __name__ == "__main__":
    unittest.main()
