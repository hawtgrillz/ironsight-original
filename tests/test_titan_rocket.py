# SPDX-License-Identifier: AGPL-3.0-only
"""Titan's rocket and its launch tower stop bots' sight and bullets (a player)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards  # noqa: E402

X, Z = -990.0, -375.0                       # where the stages are stacked in the tower, 38 s into a run
TITAN = 1001


def line(y, off=0.0, along="x"):
    """A flat line of sight over 8 m past the stack at height y, `off` cm beside it."""
    if along == "x":
        return (X - 400.0, y, Z + off), (X + 400.0, y, Z + off)
    return (X + off, y, Z - 400.0), (X + off, y, Z + 400.0)


class Rocket(unittest.TestCase):
    def setUp(self):
        self.was = {k: hazards._S.get(k) for k in ("crane", "map")}
        self.cache = dict(hazards._rocket_cache)
        hazards._rocket_cache.clear()
        hazards._S.update(map=TITAN, crane={"t": 1000.0, "dir": 0})

    def tearDown(self):
        hazards._S.update(self.was)
        hazards._rocket_cache.clear()
        hazards._rocket_cache.update(self.cache)

    def clear(self, since, a, b):
        return all(p.clear(a, b) for p in hazards.rocket_walls(TITAN, 1000.0 + since))

    def test_every_part_has_its_grid(self):
        self.assertEqual(set(hazards.ROCKET["parts"]), {"axis", "lift", "stage_1", "stage_2", "stage_3", "tower"})
        self.assertEqual(len(hazards.rocket_parts(0.0)), 6)

    def test_the_stacked_rocket_stops_a_bullet(self):
        for y in (400.0, 800.0, 1400.0):
            for along in ("x", "z"):
                self.assertFalse(self.clear(38.0, *line(y, 0.0, along)), (y, along))

    def test_the_same_line_is_free_before_and_after(self):
        a, b = line(800.0, -60.0)                    # past the tower's pillar, through the stages' edge
        stages = lambda since: [p for p in hazards.rocket_parts(since)[2:5]]
        self.assertFalse(all(p.clear(a, b) for p in stages(38.0)))
        self.assertTrue(all(p.clear(a, b) for p in stages(0.0)))         # down in the pit

    def test_a_line_beside_it_is_free(self):
        self.assertTrue(self.clear(38.0, *line(800.0, 2500.0)))

    def test_once_launched_the_stages_are_gone(self):
        self.assertEqual(len(hazards.rocket_parts(30.0)), 6)
        self.assertEqual(len(hazards.rocket_parts(65.0)), 3)             # the axis, the lift and the tower stay

    def test_before_the_first_run_it_stands_as_placed(self):
        hazards._S["crane"] = None
        parts = hazards.rocket_walls(TITAN, 5000.0)
        self.assertEqual([(p.x, p.y, p.z) for p in parts], [(p.x, p.y, p.z) for p in hazards.rocket_parts(0.0)])

    def test_no_run_heard_for_long_no_walls(self):
        self.assertEqual(hazards.rocket_walls(TITAN, 1000.0 + 200.0), [])

    def test_other_maps_have_none(self):
        self.assertEqual(hazards.rocket_walls(1009, 1005.0), [])

    def test_only_with_the_setting(self):
        off = hazards.blockers(TITAN, 1020.0)
        on = hazards.blockers(TITAN, 1020.0, rocket_walls_on=True)
        self.assertEqual(len(on) - len(off), 6)
        self.assertFalse(any(isinstance(w, hazards.TurnedGrid) for w in off))

    def test_the_turn_between_two_frames(self):
        rows = [[0, 90.0, 0.0, 0.0, 0.0], [10, -30.0, 100.0, 50.0, 0.0]]
        self.assertEqual(hazards._rocket_at(rows, 5.0), (30.0, 50.0, 25.0, 0.0))
        self.assertEqual(hazards._rocket_at(rows, 99.0), (-30.0, 100.0, 50.0, 0.0))


if __name__ == "__main__":
    unittest.main()
