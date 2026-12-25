# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's Drone Limit, battle point options and Skill limitation (Dec 6). The layout is the game's own writer's (0x140348770) and converter's (0x1400F3900); the value lists
are custom_setting_view's (Drone Limit: None, Tactical Drone, Offensive Drone, All; Death point penalty 0-100 %)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import drones  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from tests.test_room_weapon_bans import CUSTOM_FFA  # noqa: E402


def block(death=0, hs=0.0, limit=0, highlight=0, rate=1.0):
    b = bytearray(CUSTOM_FFA)
    o = len(b) - lf.ROOM_OPTS_TAIL
    b[o + 35] = death
    struct.pack_into("<fII", b, o + 36, hs, limit, highlight)
    struct.pack_into("<f", b, 2, rate)
    return bytes(b)


class Options(unittest.TestCase):
    def test_as_made(self):
        o = lf.room_options(CUSTOM_FFA)
        self.assertEqual((o["death_bp_pct"], o["headshot_bp"], o["drone_limit"], o["highlight_off"], o["bp_rate_pct"]),
                         (0, 0, 0, 0, 100))
        self.assertTrue(o["friendly_fire"] in (True, False))      # the last byte is still friendly attack

    def test_read(self):
        o = lf.room_options(block(death=40, hs=0.25, limit=3, highlight=1, rate=2.5))
        self.assertEqual((o["death_bp_pct"], o["headshot_bp"], o["drone_limit"], o["highlight_off"], o["bp_rate_pct"]),
                         (40, 25, 3, 1, 250))

    def test_out_of_range(self):
        o = lf.room_options(block(death=101, hs=2.0, limit=4, highlight=2, rate=9.0))
        for k in ("death_bp_pct", "headshot_bp", "drone_limit", "highlight_off", "bp_rate_pct"):
            self.assertNotIn(k, o)

    def test_carried_when_on_and_not_as_made(self):
        room = {"mode": 1, "drone_limit": 1, "death_bp_pct": 0, "headshot_bp": 50, "bp_rate_pct": 100,
                "skill_limit": 1}
        on = {"room_times": True, "room_drone_rules": True, "room_skill_limit": True}
        with mock.patch.object(lf, "match_settings", lambda: on):
            self.assertEqual(lf._room_times_asked(room), {"drone_limit": 1, "headshot_bp": 50, "skill_limit": 1})
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True}):
            self.assertIsNone(lf._room_times_asked(room))


class Drones(unittest.TestCase):
    STRIKER, SPY = 2, 1          # drone_info: 2 attack, 1 operation

    def setUp(self):
        saved = dict(drones.ROOM)
        self.addCleanup(lambda: (drones.ROOM.clear(), drones.ROOM.update(saved)))
        for e in (901, 902):
            self.addCleanup(drones.leave, e)
            drones.join(e, [(self.STRIKER, 0, 0), (self.SPY, 0, 0), None], now=0.0)
            drones.points(e, score=0, now=0.0)          # the score counted from

    def test_limit(self):
        drones.set_room(limit=drones.LIMIT_ATTACK)
        self.assertTrue(drones.restricted(self.STRIKER))
        self.assertFalse(drones.restricted(self.SPY))
        pts = drones.points(901, score=5000, now=100.0)
        self.assertEqual(pts[0], 0)
        self.assertEqual(pts[1], drones.cost(self.SPY))
        self.assertEqual(drones.ready(901, 5000, now=100.0), [0, 1, 0])
        # the left-out slot shows as used
        self.assertEqual(drones.drone_point(901, 5000, now=100.0)[1:8], struct.pack("<HIB", 0, 0, 1))
        drones.set_room(limit=3)
        self.assertEqual(drones.points(901, score=5000, now=100.0), [0, 0, 0])
        self.assertTrue(drones.restricted(self.SPY, 2) and not drones.restricted(self.STRIKER, 2))

    def test_rate(self):
        base = drones.points(901, score=200, now=6.0)
        drones.set_room(rate_pct=200)
        self.assertEqual(drones.points(901, score=200, now=6.0), [2 * p for p in base])

    def test_headshot_bonus_and_death_penalty(self):
        drones.set_room(headshot=50, death_pct=50)
        drones.points(901, score=0, now=0.0)
        drones.points(902, score=0, now=0.0)
        drones.on_kill(901, 902, True, score=100, victim_score=400, now=60.0)
        self.assertEqual(drones._P[901]["bonus"], 50)
        st = drones._P[902]
        self.assertAlmostEqual(st["cycle"], 30.0)                     # half the time charged
        self.assertEqual(400 - st["score0"] + st["bonus"], 200)      # half the score points
        drones.on_kill(902, 901, False, score=0, victim_score=100, now=61.0)
        self.assertEqual(drones._P[902]["bonus"], 0)                  # no headshot: no bonus

    def test_as_made_changes_nothing(self):
        drones.set_room()
        self.assertEqual(drones.ROOM, {})
        before = drones.points(902, score=300, now=20.0)
        lf._kill_bp(901, 902, True)
        self.assertEqual(drones.points(902, score=300, now=20.0), before)


class SkillLimit(unittest.TestCase):
    def setUp(self):
        had, old = "room_times" in bots._STATE, bots._STATE.get("room_times")

        def restore():
            if had:
                bots._STATE["room_times"] = old
            else:
                bots._STATE.pop("room_times", None)
        self.addCleanup(restore)

    def test_no_perks(self):
        bots._STATE["room_times"] = {"skill_limit": 1}
        self.assertEqual(lf._perks_of(7), [])
        self.assertEqual(lf.skills_for(7), b"\xc3" + struct.pack("<I", 7))


class CaptureModes(unittest.TestCase):
    # the test server's Front Line room (Dec 5), as made
    FRN = bytes.fromhex("01010000803f007c9248007c924800000000000048430000c8420000803ff8b9db4900002041000000c8420000803f"
                        "0000010000008813000000000000ffb80b000000000000000000000000000000000000000000000000")

    def scp_block(self, pts, speed, round_ms):
        head = b"\x01\x01" + struct.pack("<f", 1.0) + struct.pack("<3f", pts, speed, round_ms)
        return head + struct.pack("<f", 10.0) + b"\x00" + self.FRN[-49:] + b"\x03\x00\x00\x00"

    def test_front_line_as_made(self):
        self.assertEqual(lf.room_times(self.FRN, 3), {"cap_speed_pct": 100, "stage1_ms": 300000, "stage2_ms": 300000})
        self.assertIsNotNone(lf.room_options(self.FRN))

    def test_secure_point(self):
        b = self.scp_block(30.0, 2.0, 240000.0)
        self.assertEqual(lf.room_times(b, 14), {"cap_points": 30, "cap_speed_pct": 200, "scp_round_ms": 240000})
        self.assertEqual(lf.room_options(b, trailer=4)["max_hp"], 100)
        self.assertEqual(lf.room_times(self.scp_block(0.0, 9.0, 1000.0), 14), {})

    def test_carried_when_not_the_modes_own(self):
        room = {"mode": 14, "cap_points": 10, "cap_speed_pct": 200, "scp_round_ms": 180000}
        on = {"room_times": True, "room_mode_values": True}
        with mock.patch.object(lf, "match_settings", lambda: on):
            self.assertEqual(lf._room_times_asked(room), {"cap_speed_pct": 200})
            self.assertEqual(lf._room_times_asked({"mode": 3, "stage1_ms": 420000, "cap_speed_pct": 100}),
                             {"stage1_ms": 420000})
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True}):
            self.assertIsNone(lf._room_times_asked(room))

    def test_speed_and_points(self):
        saved = dict(lf.scp.ROOM)
        self.addCleanup(lambda: (lf.scp.ROOM.clear(), lf.scp.ROOM.update(saved)))
        lf.scp.ROOM.clear()
        self.assertEqual(lf.scp.room_speed(), 1.0)
        lf.scp.ROOM.update(speed=2.0, points=30)
        self.assertEqual(lf.scp.room_speed(), 2.0)
        lf.scp.ROOM["speed"] = 9
        self.assertEqual(lf.scp.room_speed(), 3.0)


if __name__ == "__main__":
    unittest.main()
