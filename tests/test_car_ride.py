# SPDX-License-Identifier: AGPL-3.0-only
"""Bots riding Cloud 9's gondola and Discovery's (Hide's) cable cars (Dec 18; "bot_car_ride", off by default). Each car is one of the bots' elevators (hazards.car_elevators): a stop at each
station, the ride between them, open only while the car stands (car_ride_links). A bot presses the station's F button
as a player does (the call from the platform, then the car's own), rides across with the car (bots._ride_car), and
walks out at the other end. The car's line and direction are the official riders' (Cloud 9: 2408 player states in 20
runs, within 77 cm of a straight line at even speed at the median; the first run from A with flag 0, as ours)."""
import math
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, hazards, map_triggers as mt, sight3d  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

PLAYER = struct.pack("<I", 0x00012345)


def press_msg(name):
    n = name.encode()
    return b"\x98" + bytes([len(n)]) + n + PLAYER + bytes(30)


class Clock:
    def __init__(self, t=100.0):
        self.t, self.sent, self.timers = t, [], []

    def press(self, mp, name):
        before = (mt._S.get("started") or {}).get(name)
        mt.on_press(mp, press_msg(name), lambda due, fn: self.timers.append((due, fn)), self.sent.extend,
                    lambda: 5_000_000, now=self.t)
        return (mt._S.get("started") or {}).get(name) != before

    def run_timers(self):
        for _d, fn in sorted(self.timers, key=lambda x: x[0]):
            fn()
        self.timers.clear()


class Direction(unittest.TestCase):
    def test_our_presses_send_the_official_flags(self):
        """First run from A goes out with flag 0 (13 official runs A to B had it), the next with 1 (7 back)."""
        mt.reset(1005)
        self.addCleanup(mt.reset, 1005)
        c = Clock()
        flags = []
        for name in ("input_f_f_gon1", "input_f_f_gon2"):
            c.sent.clear()
            self.assertTrue(c.press(1005, name))
            c.run_timers()
            flags += [mt._split(p)[1][mt.FLAG_AT] for p in c.sent
                      if p[0] == 0x98 and mt._split(p)[0] in (b"mov_obj_t_gon1mo1", "mov_obj_t_gon1mo1")]
            c.t += 30.0
        self.assertEqual(flags, [0, 1])

    def test_position_and_state_follow_the_moves(self):
        mt.reset(1005)                         # the server's map id is a number
        self.addCleanup(mt.reset, 1005)
        car = hazards.CARS["1005"][0]
        cfg = {"car": True, "object": car["object"], "up_ride": (0.07, 15.07), "down_ride": (0.07, 15.07),
               "up_open": 15.4, "down_open": 15.4}
        self.assertEqual(hazards.car_position(1005, car, 99.0), (list(car["a"]), False))
        self.assertEqual(hazards.car_state(1005, cfg, 99.0)["level"], "bottom")
        c = Clock(100.0)
        self.assertTrue(c.press(1005, "input_f_f_gon1"))
        pos, moving = hazards.car_position(1005, car, 107.57)
        self.assertTrue(moving)
        self.assertAlmostEqual(pos[2], (car["a"][2] + car["b"][2]) / 2, delta=5.0)
        st = hazards.car_state(1005, cfg, 105.0)
        self.assertEqual((st["level"], st["moving"], st["dir"]), ("top", True, "up"))
        self.assertFalse(hazards.car_state(1005, cfg, 116.0)["moving"])
        self.assertEqual(hazards.car_position(1005, car, 116.0), (list(car["b"]), False))
        c.t = 130.0
        self.assertTrue(c.press(1005, "input_f_f_gon1"))        # the same station's button: back to A
        self.assertEqual(hazards.car_state(1005, cfg, 131.0)["dir"], "down")
        self.assertEqual(hazards.car_position(1005, car, 146.0), (list(car["a"]), False))


class Elevators(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maps = {}
        for name, mid in (("skypark", 1005), ("hide", 1016)):
            g = lf.map_nav(name)
            grid = sight3d.grid_for(name)
            if grid is None:
                raise unittest.SkipTest("no sight grids here")
            cls.maps[mid] = ([list(n) for n in g["nodes"]], [list(e) for e in g["edges"]], grid)

    def test_every_car_is_an_elevator_with_ways_out_on_the_floor(self):
        for mid, names in ((1005, ["gon1"]), (1016, ["cable_a", "cable_b"])):
            nodes, _edges, grid = self.maps[mid]
            hazards._car_cache.clear()
            cfgs = hazards.car_elevators(mid, nodes, grid)
            self.assertEqual([c["name"] for c in cfgs], names)
            for c, car in zip(cfgs, hazards.CARS[str(mid)]):
                for stop, ex, box in ((c["bottom"], c["bottom_exit"], car["boxes"][0]),
                                      (c["top"], c["top_exit"], car["boxes"][1])):
                    self.assertTrue(hazards._in_box(stop, box), (mid, c["name"]))
                    self.assertTrue(hazards._bar_stands(grid, *ex), (mid, c["name"], ex))
                    self.assertLessEqual(math.hypot(ex[0] - stop[0], ex[2] - stop[2]), hazards.CAR_EXIT_XZ)
                self.assertEqual(c["up"], car["buttons"])
                self.assertGreater(c["wait"], c["seconds"])

    def test_the_ride_closes_while_the_car_moves(self):
        cfg = {"car": True, "b": 10, "t": 11, "object": b"x" * 8, "up_ride": (0.0, 15.0), "down_ride": (0.0, 15.0),
               "up_open": 15.3, "down_open": 15.3}
        with mock.patch.object(mt, "object_move", lambda m, o: (1, 100.0)):
            self.assertEqual(hazards.car_ride_links(1005, [cfg], 105.0), {(10, 11), (11, 10)})
            self.assertEqual(hazards.car_ride_links(1005, [cfg], 120.0), set())


class Ride(unittest.TestCase):
    """A bot walks to Cloud 9's gondola, calls it, rides it across and walks out (the bots' elevator step, the real
    path points, buttons and chains)."""
    MAP, NAME, CAR, EVENT = 1005, "skypark", 0, "mov_obj_t_gon1mo1"

    def setUp(self):
        g = lf.map_nav(self.NAME)
        self.grid = sight3d.grid_for(self.NAME)
        if self.grid is None:
            self.skipTest("no sight grid here")
        saved = (dict(bots._NAV), bots._STATE.get("elevators"), bots._STATE.get("elevator_state_hook"),
                 bots._STATE.get("elevator_press_hook"), bots._STATE.get("elevator_closed"))
        def restore():
            bots.set_nav(saved[0] or None)
            for k, v in zip(("elevators", "elevator_state_hook", "elevator_press_hook", "elevator_closed"), saved[1:]):
                bots._STATE[k] = v
            mt.reset(self.MAP)
        self.addCleanup(restore)
        bots.set_nav({"nodes": [list(n) for n in g["nodes"]], "edges": [list(e) for e in g["edges"]]})
        hazards._car_cache.clear()
        cfgs = hazards.car_elevators(self.MAP, bots._NAV["nodes"], self.grid)
        self.assertEqual(bots.add_elevators(cfgs), len(hazards.CARS[str(self.MAP)]))
        self.cfg = bots._STATE["elevators"][self.CAR]
        self.car = hazards.CARS[str(self.MAP)][self.CAR]
        bots._STATE["elevator_closed"] = {}
        mt.reset(self.MAP)
        self.clock = Clock(100.0)
        bots._STATE["elevator_state_hook"] = lambda cfg: hazards.car_state(self.MAP, cfg, self.clock.t)
        bots._STATE["elevator_press_hook"] = lambda pid, name: self.clock.press(self.MAP, name)

    def walk(self, bot, until):
        nodes = bots._NAV["nodes"]
        car = self.car
        rode = []
        while self.clock.t < until and (bot["path"] or bot.get("elev")):
            took = bots._elevator_step(bot, nodes, self.clock.t)
            if bot.get("elev"):
                obj, _moving = hazards.car_position(self.MAP, car, self.clock.t)
                rode.append((bot["pos"][2] - obj[2], bot["pos"][0] - obj[0]))
            elif not took and bot["path"]:
                n = nodes[bot["path"][0]]
                d = math.dist(bot["pos"], n[:3])
                if d <= 60.0:
                    bot["pos"] = list(n[:3]); bot["path"].pop(0)
                else:
                    k = 60.0 / d
                    bot["pos"] = [bot["pos"][i] + (n[i] - bot["pos"][i]) * k for i in range(3)]
            self.clock.t += 0.1
        return rode

    def check_ride(self, bot, rode):
        nodes = bots._NAV["nodes"]
        self.assertEqual(bot["path"], [], "it got there")
        self.assertLessEqual(math.dist(bot["pos"], nodes[self.cfg["tx_node"]][:3]), 1.0)
        self.assertGreater(len(rode), 10 * self.car["seconds"] - 20)    # the whole run riding, 0.1 s ticks
        dz = [r[0] for r in rode]; dx = [r[1] for r in rode]
        self.assertLessEqual(max(dz) - min(dz), 30.0)            # it kept its place in the car all the way
        self.assertLessEqual(max(dx) - min(dx), 30.0)
        self.assertTrue(any(p[0] == 0x98 and mt._split(p)[0] in (self.EVENT.encode(), self.EVENT)
                            for p in self.clock.sent) or self.clock.timers)    # its press set the chain going

    def test_boards_at_its_station_and_rides_across(self):
        c = self.cfg
        bot = {"id": 7, "pos": list(bots._NAV["nodes"][c["bx_node"]][:3]), "path": [c["b"], c["t"], c["tx_node"]]}
        rode = self.walk(bot, 100.0 + 2 * self.car["seconds"] + 10.0)
        self.check_ride(bot, rode)

    def test_calls_it_back_from_the_far_end_first(self):
        c = self.cfg
        self.assertTrue(self.clock.press(self.MAP, self.car["buttons"][0]))    # someone sends it to B
        self.clock.t = 101.0
        bot = {"id": 7, "pos": list(bots._NAV["nodes"][c["bx_node"]][:3]), "path": [c["b"], c["t"], c["tx_node"]]}
        rode = self.walk(bot, 101.0 + 4 * self.car["seconds"])
        self.check_ride(bot, rode)
        self.assertGreaterEqual(mt.object_move(self.MAP, self.car["object"])[0], 3)   # there, back, across

    def test_a_rider_does_not_fall(self):
        mid = [(self.cfg["bottom"][i] + self.cfg["top"][i]) / 2 for i in range(3)]
        bot = {"pos": list(mid), "elev": {"to": self.cfg["t"], "way": "up", "t0": 100.0}}
        self.assertFalse(bots._settle(bot, 101.0))
        self.assertEqual(bot["pos"], mid)


class RideDiscoveryCableCar(Ride):
    """The same on Discovery's (Hide's) cable car b: 92 m, 28 s, 4-13 m up."""
    MAP, NAME, CAR, EVENT = 1016, "hide", 1, "mov_obj_cable_b_trmo1"


class Wiring(unittest.TestCase):
    def test_state_hook_and_elevators_behind_the_setting(self):
        car_cfg = {"car": True, "object": hazards.CARS["1005"][0]["object"], "up_ride": (0.07, 15.07),
                   "down_ride": (0.07, 15.07), "up_open": 15.4, "down_open": 15.4}
        with mock.patch.object(lf, "current_map", lambda: 1005):
            self.assertEqual(lf._elevator_state(car_cfg)["level"], "bottom")
        g = lf.map_nav("skypark")
        grid = sight3d.grid_for("skypark")
        if grid is None:
            self.skipTest("no Cloud 9 sight grid here")
        saved = (dict(bots._NAV), bots._STATE.get("elevators"), bots._STATE.get("sight3d"))
        self.addCleanup(lambda: (bots.set_nav(saved[0] or None), bots._STATE.__setitem__("elevators", saved[1]),
                                 bots._STATE.__setitem__("sight3d", saved[2])))
        bots._STATE["sight3d"] = grid
        for settings, want in (({"bot_car_ride": True}, ["gon1"]), ({}, [])):
            bots.set_nav({"nodes": [list(n) for n in g["nodes"]], "edges": [list(e) for e in g["edges"]]})
            hazards._car_cache.clear()
            with mock.patch.object(lf, "current_map", lambda: 1005), mock.patch.object(lf, "match_settings", lambda s=settings: s):
                lf._add_elevators()
            self.assertEqual([c["name"] for c in bots._STATE["elevators"]], want, settings)


if __name__ == "__main__":
    unittest.main()
