# SPDX-License-Identifier: AGPL-3.0-only
"""The knife breaks glass in the Sniper modes (Dec 17). There the game sends no hit for its Claw Knife swing
(no 91 and no 9d); with "sniper_melee_hits" the server resolves the swing, and now strikes the window, barrel or car
in front of the eyes within the knife's reach as a game's own 9d does in the other modes."""
import math
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
ME, BOT = 0x4F2, 0x2012


class P:
    def __init__(self, lid, aid, ent):
        self.launch_id, self.account_id, self.entity = lid, aid, ent


class Glass(unittest.TestCase):
    def setUp(self):
        self.settings = {"sniper_melee_hits": True}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        m = mock.patch.dict(lf._MAP_OVERRIDE, {"map": 1027})     # never set_map: it writes match_settings.json
        m.start()
        self.addCleanup(m.stop)
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        lf._STATIC["_match"] = lf._MATCH_INFO.get("started_at")
        saved_players, saved_bots = dict(bots._PLAYERS), bots._STATE.get("bots")
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        for k in ("finished", "kill_hook"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["finished"] = False
        bots._STATE["kill_hook"] = None
        bots._STATE["bots"] = {}
        bots._PLAYERS.clear()
        row = lf._glass_boxes(1027)[0]
        self.key = bytes.fromhex(row[0])
        b = [float(v) for v in row[1:7]]
        self.box = b
        self.centre = ((b[0] + b[1]) / 2, (b[2] + b[3]) / 2, (b[4] + b[5]) / 2)
        self.sent = []

    def stand(self, back=80.0, yaw=0, pitch=0):
        """The swinger's eyes `back` cm short of the box (on its -z side), facing +z at yaw 0."""
        c = self.centre
        pos = [c[0], c[1] - lf.SNIPER_MELEE_EYE_CM, self.box[4] - back]
        bots._PLAYERS[ME] = {"team": 1, "dead": False, "hp": 100.0, "pos": pos, "yaw": yaw, "pitch": pitch}

    def swing(self, mode=61, heavy=True):
        me = P(9501, 51, ME)
        with mock.patch.object(lf, "pvp_hit", lambda s, h, **_k: False), \
                mock.patch.object(lf, "_broadcast", self.sent.extend), \
                mock.patch.object(lf, "_log_event", lambda *a, **k: None):
            return lf._sniper_melee_hit(None, me, mode, 3 if heavy else 2, time.monotonic() - 0.3)

    def mine(self):
        return [m for m in self.sent if m[:1] == b"\x9d" and m[1:9] == self.key]

    def test_a_swing_at_a_window_breaks_it(self):
        self.stand()
        self.assertTrue(self.swing())
        self.assertEqual(len(self.mine()), 1)
        self.assertEqual(struct.unpack_from("<f", self.mine()[0], 9)[0], 0.0)      # one knife hit: gone
        self.assertLessEqual(lf._STATIC[self.key], 0.0)
        self.sent.clear()
        self.assertFalse(self.swing())                                             # nothing left to strike
        self.assertFalse(self.mine())

    def test_the_9d_is_a_games_own(self):
        self.stand(back=60.0)
        hit = lf.sniper_melee_object(ME, bots._PLAYERS[ME]["pos"], 0, 0, 1.0, 197)
        self.assertIsNotNone(hit)
        dist, inner = hit
        self.assertAlmostEqual(dist, 60.0, places=3)
        self.assertEqual(inner[0], 0x9D)
        self.assertEqual(struct.unpack_from("<I", inner, 1)[0], ME)
        self.assertEqual(inner[5:13], self.key)
        self.assertEqual(struct.unpack_from("<H", inner, 13)[0], 197)              # the Claw Knife
        u = struct.unpack_from("<3f", inner, 27)
        self.assertAlmostEqual(u[2], 1.0, places=5)

    def test_out_of_reach_facing_away_or_looking_up(self):
        self.stand(back=lf.bots.GUNS[197]["max_range"] + 20)
        self.assertFalse(self.swing())
        self.stand(yaw=0x8000)
        self.assertFalse(self.swing())
        self.stand(back=80.0, pitch=int(60 / 360 * 65536))                         # 60 degrees up: over it
        self.assertFalse(self.swing())
        self.assertFalse(self.mine())
        self.assertIsNone(lf._STATIC.get(self.key))

    def test_looking_down_at_a_low_window(self):
        c = self.centre
        bots._PLAYERS[ME] = {"team": 1, "dead": False, "hp": 100.0, "yaw": 0,
                             "pos": [c[0], c[1] - lf.SNIPER_MELEE_EYE_CM + 40.0, self.box[4] - 60.0],
                             "pitch": (-int(30 / 360 * 65536)) & 0xFFFF}               # 30 degrees down
        self.assertTrue(self.swing())
        self.assertEqual(len(self.mine()), 1)

    def test_a_nearer_enemy_takes_the_hit(self):
        self.stand(back=120.0)
        pos = bots._PLAYERS[ME]["pos"]
        bots._STATE["bots"] = {BOT: {"hp": 100.0, "team": 0, "pos": [pos[0], pos[1], pos[2] + 50.0], "block": None,
                                     "id": struct.pack("<I", 0x7712)}}
        self.assertTrue(self.swing())
        self.assertFalse(self.mine())
        self.assertLess(bots._STATE["bots"][BOT]["hp"], 100.0)

    def test_an_enemy_behind_the_glass_leaves_it_to_the_glass(self):
        self.stand(back=40.0)
        pos = bots._PLAYERS[ME]["pos"]
        bots._STATE["bots"] = {BOT: {"hp": 100.0, "team": 0, "pos": [pos[0], pos[1], pos[2] + 160.0], "block": None,
                                     "id": struct.pack("<I", 0x7713)}}
        self.assertTrue(self.swing())
        self.assertEqual(len(self.mine()), 1)
        self.assertEqual(bots._STATE["bots"][BOT]["hp"], 100.0)

    def test_crouched_eyes_are_lower(self):
        c = self.centre
        pos = [c[0], self.box[2] + 5.0 - lf.SNIPER_MELEE_EYE_CM, self.box[4] - 80.0]   # standing: eyes 5 cm over its foot
        bots._PLAYERS[ME] = {"team": 1, "dead": False, "hp": 100.0, "pos": pos, "yaw": 0, "pitch": 0}
        self.assertIsNotNone(lf.sniper_melee_object(ME, pos, 0, 0, bots.stance_scale(ME), 197))
        bots._PLAYERS[ME]["stance"] = 0x10                                            # crouched: 59 cm lower
        self.assertIsNone(lf.sniper_melee_object(ME, pos, 0, 0, bots.stance_scale(ME), 197))

    def test_settings(self):
        self.stand()
        self.settings["sniper_melee_objects"] = False
        self.assertFalse(self.swing())
        self.assertFalse(self.mine())
        self.settings["sniper_melee_objects"] = True
        self.settings["sniper_melee_hits"] = False            # the swing isn't resolved at all (_sniper_melee_swing)
        swing = b"\xf3" + struct.pack("<IBB", ME, bots.SUB_MELEE, 3)
        started = []
        with mock.patch.object(lf, "_player_of", lambda s: P(9502, 52, ME)), \
                mock.patch.object(lf.threading, "Timer", lambda *a, **k: started.append(a) or mock.Mock()), \
                mock.patch.dict(lf._match_mode, {9502: 61}):
            lf._sniper_melee_swing(None, swing)
        self.assertEqual(started, [])


class Barrel(unittest.TestCase):
    def test_a_barrel_at_the_knifes_point(self):
        maps = {mp: rows for mp, rows in lf.BARREL_POS.items() if rows}
        if not maps:
            self.skipTest("no barrel positions")
        mp, rows = next(iter(maps.items()))
        key, bpos = next(iter(rows.items()))
        saved_map = lf.current_map()
        lf.set_map(int(mp))
        self.addCleanup(lf.set_map, saved_map)
        saved = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved)))
        lf._STATIC.clear()
        with mock.patch.object(lf, "_glass_boxes", lambda m: []):
            # the eyes 100 cm short of the barrel (at its height + 50), facing it along +z
            pos = (bpos[0], bpos[1] + 50.0 - lf.SNIPER_MELEE_EYE_CM, bpos[2] - 100.0)
            hit = lf.sniper_melee_object(ME, pos, 0, 0, 1.0, 197)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1][5:13], key)
        self.assertLessEqual(hit[0], 100.0)
        self.assertTrue(math.isfinite(hit[0]))


if __name__ == "__main__":
    unittest.main()
