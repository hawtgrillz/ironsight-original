# SPDX-License-Identifier: AGPL-3.0-only
"""Cloud 9's gondola and Discovery's (Hide's) cable cars from their level files (Dec 18). Each car moves in a straight line between two waypoints (.trg move_to_object), started by a
press at either station. With "bot_car_ride" (off by default) the bots' points along a car's track that have no floor
under them stand only where the car is: in the end's F box while it stands there, nowhere while it moves. Cloud 9's
gondola runs over a drop, and 28 bot points ran its whole track in the air; Discovery's cars have none left."""
import math
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, hazards, map_anims, map_triggers as mt, sight3d  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

PLAYER = struct.pack("<I", 0x00012345)
BUTTONS = {"1005": {"gon1": ("input_f_f_gon1", "input_f_f_gon2")},
           "1016": {"cable_a": ("input_f_cable_a01", "input_f_cable_a02"),
                    "cable_b": ("input_f_cable_b01", "input_f_cable_b02")}}


def press(name):
    n = name.encode()
    return b"\x98" + bytes([len(n)]) + n + PLAYER + bytes(30)


class CarData(unittest.TestCase):
    def test_each_cars_object_is_what_its_buttons_move_for_its_time(self):
        for mp, cars in hazards.CARS.items():
            for car in cars:
                for name in BUTTONS[mp][car["name"]]:
                    _plan, _ends, movers = mt._plan(mp, name)
                    self.assertIn(car["object"], movers, (mp, name))
                    a, b = movers[car["object"]]
                    span = (b - a) / 1000.0
                    self.assertTrue(car["seconds"] - 0.2 <= span <= car["seconds"] + 2.0, (mp, name, span))

    def test_the_cars_clocks_run_as_long_as_their_moves(self):
        seconds = {c["name"]: c["seconds"] for cars in hazards.CARS.values() for c in cars}
        k0 = map_anims.KIND0_OBJECTS
        self.assertEqual(k0["1016"]["00000024b1048070"]["play"], seconds["cable_a"])
        self.assertEqual(k0["1016"]["00000424b1048070"]["play"], seconds["cable_b"])
        self.assertEqual(k0["1005"]["00000000b0358e41"]["play"], seconds["gon1"])


class CarPosition(unittest.TestCase):
    def setUp(self):
        self.car = hazards.CARS["1005"][0]

    def at(self, got, now):
        with mock.patch.object(mt, "object_move", lambda m, o: got):
            return hazards.car_position(1005, self.car, now)

    def test_at_end_a_until_a_press(self):
        self.assertEqual(self.at(None, 100.0), (list(self.car["a"]), False))

    def test_a_straight_line_at_even_speed(self):
        pos, moving = self.at((1, 100.0), 107.5)
        self.assertTrue(moving)
        for k in range(3):
            self.assertAlmostEqual(pos[k], (self.car["a"][k] + self.car["b"][k]) / 2, places=3)
        self.assertEqual(self.at((1, 100.0), 115.1), (list(self.car["b"]), False))
        self.assertEqual(self.at((2, 200.0), 199.0), (list(self.car["b"]), False))     # the 2nd: not started, at b
        self.assertEqual(self.at((2, 200.0), 216.0), (list(self.car["a"]), False))     # and back

    def test_a_press_records_the_move(self):
        mt.reset("1005")
        self.addCleanup(mt.reset, "1005")
        sent, timers = [], []
        self.assertTrue(mt.on_press("1005", press("input_f_f_gon1"), lambda due, fn: timers.append((due, fn)),
                                    sent.extend, lambda: 5_000_000, now=100.0))
        moves_start = mt.object_move("1005", self.car["object"])
        self.assertIsNotNone(moves_start)
        self.assertEqual(moves_start[0], 1)
        self.assertAlmostEqual(moves_start[1], 100.0, delta=0.2)
        self.assertIsNone(mt.object_move("1005", hazards.CARS["1016"][0]["object"]))


class CloudNineGondola(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = lf.map_nav("skypark")
        cls.nodes = [list(n) for n in g["nodes"]]
        cls.edges = [list(e) for e in g["edges"]]
        cls.grid = sight3d.grid_for("skypark")
        if cls.grid is None:
            raise unittest.SkipTest("no Cloud 9 sight grid here")

    def closed(self, state):
        hazards._car_cache.clear()
        def pos(map_id, car, now=None):
            return (list(car["b"]) if state == "b" else list(car["a"])), state == "moving"
        with mock.patch.object(hazards, "car_position", pos):
            return hazards.car_floor_links(1005, self.nodes, self.edges, self.grid)

    def points(self):
        hazards._car_cache.clear()
        return hazards.car_track_points(1005, self.nodes, self.grid)[0]

    def test_the_track_is_in_the_air(self):
        p = self.points()
        self.assertGreaterEqual(len(p["track"]), 20)
        self.assertTrue(p["a"] and p["b"])
        for i in p["track"]:
            x, y, z = self.nodes[i][:3]
            self.assertIsNone(self.grid.floor_below(x, y + 30, z, 430.0), i)

    def test_only_the_cars_end_stands(self):
        p = self.points()
        for state, stand in (("a", p["a"]), ("b", p["b"]), ("moving", set())):
            closed = self.closed(state)
            for i in p["track"]:
                opened = [v for v in self.edges[i] if (i, v) not in closed]
                if i in stand:
                    self.assertTrue(opened, (state, i))
                else:
                    self.assertEqual(opened, [], (state, i))
            self.assertEqual({(v, u) for u, v in closed}, closed, state)

    def test_nothing_away_from_the_track_is_cut_off(self):
        track = self.points()["track"]
        n = len(self.nodes)
        def comp(closed):
            und = [set() for _ in range(n)]
            for u, es in enumerate(self.edges):
                for v in es:
                    if v < n and (u, v) not in closed:
                        und[u].add(v); und[v].add(u)
            start = next(i for i in range(n) if i not in track and und[i])
            seen = {start}; q = [start]
            while q:
                for w in und[q.pop()]:
                    if w not in seen:
                        seen.add(w); q.append(w)
            return seen
        before = comp(set())
        for state in ("a", "b", "moving"):
            after = comp(self.closed(state))
            self.assertEqual({i for i in before if i not in track} - after, set(), state)

    def test_the_hook_and_the_setting(self):
        saved_nav, saved_grid = dict(bots._NAV), bots._STATE.get("sight3d")
        self.addCleanup(lambda: bots.set_nav(saved_nav or None))
        self.addCleanup(lambda: bots._STATE.__setitem__("sight3d", saved_grid))
        bots.set_nav({"nodes": self.nodes, "edges": self.edges})
        bots._STATE["sight3d"] = self.grid
        ours = self.closed("moving")
        self.assertTrue(ours)
        def pos(map_id, car, now=None):
            return list(car["a"]), True
        with mock.patch.object(lf, "current_map", lambda: 1005), mock.patch.object(hazards, "car_position", pos):
            hazards._car_cache.clear()
            with mock.patch.object(lf, "match_settings", lambda: {"bot_car_ride": True}):
                self.assertTrue(ours <= lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertFalse(ours <= lf._links_through_whole_glass())


class DiscoveryCableCars(unittest.TestCase):
    def test_none_of_their_points_is_in_the_air(self):
        g = lf.map_nav("hide")
        nodes, edges = [list(n) for n in g["nodes"]], [list(e) for e in g["edges"]]
        grid = sight3d.grid_for("hide")
        if grid is None:
            self.skipTest("no Hide sight grid here")
        hazards._car_cache.clear()
        pts = hazards.car_track_points(1016, nodes, grid)
        self.assertEqual([p["name"] for p in pts], ["cable_a", "cable_b"])
        for p in pts:
            raw_air = {i for i in p["track"] if i < g.get("extra_base", len(nodes))}
            self.assertEqual(raw_air, set(), p["name"])       # the map's own points: none along a cable in the air


if __name__ == "__main__":
    unittest.main()
