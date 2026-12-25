# SPDX-License-Identifier: AGPL-3.0-only
"""A bot that has reached Secure Point's zone stays in it (match setting "bot_point_hold", bots._point_hold)."""
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, scp  # noqa: E402

ZONE = {"pos": [1000.0, 100.0, 500.0], "yaw": 30.0, "half": [390.0, 225.0, 390.0]}


class Flat:
    """An empty map with a floor at 0."""

    def floor_below(self, x, y, z, depth=0.0):
        return 0.0

    def clear(self, *a, **k):
        return True


class PointHold(unittest.TestCase):
    def setUp(self):
        keys = ("point_hold", "objective", "sight3d", "ladders", "bot_elevators", "finished", "paused", "live_at")
        saved = {k: bots._STATE.get(k) for k in keys}
        saved_bots, saved_nav, saved_scp = dict(bots._STATE["bots"]), dict(bots._NAV), dict(scp.S)

        def back():
            bots._STATE.update(saved)
            for d, was in ((bots._STATE["bots"], saved_bots), (bots._NAV, saved_nav), (scp.S, saved_scp)):
                d.clear()
                d.update(was)
        self.addCleanup(back)
        bots._STATE["bots"].clear()
        bots._NAV.clear()
        bots._NAV.update(nodes=[[1000.0, 0.0, 500.0], [4000.0, 0.0, 500.0]], edges=[[1], [0]])
        bots._STATE.update(point_hold=3, objective=list(ZONE["pos"]), sight3d=Flat(), finished=False, paused=False,
                           live_at=0.0, bot_elevators=False)
        scp.S.update(map="9001", site="a", phase="live")
        for p in (mock.patch.dict(scp.SCP_MAPS, {"9001": {"zones": {"a": ZONE}}}),
                  mock.patch.object(bots, "is_live", lambda: True), mock.patch.object(bots, "_danger_fn", lambda: None)):
            p.start()
            self.addCleanup(p.stop)
        random.seed(4)

    def bot(self, ent, pos=(1000.0, 0.0, 500.0), team=0, **more):
        b = {"id": ent, "team": team, "hp": 100, "pos": list(pos), "path": [1], "yaw": 0, "last": 100.0, **more}
        bots._STATE["bots"][ent] = b
        return b

    def walk(self, b, seconds, now=100.0):
        spots = set()
        for i in range(int(seconds * 10)):
            bots._advance(b, now + 0.1 * (i + 1))
            if not b["moving"]:
                spots.add((round(b["pos"][0]), round(b["pos"][2])))
            self.assertTrue(scp._inside("a", b["pos"]), b["pos"])
        return spots

    def test_it_stays_and_moves_about_inside(self):
        b = self.bot(1)
        spots = self.walk(b, 60)
        self.assertGreater(len(spots), 4)
        self.assertEqual(b["path"], [])

    def test_it_fights_from_inside(self):
        b = self.bot(1, target=9, push=True, aim_yaw=1234)
        self.assertGreater(len(self.walk(b, 30)), 6)

    def test_not_chasing_what_it_lost_sight_of(self):
        self.walk(self.bot(1, last_seen=([4000.0, 0.0, 500.0], 99.9)), 5)

    def test_off_it_goes_on_as_before(self):
        bots._STATE["point_hold"] = 0
        b = self.bot(1)
        for i in range(60):
            bots._advance(b, 100.1 + 0.1 * i)
            if b["pos"][0] > 1600:
                break
        self.assertGreater(b["pos"][0], 1600)
        self.assertNotIn("on_point", b)

    def test_as_many_a_team_as_set(self):
        bots._STATE["point_hold"] = 1
        a, b, other = self.bot(1), self.bot(2), self.bot(3, team=1)
        self.assertTrue(bots._point_hold(a, 100.0, 0.1, random))
        self.assertFalse(bots._point_hold(b, 100.0, 0.1, random))
        self.assertEqual(b["path"], [1])
        self.assertTrue(bots._point_hold(other, 100.0, 0.1, random))
        a["hp"] = 0
        self.assertTrue(bots._point_hold(b, 100.1, 0.1, random))

    def test_the_zone_closed_or_a_drone_over_it(self):
        b = self.bot(1)
        self.assertTrue(bots._point_hold(b, 100.0, 0.1, random))
        b["cover_until"] = 105.0
        self.assertFalse(bots._point_hold(b, 100.1, 0.1, random))
        b["cover_until"] = 0.0
        self.assertTrue(bots._point_hold(b, 100.2, 0.1, random))
        scp.S["phase"] = "between"
        self.assertFalse(bots._point_hold(b, 100.3, 0.1, random))
        self.assertNotIn("on_point", b)

    def test_outside_or_with_a_job_of_its_own(self):
        self.assertFalse(bots._point_hold(self.bot(1, pos=(2000.0, 0.0, 500.0)), 100.0, 0.1, random))
        self.assertFalse(bots._point_hold(self.bot(2, focus=[0, 0, 0]), 100.0, 0.1, random))
        self.assertFalse(bots._point_hold(self.bot(3, npc=True), 100.0, 0.1, random))

    def test_no_3d_grid_it_stands(self):
        bots._STATE["sight3d"] = None
        self.assertEqual(len(self.walk(self.bot(1), 10)), 1)


class Setting(unittest.TestCase):
    def test_how_many(self):
        for value, count in ((False, 0), (None, 0), ("yes", 0), (True, bots.POINT_HOLD_MAX), (2, 2), (-1, 0), (50, 6)):
            self.assertEqual(bots.point_hold_count(value), count, value)


if __name__ == "__main__":
    unittest.main()
