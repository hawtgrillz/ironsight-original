# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player (a report, Cruise): a dropped flag by the stairs of the raised base; standing on
it did nothing, the second try worked, never a bar. (A) A player's dropped flag lies where their game laid it (official:
56-82 cm from the drop's b1, up to 2 m), and our spot stayed at the b1: the assist went by the wrong place. (B) A bot's
flag moved beside the body onto a higher step kept the body's height, buried in the step. "ctf_flag_follow_reports"."""
import math
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, ctf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
import test_ctf_roles as tcr  # noqa: E402  (its CTF harness, borrowed: not its tests)

ME = 0x502


class Reports(unittest.TestCase):
    setUp_base = tcr.Base.setUp

    def setUp(self):
        self.setUp_base()
        self.settings = {"ctf_server_pickup": True}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        ctf.S["flags"][0].update(state="dropped", carrier=None, obj=300, pos=[1000.0, 0.0, 1000.0],
                                 dropped_pos=[1000.0, 0.0, 1000.0], owner=0x401)

    def test_the_spot_follows_the_droppers_game(self):
        self.assertTrue(ctf.note_object_pos(300, (1085, -12, 1010)))
        self.assertEqual(ctf.S["flags"][0]["pos"], [1085.0, -12.0, 1010.0])
        self.assertFalse(ctf.note_object_pos(301, (0, 0, 0)))                 # another object
        self.assertFalse(ctf.note_object_pos(300, (1000 + ctf.FLAG_REPORT_RANGE + 50, 0, 1000)))   # too far: kept
        self.assertEqual(ctf.S["flags"][0]["pos"], [1085.0, -12.0, 1010.0])

    def test_only_a_dropped_flag_and_only_with_the_setting(self):
        self.settings["ctf_flag_follow_reports"] = False
        self.assertFalse(ctf.note_object_pos(300, (1085, 0, 1010)))
        self.assertEqual(ctf.S["flags"][0]["pos"], [1000.0, 0.0, 1000.0])
        self.settings.pop("ctf_flag_follow_reports")
        ctf.S["flags"][0]["state"] = "carried"
        self.assertFalse(ctf.note_object_pos(300, (1085, 0, 1010)))

    def test_the_assist_finds_her_where_the_flag_lies(self):
        ctf.note_object_pos(300, (1085, 0, 1010))
        bots._PLAYERS[ME] = {"team": 0, "dead": False, "pos": [1090.0, 0.0, 1012.0]}   # on the flag as they see it
        with mock.patch.object(ctf, "note", lambda *a, **k: None), \
                mock.patch.object(ctf, "_player_event", lambda *a, **k: None):
            t = time.monotonic()
            self.assertEqual(ctf._player_assists(now=t), [])
            out = ctf._player_assists(now=t + ctf.ASSIST_RETURN_HOLD + 0.1)
        self.assertTrue(out)                                               # returned for them
        self.assertEqual(ctf.S["flags"][0]["state"], "home")

    def test_a_movement_packet_moves_it(self):
        # an object entry: u8 0x10, u32 object, then 16 bytes with the position (3 x i16) at 4
        entry = struct.pack("<I", 300) + struct.pack("<f", 0.0) + struct.pack("<3h", 1060, -5, 990) + bytes(6)
        inner = b"\x84\x05" + b"\x10" + entry
        parts = lf.split_states(inner, None)
        self.assertIsNotNone(parts)
        self.assertEqual(ctf.S["flags"][0]["pos"], [1060.0, -5.0, 990.0])


class Stairs(unittest.TestCase):
    """A bot's flag moved beside the body onto a step 30 cm up: it lies on that step now, not 30 cm inside it."""
    BOT = 0x7E02

    class Grid:
        V = 12.5

        def floor(self, x):
            return 30.0 if x > 150.0 else 0.0                   # a step up past x = 150

        def floor_below(self, x, y, z, depth):
            f = self.floor(x)
            if y >= f:
                return f if y - depth <= f else None
            return math.floor(y / self.V) * self.V + self.V      # inside the step: its voxel's top (the old bug)

        def clear(self, a, b, sa=0, sb=0):
            return True

    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("sight3d", "drop_broadcast", "timers")}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        bots._STATE["sight3d"] = self.Grid()
        bots._STATE["drop_broadcast"] = lambda msgs: None
        bots._STATE["timers"] = []
        bots._STATE["bots"][self.BOT] = {"team": 1, "hp": 0, "pos": [100.0, 0.0, 200.0], "yaw": 0x4000}
        self.addCleanup(bots._STATE["bots"].pop, self.BOT, None)
        self.settings = {"ctf_drop_raise_cm": 20}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)

    def settle(self):
        f = {"obj": 7, "state": "dropped", "pos": [100.0, 0.0, 200.0]}
        with mock.patch.object(bots, "is_bot", return_value=True), \
                mock.patch.object(ctf, "_beside_body", lambda g, x, y, z, o: (190.0, 200.0)):
            ctf._bot_drop_settles(f, self.BOT)
        return f["pos"]

    def test_on_the_step_it_was_moved_to(self):
        self.assertEqual(self.settle()[1], 30.0)

    def test_switched_off_as_before(self):
        self.settings["ctf_flag_follow_reports"] = False
        self.assertEqual(self.settle()[1], 0.0)                 # in the step


if __name__ == "__main__":
    unittest.main()
