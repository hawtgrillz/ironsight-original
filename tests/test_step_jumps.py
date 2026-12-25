# SPDX-License-Identifier: AGPL-3.0-only
"""Bots jump up onto boxes and ledges (Nov 5): where the floor under a bot steps up by more than a stair, it
shows the players' jump (0x10) then the landing (0x2C); stepping down off one,
the fall (0x2C). Stairs and ramps stay a run."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class Floor:
    """A fake 3D grid: the floor under x."""
    def __init__(self, fn):
        self.fn = fn

    def floor_below(self, x, y, z, depth):
        return self.fn(x)


BOX = Floor(lambda x: 80.0 if x >= 300 else 0.0)        # a box's side at x 300
STAIRS = Floor(lambda x: 80.0 * min(max(x, 0.0), 400.0) / 400.0)


class StepJumps(unittest.TestCase):
    KEYS = ("finished", "live_at", "paused", "sight3d", "danger_hook", "ladders", "ladder_cols",
            "step_jumps", "strafe_gaits", "vault_panes")

    def setUp(self):
        self.saved = (dict(bots._NAV), {k: bots._STATE.get(k) for k in self.KEYS})
        bots._STATE.update(finished=False, live_at=0.0, paused=False, danger_hook=None, ladders=False,
                           ladder_cols=[], step_jumps=True, strafe_gaits=False, vault_panes=[])

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved[0])
        bots._STATE.update(self.saved[1])

    def walk(self, nodes, grid, start):
        bots.set_nav({"nodes": nodes, "edges": [[1], [0, 2], [1]]})
        bots._STATE["sight3d"] = grid
        b = {"pos": list(start), "path": [1, 2], "last": 0.0, "yaw": 0, "moving": True}
        seen, t = [], 0.0
        while b["path"] and t < 5:
            t = round(t + 0.1, 3)
            bots._advance(b, t)
            seen.append((round(b["pos"][0]), round(b["pos"][1]), b.get("vault_code")))
        return seen

    def test_up_onto_a_box(self):
        seen = self.walk([[0, 0, 0], [400, 80, 0], [1200, 80, 0]], BOX, [0.0, 0.0, 0.0])
        codes = [c for _x, _y, c in seen]
        first = next(i for i, (x, _y, _c) in enumerate(seen) if x >= 300)
        self.assertTrue(all(c is None for c in codes[:first]))     # running up to it
        self.assertEqual(codes[first], bots.JUMP_CODE)              # the jump at its side
        self.assertEqual(seen[first][1], 80)                       # up on it
        self.assertIn(bots.FALL_CODE, codes[first + 1:])            # then the landing
        self.assertEqual(codes[-1], None)                          # then a run again

    def test_down_off_a_box(self):
        seen = self.walk([[400, 80, 0], [0, 0, 0], [-800, 0, 0]], BOX, [400.0, 80.0, 0.0])
        codes = [c for _x, _y, c in seen]
        self.assertIn(bots.FALL_CODE, codes)
        self.assertNotIn(bots.JUMP_CODE, codes)

    def test_stairs_stay_a_run(self):
        seen = self.walk([[0, 0, 0], [400, 80, 0], [1200, 80, 0]], STAIRS, [0.0, 0.0, 0.0])
        self.assertTrue(all(c is None for _x, _y, c in seen))

    def test_a_short_steep_leg_without_a_grid(self):
        # the edge in the leg's last bit: from beside the box up onto it
        seen = self.walk([[0, 0, 0], [40, 80, 0], [800, 80, 0]], None, [0.0, 0.0, 0.0])
        self.assertIn(bots.JUMP_CODE, [c for _x, _y, c in seen])

    def test_switch(self):
        bots._STATE["step_jumps"] = False
        seen = self.walk([[0, 0, 0], [400, 80, 0], [1200, 80, 0]], BOX, [0.0, 0.0, 0.0])
        self.assertTrue(all(c is None for _x, _y, c in seen))

    def test_setting(self):
        saved = bots._STATE.get("step_jumps")
        try:
            bots.set_extras({"step_jumps": False})
            self.assertFalse(bots._STATE["step_jumps"])
            bots.set_extras({})
            self.assertTrue(bots._STATE["step_jumps"])
        finally:
            bots._STATE["step_jumps"] = saved


if __name__ == "__main__":
    unittest.main()
