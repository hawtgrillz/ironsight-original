# SPDX-License-Identifier: AGPL-3.0-only
"""A bot that dies in the air drops its gun on the floor under it
when "drop_floor_snap" is on; off (the default) keeps where it died."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from sightline_dev import login_flow  # noqa: E402,F401
from sightline_dev import bots  # noqa: E402


class _Grid:
    def __init__(self, floor):
        self.floor = floor

    def floor_below(self, x, y, z, depth):
        if self.floor is None or y < self.floor or y - depth > self.floor:
            return None
        return self.floor


class DropFloorSnap(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("drop_floor_snap", "sight3d")}
        bots._STATE["bots"][990001] = {"pos": (100.0, 300.0, 50.0)}

    def tearDown(self):
        bots._STATE["bots"].pop(990001, None)
        for k, v in self.saved.items():
            if v is None:
                bots._STATE.pop(k, None)
            else:
                bots._STATE[k] = v

    def test_on_lands_on_floor(self):
        bots._STATE["drop_floor_snap"] = True
        bots._STATE["sight3d"] = _Grid(0.0)
        self.assertEqual(bots._drop_pos(990001), (100.0, 0.0, 50.0))

    def test_off_keeps_position(self):
        bots._STATE["drop_floor_snap"] = False
        bots._STATE["sight3d"] = _Grid(0.0)
        self.assertEqual(bots._drop_pos(990001), (100.0, 300.0, 50.0))

    def moving(self, **state):
        keep = {k: bots._STATE.get(k) for k in state}
        self.addCleanup(bots._STATE.update, keep)
        bots._STATE.update(state, drop_floor_snap=True, sight3d=_Grid(0.0))

    def test_a_gun_on_the_ship_stays_on_its_deck(self):
        self.moving(movers_hook=lambda: [_Grid(290.0)])
        self.assertEqual(bots._drop_pos(990001), (100.0, 300.0, 50.0))
        self.moving(movers_hook=lambda: [_Grid(200.0)])                      # over the deck: on the deck
        self.assertEqual(bots._drop_pos(990001), (100.0, 200.0, 50.0))
        self.moving(movers_hook=lambda: [(0.0, 200.0, 0.0, 180.0, 0.0, 100.0)])    # a box's top (a bar, a press)
        self.assertEqual(bots._drop_pos(990001), (100.0, 180.0, 50.0))

    def test_a_bot_on_a_lift_keeps_its_gun_there(self):
        self.moving(movers_hook=None)
        bots._STATE["bots"][990001]["elev"] = {"y": 300.0}
        self.assertEqual(bots._drop_pos(990001), (100.0, 300.0, 50.0))

    def test_no_floor_keeps_position(self):
        bots._STATE["drop_floor_snap"] = True
        bots._STATE["sight3d"] = _Grid(None)
        self.assertEqual(bots._drop_pos(990001), (100.0, 300.0, 50.0))

    def test_close_to_floor_kept(self):
        bots._STATE["drop_floor_snap"] = True
        bots._STATE["sight3d"] = _Grid(270.0)
        self.assertEqual(bots._drop_pos(990001), (100.0, 300.0, 50.0))

    def test_setting_read(self):
        before = dict(bots._STATE)
        extras = dict(bots.EXTRAS)
        try:
            bots.set_extras({"drop_floor_snap": True})
            self.assertTrue(bots._STATE["drop_floor_snap"])
            bots.set_extras({})
            self.assertFalse(bots._STATE["drop_floor_snap"])
        finally:
            for k in list(bots._STATE):
                if k not in before:
                    del bots._STATE[k]
            bots._STATE.update(before)
            bots.EXTRAS.clear()
            bots.EXTRAS.update(extras)


if __name__ == "__main__":
    unittest.main()
