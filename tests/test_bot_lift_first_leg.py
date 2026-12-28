# SPDX-License-Identifier: AGPL-3.0-only
"""A way that begins with a lift's ride waits for the lift, it doesn't start up the shaft ("bot_no_up_jumps"; Dec 27)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

BOTTOM, TOP, AWAY, OUT = [1275.0, 302.0, -535.0], [1270.0, 1001.0, -520.0], [836.0, 990.0, -480.0], [1435.0, 302.0, -435.0]
LIFT = {"name": "lift", "b": 0, "t": 1, "bx_node": 3, "tx_node": 2, "up": (1, 2), "down": (3, 4), "up_open": 9.0, "down_open": 9.0,
        "up_ride": (1.0, 8.0), "down_ride": (1.0, 8.0)}


class LiftFirstLeg(unittest.TestCase):
    def setUp(self):
        self.level, self.pressed = "bottom", []
        for p in (mock.patch.dict(bots._STATE, {"no_up_jumps": True, "elevators": [LIFT], "bot_elevators": True, "ladders": False,
                                                "sight3d": None, "point_hold": False, "finished": False, "paused": False,
                                                "elevator_closed": {}, "fall_time": False,
                                                "elevator_state_hook": lambda cfg: {"moving": False, "level": self.level, "dir": None, "t0": None},
                                                "elevator_press_hook": lambda *a: self.pressed.append(a) or True}),
                  mock.patch.dict(bots._NAV, {"nodes": [BOTTOM, TOP, AWAY, OUT], "edges": [[1, 3], [0, 2], [1], [0]]}),
                  mock.patch.object(bots, "is_live", lambda *a: True),
                  mock.patch.object(bots, "_start_node", lambda pos: 0),
                  mock.patch.object(bots, "_route_walk", lambda *a: None),
                  mock.patch.object(bots, "_varied_route", lambda *a: [0, 1, 2]),
                  mock.patch.object(bots, "_from_here", lambda pos, route: list(route[1:])),
                  mock.patch.object(bots, "_danger_ahead", lambda *a: False)):
            p.start()
            self.addCleanup(p.stop)

    def step(self):
        b = {"id": 7, "pos": list(BOTTOM), "seg_y": 302.0, "path": [], "last": 0.0, "yaw": 0, "team": 0, "hp": 100.0}
        bots._advance(b, 0.2)
        return b

    def test_it_presses_and_rides(self):
        b = self.step()
        self.assertEqual(b["pos"], BOTTOM)
        self.assertEqual((b["elev"]["to"], b["elev"]["way"], len(self.pressed)), (1, "up", 1))

    def test_no_car_another_way(self):
        self.level = "top"
        b = self.step()
        self.assertEqual((b["pos"][1], b["path"], b.get("elev")), (302.0, [], None))

    def test_off_as_before(self):
        bots._STATE["no_up_jumps"] = False
        self.assertEqual(self.step()["pos"][1] > 900.0, True)          # up the shaft at once


if __name__ == "__main__":
    unittest.main()
