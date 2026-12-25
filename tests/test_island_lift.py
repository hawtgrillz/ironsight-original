# SPDX-License-Identifier: AGPL-3.0-only
"""Island's lift (Dec 18): two settings, both off by default.

"bot_audit_lift_cars" (bots._audit_lift_points): the bot check counts an elevator's car as a floor where it is now.
Island's 7 bot_air reports in 56 bots-only runs were bots in its car at the top stop, 686 cm over the grid's floor.

"bot_elevator_out_when_stopped" (bots._out_of_empty_car): a stopped bot in a lift's stop with no car there goes out to
the floor. One that stopped at Island's top stop to shoot with the car down stayed 7 m up: it never reached
_elevator_step's own move out, and _settle left it up (official players stood on that spot, in the car)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

NODES = [[1275.0, 302.0, -535.0],      # 0 bottom stop
         [1270.0, 1001.0, -520.0],     # 1 top stop
         [900.0, 302.0, -535.0],       # 2 bottom way out
         [836.0, 990.0, -480.0]]       # 3 top way out
CFG = {"name": "island", "b": 0, "t": 1, "bx_node": 2, "tx_node": 3}


def car(level, moving=False, way=None):
    return lambda cfg: {"level": level, "moving": moving, "t0": 0.0 if way else None, "dir": way}


class OutOfEmptyCar(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("elevators", "elevator_state_hook")}
        bots._STATE["elevators"] = [dict(CFG)]

    def tearDown(self):
        bots._STATE.update(self.saved)

    def bot(self, pos):
        return {"pos": list(pos), "seg_y": pos[1], "path": [5], "target": 9}

    def test_top_stop_car_at_bottom_goes_out(self):
        bots._STATE["elevator_state_hook"] = car("bottom")
        b = self.bot([1230.0, 1001.0, -520.0])
        self.assertTrue(bots._out_of_empty_car(b, NODES))
        self.assertEqual(b["pos"], NODES[3])
        self.assertEqual(b["seg_y"], NODES[3][1])
        self.assertEqual(b["path"], [])

    def test_top_stop_car_there_stays(self):
        bots._STATE["elevator_state_hook"] = car("top")
        b = self.bot([1230.0, 1001.0, -520.0])
        self.assertFalse(bots._out_of_empty_car(b, NODES))
        self.assertEqual(b["pos"], [1230.0, 1001.0, -520.0])

    def test_bottom_stop_stays(self):
        # the shaft's floor holds it, the car up there or on its way down (map_triggers.elevator_state gives a moving
        # car's level as where it is going, so "bottom" while it comes down, as _elevator_step reads it too)
        b = self.bot([1275.0, 302.0, -535.0])
        for st in (car("top"), car("bottom", moving=True, way="down")):
            bots._STATE["elevator_state_hook"] = st
            self.assertFalse(bots._out_of_empty_car(b, NODES))
            self.assertEqual(b["pos"], [1275.0, 302.0, -535.0])

    def test_riding_or_away_untouched(self):
        bots._STATE["elevator_state_hook"] = car("bottom")
        riding = dict(self.bot([1270.0, 1001.0, -520.0]), elev={"to": 0, "way": "down", "t0": 0.0})
        self.assertFalse(bots._out_of_empty_car(riding, NODES))
        away = self.bot([836.0, 990.0, -480.0])
        self.assertFalse(bots._out_of_empty_car(away, NODES))
        self.assertEqual(away["pos"], [836.0, 990.0, -480.0])

    def test_cable_car_left_alone(self):
        bots._STATE["elevators"] = [dict(CFG, car=True)]
        bots._STATE["elevator_state_hook"] = car("bottom")
        self.assertFalse(bots._out_of_empty_car(self.bot([1230.0, 1001.0, -520.0]), NODES))

    def test_setting_default_off(self):
        saved = bots._STATE.get("elevator_out_stopped")
        try:
            bots.set_extras({})
            self.assertFalse(bots._STATE["elevator_out_stopped"])
            bots.set_extras({"bot_elevator_out_when_stopped": True})
            self.assertTrue(bots._STATE["elevator_out_stopped"])
        finally:
            bots.set_extras({})
            bots._STATE["elevator_out_stopped"] = saved


class AuditLiftPoints(unittest.TestCase):
    """The bot check counts a lift's car as a floor where it is now (bots._audit_lift_points, match setting
    "bot_audit_lift_cars", off by default): Island's 7 bot_air reports in 56 runs were bots in its car at the top."""
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("elevators", "elevator_state_hook")}
        self.nav = dict(bots._NAV)
        bots._NAV["nodes"] = [list(n) for n in NODES]
        bots._STATE["elevators"] = [dict(CFG, up_ride=(1.0, 4.0), down_ride=(1.0, 4.0))]

    def tearDown(self):
        bots._STATE.update(self.saved)
        bots._NAV.clear()
        bots._NAV.update(self.nav)

    def test_car_still_at_a_stop(self):
        bots._STATE["elevator_state_hook"] = car("top")
        pts = bots._audit_lift_points(0.0)
        self.assertEqual([p[1] for p in pts], [1001.0, 1001.0])
        self.assertEqual([(p[0], p[2]) for p in pts], [(1275.0, -535.0), (1270.0, -520.0)])
        bots._STATE["elevator_state_hook"] = car("bottom")
        self.assertEqual([p[1] for p in bots._audit_lift_points(0.0)], [302.0, 302.0])

    def test_car_riding_is_on_its_way(self):
        bots._STATE["elevator_state_hook"] = lambda cfg: {"level": "top", "moving": True, "t0": 0.0, "dir": "up"}
        y = bots._audit_lift_points(2.5)[0][1]                 # half way through the ride (1 s to 4 s)
        self.assertAlmostEqual(y, (302.0 + 1001.0) / 2, delta=1.0)

    def test_cable_car_and_no_hook(self):
        bots._STATE["elevators"] = [dict(CFG, car=True)]
        bots._STATE["elevator_state_hook"] = car("top")
        self.assertEqual(bots._audit_lift_points(0.0), [])
        bots._STATE["elevators"] = [dict(CFG)]
        bots._STATE["elevator_state_hook"] = None
        self.assertEqual(bots._audit_lift_points(0.0), [])

    def test_setting_default_off(self):
        saved = bots._STATE.get("audit_lift_cars")
        try:
            bots.set_extras({})
            self.assertFalse(bots._STATE["audit_lift_cars"])
            bots.set_extras({"bot_audit_lift_cars": True})
            self.assertTrue(bots._STATE["audit_lift_cars"])
        finally:
            bots.set_extras({})
            bots._STATE["audit_lift_cars"] = saved


if __name__ == "__main__":
    unittest.main()
