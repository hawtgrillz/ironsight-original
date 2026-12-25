# SPDX-License-Identifier: AGPL-3.0-only
"""Bots ride Island's elevator (Nov 11): map_triggers.ELEVATORS, bots.add_elevators,
bots._elevator_step, map_triggers.elevator_state."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots, map_triggers  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"
CFG = map_triggers.ELEVATORS[1014][0]
PID = struct.pack("<I", 0x7E1E0001)


class Car:
    def __init__(self, level="bottom", moving=False, t0=None, way=None):
        self.st = {"level": level, "moving": moving, "t0": t0, "dir": way}   # map_triggers.elevator_state
        self.pressed = []

    def state(self, cfg):
        return dict(self.st)

    def press(self, pid, name):
        self.pressed.append((pid, name))


class Base(unittest.TestCase):
    def setUp(self):
        saved_nav = copy.deepcopy(dict(bots._NAV))
        keys = ("elevators", "elevator_closed", "elevator_state_hook", "elevator_press_hook",
                "bot_elevators", "link_blocked_hook")
        saved = {k: bots._STATE[k] for k in keys if k in bots._STATE}

        def restore():
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            for k in keys:
                if k in saved:
                    bots._STATE[k] = saved[k]
                else:
                    bots._STATE.pop(k, None)     # absent stays absent (defaults)
        self.addCleanup(restore)
        # the stops' ways out and a floor on each level
        bots.set_nav({"nodes": [[1435.0, 302.0, -435.0], [1275.0, 302.0, -535.0], [1705.0, 302.0, -290.0],
                                [836.0, 990.0, -480.0], [490.0, 1002.0, -480.0]],
                      "edges": [[1, 2], [0], [0], [4], [3]]})
        bots._STATE["link_blocked_hook"] = None
        bots._STATE["elevator_closed"] = {}
        bots._STATE["bot_elevators"] = True
        self.assertEqual(bots.add_elevators([CFG]), 1)
        self.e = bots._STATE["elevators"][0]
        self.car = Car()
        bots._STATE["elevator_state_hook"] = self.car.state
        bots._STATE["elevator_press_hook"] = self.car.press

    def bot(self, at, path):
        return {"id": PID, "pos": list(at), "path": list(path), "seg_y": at[1]}


class Links(Base):
    def test_stops_and_the_ride_are_linked(self):
        nodes, edges = bots._NAV["nodes"], bots._NAV["edges"]
        b, t = self.e["b"], self.e["t"]
        self.assertEqual(b, 1)                       # the path point already at the bottom stop
        self.assertEqual(nodes[t], [1270.0, 1001.0, -520.0])
        self.assertIn(t, edges[b])
        self.assertIn(b, edges[t])
        self.assertIn(3, edges[t])                   # out at the top, toward (836, 990, -480)
        self.assertEqual(bots._route(2, 4), [2, 0, 1, t, 3, 4])

    def test_no_way_out_no_elevator(self):
        bots.set_nav({"nodes": [[1275.0, 302.0, -535.0]], "edges": [[]]})
        self.assertEqual(bots.add_elevators([CFG]), 0)
        self.assertEqual(bots._STATE["elevators"], [])


class Ride(Base):
    def test_walks_in_when_the_car_is_there(self):
        b = self.bot([1435.0, 302.0, -435.0], [1, self.e["t"], 3])
        self.assertFalse(bots._elevator_step(b, bots._NAV["nodes"], 100.0))
        self.assertEqual(self.car.pressed, [])

    def test_presses_and_rides_up(self):
        nodes, t = bots._NAV["nodes"], self.e["t"]
        b = self.bot(nodes[1], [t, 3])
        self.assertTrue(bots._elevator_step(b, nodes, 100.0))
        self.assertEqual(self.car.pressed, [(PID, "input_f_t_elev1")])
        bots._elevator_step(b, nodes, 100.5)
        self.assertAlmostEqual(b["pos"][1], 302.0)          # doors still closing
        bots._elevator_step(b, nodes, 100.0 + (0.776 + 3.812) / 2)
        self.assertAlmostEqual(b["pos"][1], (302.0 + 1001.0) / 2, delta=1.0)
        bots._elevator_step(b, nodes, 104.0)
        self.assertAlmostEqual(b["pos"][1], 1001.0)
        self.assertIn("elev", b)                              # doors not open yet
        bots._elevator_step(b, nodes, 104.9)
        self.assertNotIn("elev", b)
        self.assertEqual(b["path"], [3])                      # out it walks

    def test_calls_the_car_down_and_waits(self):
        self.car.st["level"] = "top"
        b = self.bot([1500.0, 302.0, -435.0], [1, self.e["t"], 3])
        self.assertTrue(bots._elevator_step(b, bots._NAV["nodes"], 100.0))
        self.assertEqual(self.car.pressed, [(PID, "input_f_t_elev22")])   # the bottom floor's button
        self.assertFalse(b.get("moving"))

    def test_calls_the_car_up_from_the_top(self):
        b = self.bot([836.0, 990.0, -480.0], [self.e["t"], 1, 0])
        self.assertTrue(bots._elevator_step(b, bots._NAV["nodes"], 100.0))
        self.assertEqual(self.car.pressed, [(PID, "input_f_t_elev13")])   # the top floor's button

    def test_gives_up_after_a_while(self):
        self.car.st.update(level="top", moving=True, t0=99.0, dir="up")
        b = self.bot([1500.0, 302.0, -435.0], [1, self.e["t"], 3])
        self.assertTrue(bots._elevator_step(b, bots._NAV["nodes"], 100.0))
        self.assertTrue(bots._elevator_step(b, bots._NAV["nodes"], 100.0 + bots.ELEVATOR_WAIT_SECONDS + 1))
        self.assertEqual(b["path"], [])
        closed = bots.elevator_blocked_links(now=100.0 + bots.ELEVATOR_WAIT_SECONDS + 2)
        self.assertIn((1, self.e["t"]), closed)
        self.assertIn((self.e["t"], 1), closed)
        self.assertEqual(bots.elevator_blocked_links(now=200.0), set())

    def test_rides_along_when_someone_else_sends_it(self):
        nodes, t = bots._NAV["nodes"], self.e["t"]
        self.car.st.update(level="top", moving=True, t0=100.0, dir="up")
        b = self.bot(nodes[1], [0, 2])               # just standing in the car
        self.assertTrue(bots._elevator_step(b, nodes, 100.3))
        self.assertEqual(b["elev"]["to"], t)
        bots._elevator_step(b, nodes, 105.0)
        self.assertAlmostEqual(b["pos"][1], 1001.0)
        self.assertEqual(b["path"], [])              # a new way from up here

    def test_waits_in_the_car_when_the_button_does_nothing(self):
        # Nov 12, a player's report: a press the car ignored (its doors still
        # playing) must not start the bot's ride
        nodes, t = bots._NAV["nodes"], self.e["t"]

        def ignored(pid, name):
            self.car.pressed.append((pid, name))
            return False
        bots._STATE["elevator_press_hook"] = ignored
        b = self.bot(nodes[1], [t, 3])
        self.assertTrue(bots._elevator_step(b, nodes, 100.0))
        self.assertNotIn("elev", b)
        self.assertTrue(bots._elevator_step(b, nodes, 102.0))
        self.assertAlmostEqual(b["pos"][1], 302.0)            # still at the bottom
        self.assertEqual(len(self.car.pressed), 2)            # it pressed again
        bots._STATE["elevator_press_hook"] = self.car.press  # the button lights up again
        self.assertTrue(bots._elevator_step(b, nodes, 103.0))
        self.assertEqual(b["elev"]["t0"], 103.0)               # now it rides
        b2 = self.bot(nodes[1], [t, 3])
        bots._STATE["elevator_press_hook"] = ignored
        bots._elevator_step(b2, nodes, 200.0)
        self.assertTrue(bots._elevator_step(b2, nodes, 200.0 + bots.ELEVATOR_WAIT_SECONDS + 1))
        self.assertEqual(b2["path"], [])                       # gave up: another way

    def test_left_at_the_top_when_the_car_goes(self):
        nodes, t = bots._NAV["nodes"], self.e["t"]
        self.car.st.update(level="bottom", moving=True, t0=95.0, dir="down")
        b = self.bot(nodes[t], [3, 4])
        self.assertTrue(bots._elevator_step(b, nodes, 100.0))
        self.assertEqual(b["pos"], nodes[3])         # out on the floor, not in the air


class CarState(unittest.TestCase):
    def setUp(self):
        map_triggers.reset(1014)
        self.addCleanup(map_triggers.reset, None)

    def test_starts_at_the_bottom_and_follows_presses(self):
        st = map_triggers.elevator_state(1014, CFG, now=10.0)
        self.assertEqual((st["level"], st["moving"]), ("bottom", False))
        sent = []
        name = b"input_f_t_elev1"
        ok = map_triggers.on_press(1014, b"\x98" + bytes([len(name)]) + name + PID,
                                   lambda due, fn: None, sent.extend, lambda: 1000, now=20.0)
        self.assertTrue(ok)
        st = map_triggers.elevator_state(1014, CFG, now=21.0)
        self.assertEqual((st["level"], st["moving"], st["dir"], st["t0"]), ("top", True, "up", 20.0))
        st = map_triggers.elevator_state(1014, CFG, now=25.0)
        self.assertEqual((st["level"], st["moving"]), ("top", False))
        # a press while it runs starts nothing
        map_triggers.on_press(1014, b"\x98" + bytes([15]) + b"input_f_t_elev2" + PID,
                              lambda due, fn: None, sent.extend, lambda: 1000, now=21.0)
        self.assertEqual(map_triggers.elevator_state(1014, CFG, now=25.0)["level"], "top")


class StationLift(unittest.TestCase):
    """Nov 14, a player: bot paths on Station's lift."""
    ST = map_triggers.ELEVATORS[1024][0]

    def setUp(self):
        map_triggers.reset(1024)
        self.addCleanup(map_triggers.reset, None)

    def test_its_buttons_are_in_the_maps_triggers(self):
        import json
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "map_triggers.json")) as fh:
            trig = json.load(fh)["1024"]
        for name in self.ST["up"] + self.ST["down"]:
            self.assertIn(name, trig)

    def test_the_car_goes_up_and_comes_down(self):
        name = b"input_f_t_elv3"
        self.assertTrue(map_triggers.on_press(1024, b"\x98" + bytes([len(name)]) + name + PID,
                                              lambda due, fn: None, [].extend, lambda: 1000, now=20.0))
        st = map_triggers.elevator_state(1024, self.ST, now=23.0)
        self.assertEqual((st["level"], st["moving"], st["dir"]), ("top", True, "up"))
        self.assertTrue(map_triggers.elevator_state(1024, self.ST, now=25.7)["moving"])     # doors still opening
        self.assertFalse(map_triggers.elevator_state(1024, self.ST, now=26.5)["moving"])    # out at 6.4 s
        name = b"input_f_t_elv2_1"                                   # called down from below
        self.assertTrue(map_triggers.on_press(1024, b"\x98" + bytes([len(name)]) + name + PID,
                                              lambda due, fn: None, [].extend, lambda: 1000, now=40.0))
        self.assertEqual(map_triggers.elevator_state(1024, self.ST, now=41.0)["level"], "bottom")

    def test_its_stops_join_the_maps_paths(self):
        import json
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "map_nav.json")) as fh:
            nav = json.load(fh)["station"]
        saved = dict(bots._NAV), bots._STATE.get("elevators")
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved[0]),
                                 bots._STATE.__setitem__("elevators", saved[1])))
        bots._NAV.clear()
        bots._NAV.update({"nodes": [list(n) for n in nav["nodes"]], "edges": [list(e) for e in nav["edges"]]})
        self.assertEqual(bots.add_elevators([self.ST]), 1)
        e = bots._STATE["elevators"][0]
        nodes = bots._NAV["nodes"]
        self.assertLess(abs(nodes[e["b"]][1] - 21), 10)
        self.assertLess(abs(nodes[e["t"]][1] - 521), 10)
        self.assertIn(e["t"], bots._NAV["edges"][e["b"]])                # the ride


class ServerPress(unittest.TestCase):
    """login_flow._elevator_press: whether a bot's press set the car off."""

    def setUp(self):
        from sightline_dev import login_flow
        self.lf = login_flow
        map_triggers.reset(1014)
        self.addCleanup(map_triggers.reset, None)
        current = login_flow.current_map
        self.addCleanup(setattr, login_flow, "current_map", current)
        login_flow.current_map = lambda: 1014
        timers = list(bots._STATE["timers"])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))

    def test_a_press_while_the_car_is_busy_starts_nothing(self):
        self.assertTrue(self.lf._elevator_press(PID, "input_f_t_elev1"))
        self.assertFalse(self.lf._elevator_press(PID, "input_f_t_elev2"))    # still riding up


if __name__ == "__main__":
    unittest.main()
