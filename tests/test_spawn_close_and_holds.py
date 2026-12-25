# SPDX-License-Identifier: AGPL-3.0-only
"""Respawns: 15 m from an enemy as seen on the map, and the furthest point when none is. Hold spots: none in a lift shaft."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class Respawns(unittest.TestCase):
    def setUp(self):
        self.foes = []
        for p in (mock.patch.object(bots, "_spawn_enemies", lambda team, me=None, now=None: list(self.foes)),
                  mock.patch.object(bots, "_occupied_spots", lambda me=None, now=None: list(self.taken)),
                  mock.patch.object(bots, "_spawn_seen", lambda p, e: False),
                  mock.patch.dict(bots._STATE, {"spawn_flat_distance": True, "spawn_best_when_close": True}),
                  mock.patch.dict(bots._RESERVED)):
            p.start()
            self.addCleanup(p.stop)
        self.taken = []

    def picks(self, pts, n=60):
        return {tuple(bots.pick_spawn(0, pts)) for _ in range(n)}

    def test_an_enemy_nine_metres_off_and_three_higher_is_close(self):
        self.foes = [[0, 300, 0]]
        near, far = (950, 0, 0), (1700, 0, 0)
        self.assertEqual(self.picks([near, far]), {far})
        bots._STATE["spawn_flat_distance"] = False
        self.assertEqual(self.picks([near, far]), {near, far})

    def test_the_furthest_when_none_is_safe(self):
        self.foes = [[0, 0, 0]]
        pts = [(1400, 0, 0), (344, 0, 0), (500, 0, 0)]
        self.assertEqual(self.picks(pts), {pts[0]})
        bots._STATE["spawn_best_when_close"] = False
        self.assertEqual(self.picks(pts), set(pts))

    def test_not_on_the_duel_maps(self):
        self.foes = [[0, 0, 0]]
        pts = [(1400, 0, 0), (344, 0, 0), (500, 0, 0)]
        for name, want in (("duel", set(pts)), ("airport_duel", set(pts)), ("airport", {pts[0]})):
            with mock.patch.dict(bots._STATE, {"map_name": name}):
                self.assertEqual(self.picks(pts), want, name)

    def test_the_other_half_s_shared_points_before_an_enemy_s_side(self):
        self.foes = [[0, 0, 0]]
        pool = {"re_a": [[400, 0, 0], [600, 0, 0]], "re_b": [[9000, 0, 0]], "team_b": [[9900, 0, 0]], "team_a": [[300, 0, 0]]}
        with mock.patch.dict(bots._STATE, {"spawn_flip": True, "flip_on": {}, "spawn_swap": False}):
            got = {tuple(bots.pick_respawn(1, pool)) for _ in range(40)}
        self.assertEqual(got, {(9000, 0, 0)})
        with mock.patch.dict(bots._STATE, {"spawn_flip": False}):       # Capture the Flag: never
            self.assertEqual(tuple(bots.pick_respawn(1, pool))[0], 600)

    def test_a_far_point_someone_stands_on_is_no_way_out(self):
        self.foes, self.taken = [[0, 0, 0]], [[5000, 0, 0]]
        pool = {"re_a": [[400, 0, 0], [5000, 0, 0]], "fb_a": [[4000, 0, 0]]}
        self.assertEqual(tuple(bots.pick_respawn(1, pool)), (4000, 0, 0))


class Holds(unittest.TestCase):
    def test_a_spot_over_a_shaft_goes(self):
        class Grid:
            def floor_below(self, x, y, z, reach):
                return 0.0 if x > 1000 else 338.0

        rows = [[1501, 688, 101, 0, 4, 4.7], [100, 340, 100, 0, 4, 5.0]]
        with mock.patch.dict(bots._STATE, {"hold_spots": None, "bot_hold_floor": True}):
            bots.set_hold_spots(rows)
            self.assertEqual(bots.drop_floating_holds(Grid()), 1)
            self.assertEqual([r[0] for v in bots._STATE["hold_spots"].values() for r in v], [100.0])
            bots.set_hold_spots(rows)
            bots._STATE["bot_hold_floor"] = False
            self.assertEqual(bots.drop_floating_holds(Grid()), 0)


class Desk:
    """A bomb-site desk of 1 x 1 m around the origin."""
    def inside(self, p):
        return abs(p[0]) < 50 and abs(p[2]) < 50

    def push_out(self, p, gap):
        return [50 + gap, p[1], p[2]]

    def clear(self, a, b, *_skip):
        return not any(self.inside([a[k] + (b[k] - a[k]) * t / 20 for k in range(3)]) for t in range(21))


class WallGrid:
    """Solid from x = 60 on, floor at 0."""
    def clear(self, a, b, *_skip):
        return max(a[0], b[0]) < 60

    def floor_below(self, *_a):
        return 0.0


class Desks(unittest.TestCase):
    def test_a_point_moves_off_the_desk_and_not_into_the_wall(self):
        near = [[-400, 0, 0]]
        with mock.patch.dict(bots._STATE, {"sight3d": WallGrid(), "nav_box_side": True}):
            x, _y, z = bots._beside_box([20, 0, 0], Desk(), [Desk()], near)
            self.assertLess(x, 25)
            self.assertFalse(Desk().inside((x, 0, z)))
            bots._STATE["nav_box_side"] = False
            self.assertEqual(bots._beside_box([20, 0, 0], Desk(), [Desk()], near), [70, 0, 0])
        with mock.patch.dict(bots._STATE, {"sight3d": None}):
            self.assertEqual(bots._beside_box([20, 0, 0], Desk(), [Desk()], near), [70, 0, 0])


if __name__ == "__main__":
    unittest.main()
