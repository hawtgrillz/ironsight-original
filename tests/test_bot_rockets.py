# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' launcher rounds (Nov 11). The round flies as a player's (S 9b, the official
70-byte layout) and goes off where it was aimed after its flight, its blast
hurting with the EMP kind in the Attack."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402


class BotRockets(BotCase):
    def setUp(self):
        super().setUp()
        saved = dict(bots._GRENADES)
        self.addCleanup(lambda: (bots._GRENADES.clear(), bots._GRENADES.update(saved)))
        self.shooter = make_bot(0x2101, 0, (0, 0, 0))
        self.victim = make_bot(0x2102, 1, (0, 0, 1500))
        bots._STATE["bots"] = {0x2101: self.shooter, 0x2102: self.victim}
        self.sent = []

    def fire(self, dst):
        tcp = []
        with bots._STATE["lock"]:
            obj = bots.bot_launcher_round(0x2101, (0, 0, 0), dst, 120, 249, time.monotonic(), tcp, self.sent.extend)
        return obj, tcp

    def go_off(self, obj, timeout=2.0):
        end = time.monotonic() + timeout
        while obj in bots._GRENADES and time.monotonic() < end:
            bots.run_timers()
            time.sleep(0.01)

    def test_the_round_flies_and_goes_off_at_the_target(self):
        obj, tcp = self.fire((0, 0, 1500))
        (m,) = tcp
        self.assertEqual((m[0], len(m)), (0x9B, 70))
        self.assertEqual(struct.unpack_from("<HI", m, 1), (249, obj))
        self.assertEqual(struct.unpack_from("<3f", m, 7)[:2], (0.0, float(bots.EYE_HEIGHT)))
        u = struct.unpack_from("<3f", m, 31)
        self.assertGreater(u[2], 0.99)                                  # straight ahead
        self.assertEqual(struct.unpack_from("<BII", m, 59), (1, 15000, 0x2101))
        self.assertIn(obj, bots._GRENADES)                              # not yet: it flies
        self.go_off(obj)
        self.assertNotIn(obj, bots._GRENADES)
        kinds = [m[0] for m in self.sent]
        self.assertIn(0x8F, kinds)
        bf = [m for m in self.sent if m[0] == 0xBF]
        self.assertTrue(bf)
        self.assertEqual(bf[0][-6:-4], b"\x03\x08")                    # the EMP kind
        self.assertLess(self.victim["hp"], 100.0)

    def test_a_teammate_isnt_hurt(self):
        self.victim["team"] = 0
        obj, _tcp = self.fire((0, 0, 1500))
        self.go_off(obj)
        self.assertEqual(self.victim["hp"], 100.0)


class ReaperRockets(BotCase):
    """Nov 15, a player's report: the game's takeover_metalreaper behaviour fires its DART (9100)
    in bursts of 2-3 or its Microgun; ours only ever fired the Microgun."""
    def setUp(self):
        super().setUp()
        saved = dict(bots._GRENADES)
        self.addCleanup(lambda: (bots._GRENADES.clear(), bots._GRENADES.update(saved)))

    def run_burst(self, rockets):
        from unittest import mock
        b = make_bot(0x2201, 0, (0, 0, 0), yaw=0)
        b["gun"] = 9101
        if rockets:
            b["reaper_rockets"] = True
        bots._STATE["bots"] = {0x2201: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        shots, out = [], []
        with mock.patch("random.random", lambda: 0.0):
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
            b["next_shot"] = 0
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
        return b, shots, out

    def test_a_dart_burst(self):
        b, shots, out = self.run_burst(True)
        self.assertTrue(b["rocket_burst"])
        rounds = [m for m in shots + out if m[:1] == b"\x9b"]
        self.assertEqual(len(rounds), 1)
        # drawn as the Rocket Battle rocket, 2.6 m up (Nov 15); the blast stays the DART's
        self.assertEqual(struct.unpack_from("<H", rounds[0], 1)[0], bots.REAPER_ROCKET_LOOK)
        self.assertEqual(struct.unpack_from("<f", rounds[0], 11)[0], bots.REAPER_ROCKET_UP)
        obj = struct.unpack_from("<I", rounds[0], 3)[0]
        self.assertEqual(bots._GRENADES[obj]["weapon"], bots.REAPER_ROCKET_GUN)
        self.assertFalse([m for m in shots if m[:1] == b"\xf1"])            # no Microgun shot with it
        self.assertIn(b["burst_left"], (1, 2))
        self.assertGreater(b["next_shot"], time.monotonic() + bots.REAPER_ROCKET_GAP[0] - 0.05)

    def run_limited(self, rmax=None, gap=None, fired=0, last=None):
        from unittest import mock
        b = make_bot(0x2201, 0, (0, 0, 0), yaw=0)
        b["gun"] = 9101
        b["reaper_rockets"] = True
        if rmax is not None:
            b["rocket_max"] = rmax
        if gap is not None:
            b["rocket_gap"] = gap
        b["rockets_fired"] = fired
        if last is not None:
            b["rocket_t"] = time.monotonic() - last
        bots._STATE["bots"] = {0x2201: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        shots, out = [], []
        with mock.patch("random.random", lambda: 0.0):
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
            b["next_shot"] = 0
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
        return b, [m for m in shots + out if m[:1] == b"\x9b"]

    def test_one_dart_every_gap_and_a_count(self):
        # Nov 19, a player: a report (takeover_reaper_rocket_max / _gap_s)
        b, rounds = self.run_limited(rmax=16, gap=5.0)
        self.assertEqual(len(rounds), 1)
        self.assertEqual(b["burst_left"], 0)                  # a burst of one
        self.assertEqual(b["rockets_fired"], 1)
        b, rounds = self.run_limited(rmax=16, gap=5.0, last=2.0)
        self.assertFalse(b["rocket_burst"])                    # 2 s after the last one: the Microgun
        b, rounds = self.run_limited(rmax=16, gap=5.0, fired=16, last=60.0)
        self.assertFalse(b["rocket_burst"])                    # all 16 gone
        self.assertEqual(rounds, [])

    def test_other_bots_as_before(self):
        b, shots, out = self.run_burst(False)
        self.assertFalse(b.get("rocket_burst"))
        self.assertFalse([m for m in shots + out if m[:1] == b"\x9b"])

    def dart_flight(self):
        """(9b fuse, seconds until it goes off) of a DART at 10 m."""
        bots._STATE["bots"] = {0x2201: make_bot(0x2201, 0, (0, 0, 0))}
        tcp, now = [], time.monotonic()
        with bots._STATE["lock"]:
            obj = bots.bot_launcher_round(0x2201, (0, 0, 0), (0, 0, 1000), 120, bots.REAPER_ROCKET_GUN, now, tcp,
                                          lambda msgs: None)
            due = [t for t, fn in bots._STATE["timers"] if getattr(fn, "__defaults__", None)
                   and fn.__defaults__[0] == obj]
        bots._GRENADES.pop(obj, None)
        return struct.unpack_from("<I", tcp[0], 60)[0], min(due) - now

    def test_the_dart_flies_at_its_own_speed(self):
        """Nov 15, a player's report: the official DART, 1,967 cm/s and fuse 4000 (213
        flights); ours went off at the EMP Launcher's 3,700 cm/s."""
        self.addCleanup(bots._STATE.__setitem__, "reaper_dart_speed", bots._STATE.get("reaper_dart_speed", True))
        bots._STATE["reaper_dart_speed"] = True
        fuse, flight = self.dart_flight()
        self.assertEqual(fuse, 4000)
        self.assertAlmostEqual(flight, 1000.0 / 1967.0, delta=0.05)
        bots._STATE["reaper_dart_speed"] = False
        fuse, flight = self.dart_flight()
        self.assertEqual(fuse, 15000)
        self.assertAlmostEqual(flight, 1000.0 / bots.BOT_ROCKET_SPEED, delta=0.05)


class BotSnowballs(BotCase):
    """Nov 15, a player's report: each throw now also goes out as a thrown
    snowball (9b, gun 252), taken away when it lands."""
    def run_throw(self):
        from unittest import mock
        self.addCleanup(bots._STATE.__setitem__, "weapon_profile", bots._STATE.get("weapon_profile"))
        bots._STATE["weapon_profile"] = "snowball"
        b = make_bot(0x2301, 0, (0, 0, 0), yaw=0)
        b.pop("gun", None)
        bots._STATE["bots"] = {0x2301: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 600], "team": 1, "t": time.monotonic(), "hp": 100}
        shots, out = [], []
        with mock.patch("random.random", lambda: 0.0):
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
            b["next_shot"] = 0
            bots.combat_tick(shots.extend, out.extend, lambda e: [])
        return [m for m in shots + out if m[:1] == b"\x9b"]

    def test_the_ball_is_thrown(self):
        self.addCleanup(bots._STATE.__setitem__, "bot_snowball_visible",
                        bots._STATE.get("bot_snowball_visible", True))
        bots._STATE["bot_snowball_visible"] = True
        balls = self.run_throw()
        self.assertTrue(balls)
        self.assertEqual(struct.unpack_from("<H", balls[0], 1)[0], bots.SNOWBALL_GUN)
        self.assertEqual(struct.unpack_from("<BI", balls[0], 59), (1, bots.SNOWBALL_FUSE_MS))
        bots._STATE["bot_snowball_visible"] = False
        self.assertEqual(self.run_throw(), [])


if __name__ == "__main__":
    unittest.main()
