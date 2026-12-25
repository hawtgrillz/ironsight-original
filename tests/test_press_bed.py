# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 17 (a player, Team Sniper on Ironwork): with the press up, bots
in the bed under it floated at the plate's height. Every bot in the bed now
follows the press, not only those by its path points."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import hazards as hz  # noqa: E402


def press(up: bool) -> bytes:
    name = b"run_ani_press_anima1"
    return b"\x98" + bytes([len(name)]) + name + bytes(21) + bytes([0 if up else 1]) + bytes(20)


class PressBed(unittest.TestCase):
    def setUp(self):
        hz.reset(1008)
        self.addCleanup(hz.reset, None)

    def test_up_takes_plate_height_bots_down_to_the_bed(self):
        hz.on_sent(1008, [press(True)], 100.0, switches_only=True)
        self.assertEqual(hz.press_floor_at(1008, (-1252, 321, 0), 101.0), None)     # still moving
        # 2.5 m from the nearest point (the old rule moved bots within 1.5 m only)
        self.assertEqual(hz.press_floor_at(1008, (-940, 321, -200), 111.0), 171.0)
        self.assertEqual(hz.press_floor_at(1008, (515, 318, -10), 111.0), 240.0)    # by its higher end
        self.assertEqual(hz.press_floor_at(1008, (-940, 171, -200), 111.0), None)   # on the bed already
        self.assertEqual(hz.press_floor_at(1008, (-940, 881, -200), 111.0), None)   # up on the bridge
        self.assertEqual(hz.press_floor_at(1008, (-245, 325, -530), 111.0), None)   # the walkway beside it
        self.assertEqual(hz.press_floor_at(1008, (-940, 321, 600), 111.0), None)    # elsewhere

    def test_down_lifts_bed_bots_onto_the_plate(self):
        hz.on_sent(1008, [press(True)], 100.0, switches_only=True)
        hz.on_sent(1008, [press(False)], 120.0, switches_only=True)
        self.assertEqual(hz.press_floor_at(1008, (-940, 171, -200), 125.0), None)   # moving
        self.assertEqual(hz.press_floor_at(1008, (-940, 171, -200), 131.0), 321.0)
        self.assertEqual(hz.press_floor_at(1008, (-940, 321, -200), 131.0), None)
        self.assertEqual(hz.press_floor_at(1008, (-940, -50, -200), 131.0), None)   # nowhere near

    def test_other_maps(self):
        self.assertIsNone(hz.press_floor_at(1001, (-940, 321, -200), 1.0))


class SyncMovesEveryBot(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._STATE)
        self.addCleanup(self.restore)

    def restore(self):
        bots._STATE.clear()
        bots._STATE.update(self.saved)

    def test_hook_applies_to_living_bots(self):
        bots._STATE["bots"] = {1: {"pos": [-940.0, 321.0, -200.0], "hp": 100},
                               2: {"pos": [-940.0, 321.0, -150.0], "hp": 0},
                               3: {"pos": [900.0, 321.0, 900.0], "hp": 100}}
        bots._STATE["bed_height_hook"] = lambda pos: 171.0 if pos[0] < 0 else None
        bots._STATE["nav_heights_hook"] = None
        bots._sync_nav_heights()
        self.assertEqual(bots._STATE["bots"][1]["pos"], [-940.0, 171.0, -200.0])
        self.assertEqual(bots._STATE["bots"][1]["seg_y"], 171.0)
        self.assertEqual(bots._STATE["bots"][2]["pos"][1], 321.0)                    # dead: left
        self.assertEqual(bots._STATE["bots"][3]["pos"][1], 321.0)


if __name__ == "__main__":
    unittest.main()
