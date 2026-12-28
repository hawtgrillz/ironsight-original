# SPDX-License-Identifier: AGPL-3.0-only
"""What a bot throws comes down (Dec 27, a tester: bots' frags and snowballs get stuck in the air). "bot_grenade_ground": a bot's
grenade falls to the floor, bounces off walls, and goes off there; "bot_snowball_flight": its snowball is sent on its way and
gone where it lands. Both off unless set: then as before."""
import math
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

BOT, PLAYER, SPEED = 0x6001, 0x7001, 1500.0


class Box:
    """A floor at y 0 (none beyond x 5000) and a wall at x >= wall."""
    v = 12.5

    def __init__(self, wall=1e9):
        self.wall = wall

    def solid_at(self, p):
        return p[1] < 0 and p[0] < 5000 or p[0] >= self.wall

    def floor_below(self, x, y, z, depth):
        return 0.0 if x < 5000 else None


class Throws(unittest.TestCase):
    def setUp(self):
        self.now, self.sent = 1000.0, []
        state = {"timers": [], "bots": {BOT: {"pos": [0.0, 0.0, 0.0], "hp": 100, "team": 1}}, "sight3d": Box(),
                 "bot_grenade_ground": True, "bot_snowball_flight": True, "grenades": {}}
        self.booms = []
        for p in (mock.patch.dict(bots._STATE, state), mock.patch.object(bots.time, "monotonic", lambda: self.now),
                  mock.patch.object(bots, "explode_at", lambda obj, at, *a, **k: self.booms.append(at)),
                  mock.patch.dict(bots._REPORTED, {}, clear=True), mock.patch.dict(bots._WENT_OFF, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def cast(self, msgs):
        self.sent += [(round(self.now - 1000.0, 2), bytes(m)) for m in msgs]

    def run_for(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.now += 0.05
            bots.run_timers()

    def places(self):
        return [(t, struct.unpack_from("<3h", m, 11)) for t, m in self.sent if m[0] == 0xCE]

    def throw(self, who=BOT, to=1200.0):
        bots.on_throw(bots._grenade_throw(who, [0.0, 0.0, 0.0], [to, 0.0, 0.0]), self.cast)
        self.run_for(4.0)
        return self.places()

    def test_a_bots_frag_lies_on_the_floor_where_it_was_thrown(self):
        p = self.throw()
        self.assertGreater(max(y for _t, (_x, y, _z) in p), 170)                  # it flew
        x, y, _z = p[-1][1]
        self.assertLessEqual(y, 15)
        self.assertTrue(1100 < x < 1600, x)
        self.assertTrue(all(b[1] <= 60 for t, b in p if t > 1.9), "still in the air")
        (at,) = self.booms                                                        # and it goes off there
        self.assertAlmostEqual(at[1], 0.0, delta=10.0)
        boom = next(m for _t, m in self.sent if m[0] == 0x8F)
        self.assertLess(struct.unpack_from("<3f", boom, 5)[1], 15.0)

    def test_a_wall_sends_it_back(self):
        bots._STATE["sight3d"] = Box(wall=800.0)
        p = self.throw()
        self.assertLess(max(b[0] for _t, b in p), 801)
        self.assertLessEqual(p[-1][1][1], 15)

    def test_down_from_a_roof(self):
        t = bots._grenade_throw(BOT, [0.0, 600.0, 0.0], [900.0, 0.0, 0.0])
        bots.on_throw(t, self.cast)
        self.run_for(4.0)
        self.assertLessEqual(self.places()[-1][1][1], 15)

    def test_no_floor_known_or_no_grid(self):
        for grid in (None, mock.Mock(solid_at=lambda p: False, floor_below=lambda *a: None)):
            bots._STATE["sight3d"], self.sent = grid, []
            self.assertTrue(-15 <= self.throw()[-1][1][1] <= 15, grid)

    def test_a_players_and_switched_off_as_before(self):
        self.assertEqual(self.throw(who=PLAYER)[-1][1][1], 150)                   # (until the player's own game reports it)
        bots._STATE["bot_grenade_ground"], self.sent = False, []
        self.assertEqual(self.throw()[-1][1][1], 150)

    def ball(self, dst=(900.0, 0.0, 0.0)):
        bots.bot_snowball(BOT, (0.0, 0.0, 0.0), dst, 120.0, self.now, [], self.cast)
        self.run_for(3.0)
        gone = [t for t, m in self.sent if m[0] == 0xB4]
        self.assertEqual(len(gone), 1)
        return self.places(), gone[0]

    def test_the_snowball_flies_and_is_gone_where_it_lands(self):
        p, gone = self.ball()
        self.assertGreaterEqual(len(p), 6)
        self.assertEqual(p[0][1], (0, 150, 0))
        self.assertTrue(all(b[1][0] > a[1][0] for a, b in zip(p, p[1:])))
        self.assertEqual(p[-1][1], (900, 120, 0))
        self.assertGreater(max(b[1] for _t, b in p), 160)                         # an arc
        self.assertAlmostEqual(p[-1][0], math.dist((0, 150), (900, 120)) / SPEED, delta=0.1)
        self.assertTrue(p[-1][0] <= gone <= p[-1][0] + 0.2)

    def test_the_snowball_stops_at_a_wall(self):
        bots._STATE["sight3d"] = Box(wall=500.0)
        p, gone = self.ball()
        self.assertTrue(450 < p[-1][1][0] <= 500, p[-1])
        self.assertLess(gone, 0.55)

    def test_the_snowball_switched_off(self):
        bots._STATE["bot_snowball_flight"] = False
        p, gone = self.ball()
        self.assertEqual(p, [])
        self.assertAlmostEqual(gone, 900.5 / SPEED + 0.2, delta=0.1)

    def test_the_settings(self):
        for on in (True, False):
            bots.set_extras({"bot_grenade_ground": on, "bot_snowball_flight": on} if on else {})
            self.assertEqual((bots._STATE["bot_grenade_ground"], bots._STATE["bot_snowball_flight"]), (on, on))


if __name__ == "__main__":
    unittest.main()
