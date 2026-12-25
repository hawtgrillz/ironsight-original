# SPDX-License-Identifier: AGPL-3.0-only
"""Bots on ladders (a player)."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

# foot of a 4 m ladder at x 50, its top 30 cm further on
LADDER = {"nodes": [[0, 0, 0], [50, 0, 0], [80, 400, 0], [400, 400, 0]],
          "edges": [[1], [0, 2], [1, 3], [2]]}


class Ladders(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._NAV), {k: bots._STATE.get(k) for k in
                                        ("finished", "live_at", "paused", "sight3d", "danger_hook", "ladders",
                                         "ladder_cols", "ladder_snap")})
        bots.set_nav(LADDER)
        bots._STATE.update(finished=False, live_at=0.0, paused=False, sight3d=None, danger_hook=None, ladders=True,
                           ladder_snap=True,
                           ladder_cols=[[80, 0, 20, 380, 50]])       # an official ladder (map_ladders.json)

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved[0])
        bots._STATE.update(self.saved[1])

    def bot(self):
        return {"pos": [50.0, 0.0, 0.0], "path": [2, 3], "last": 0.0, "yaw": 0, "moving": True}

    def test_climbs_at_the_official_speed(self):
        b = self.bot()
        bots._advance(b, 0.5)                       # 30 cm from the rungs: walks on first
        self.assertTrue(b["climb"])
        self.assertEqual(b["pos"], [80.0, 0.0, 0.0])
        self.assertIsNone(b["vault_code"])
        bots._advance(b, 1.0)                       # then 0.5 s up
        self.assertAlmostEqual(b["pos"][1], bots.LADDER_SPEED * 0.5, delta=1.0)
        self.assertEqual(b["vault_code"], bots.LADDER_CODE)
        t = 1.0
        while b["climb"] and t < 10:
            t += 0.5
            bots._advance(b, t)
        self.assertEqual(b["pos"], [80.0, 400, 0.0])  # at the top, off the ladder
        self.assertIsNone(b["vault_code"])
        self.assertAlmostEqual(t, 0.5 + 400.0 / bots.LADDER_SPEED, delta=0.6)
        bots._advance(b, t + 0.5)
        self.assertEqual(b["path"], [3])

    def test_off_the_ladder_its_gun_comes_back(self):
        # Nov 5, a player; official: 85 <slot> and f3 13 / 14 / 48 as a
        # climber steps off
        b = self.bot()
        t = 0.0
        while not b.get("ladder_off") and t < 10:
            t += 0.5
            bots._advance(b, t)
        self.assertTrue(b.get("ladder_off"))
        self.assertFalse(b["climb"])
        msgs = bots._gun_in_hand(0x2BC0, {"hold_slot": 0})
        self.assertIn(b"\x85" + bytes.fromhex("c02b0000") + b"\x00", [m[:6] for m in msgs])
        self.assertEqual([m[5] for m in msgs if m[0] == 0xF3], [0x12, 0x13, 0x14, 0x48])

    def test_walking_legs_unchanged(self):
        b = {"pos": [0.0, 0.0, 0.0], "path": [1], "last": 0.4, "yaw": 0, "moving": True}
        bots._advance(b, 0.5)
        self.assertFalse(b["climb"])
        self.assertEqual(b["pos"][1], 0.0)

    def test_a_steep_leg_without_a_ladder_is_left_alone(self):
        # e.g. Dam's lifts and ledges: no official ladder there
        bots._STATE["ladder_cols"] = [[2000, 2000, 0, 400, 50]]
        b = self.bot()
        bots._advance(b, 0.5)
        self.assertFalse(b.get("climb"))

    def test_climbs_on_the_ladder_not_beside_it(self):
        # Nov 7, a player; the
        # rungs where official players hung on them, 40 cm off the path.
        # Nov 11, players: it walks onto them first (it used
        # to climb in the air while sliding across) and walks off at the top
        # (it was put on its path point at once)
        bots._STATE["ladder_cols"] = [[90, 40, 20, 380, 50]]
        b = self.bot()
        bots._advance(b, 0.5)
        self.assertTrue(b["climb"])
        self.assertAlmostEqual(b["pos"][0], 90.0, delta=0.5)
        self.assertAlmostEqual(b["pos"][2], 40.0, delta=0.5)
        self.assertEqual(b["pos"][1], 0.0)               # on the rungs before it goes up
        t, ys = 0.5, []
        while b["climb"] and t < 10:
            t += 0.5
            bots._advance(b, t)
            ys.append(b["pos"][1])
            self.assertEqual((b["pos"][0], b["pos"][2]), (90.0, 40.0))
        self.assertEqual(ys[-1], 400)
        self.assertEqual(b["pos"], [90.0, 400, 40.0])    # at the top of the ladder
        self.assertNotIn("climb_col", b)
        bots._advance(b, t + 0.1)
        self.assertEqual(b["pos"][1], 400)                # walks off along the floor up there
        self.assertLess(abs(b["pos"][0] - 90), 40)        # not put on its path point at once
        bots._advance(b, t + 0.6)
        self.assertEqual(b["path"], [3])                  # past its path point, on its way

    def test_a_ladder_in_several_legs_is_one_climb(self):
        # the path points up a tall ladder sit up to 1 m off it: the bot
        # stays on the rungs from one leg to the next
        bots.set_nav({"nodes": [[0, 0, 0], [50, 0, 0], [60, 200, 50], [100, 400, -20], [400, 400, 0]],
                      "edges": [[1], [0, 2], [1, 3], [2, 4], [3]]})
        bots._STATE["ladder_cols"] = [[80, 0, 20, 380, 50]]
        b = {"pos": [50.0, 0.0, 0.0], "path": [2, 3, 4], "last": 0.0, "yaw": 0, "moving": True}
        t = 0.0
        while t < 6 and (b.get("climb") or t == 0.0):
            t += 0.25
            bots._advance(b, t)
            if b.get("climb") and 0 < b["pos"][1] < 400:
                self.assertEqual((b["pos"][0], b["pos"][2]), (80.0, 0.0))
        self.assertEqual(b["pos"][1], 400)

    def test_a_new_route_half_way_up_finishes_the_climb(self):
        b = self.bot()
        bots._advance(b, 0.5)
        bots._advance(b, 1.0)
        self.assertTrue(b["climb"])
        b["path"] = [0]                              # e.g. a fight route from the foot
        bots._advance(b, 1.5)
        self.assertTrue(b["climb"])
        self.assertGreater(b["pos"][1], bots.LADDER_SPEED * 0.5)
        self.assertEqual(b["path"][:2], [2, 0])

    def test_snap_setting_off(self):
        bots._STATE["ladder_cols"] = [[90, 40, 20, 380, 50]]
        bots._STATE["ladder_snap"] = False
        b = self.bot()
        bots._advance(b, 0.5)
        self.assertTrue(b["climb"])
        self.assertEqual(b["pos"][2], 0.0)               # the old way: on the line between the points

    def test_map_data(self):
        from sightline_dev import login_flow
        cols = login_flow._load_json_cached(login_flow.LADDERS_PATH, {}).get("maps", {})
        self.assertGreaterEqual(len(cols.get("1009", [])), 8)                # Dam: one column a ladder
        for c in cols["1009"]:
            self.assertLessEqual(c[2], c[3])
        # Nov 11: no junk columns from misread states (x 0, y 512..8704)
        for mid, rows in cols.items():
            for c in rows:
                self.assertTrue(0 <= c[3] - c[2] < 1500 and abs(c[0]) < 20000 and abs(c[1]) < 20000, (mid, c))
                self.assertFalse(c[0] == 0 and c[3] in (8704, 9728), (mid, c))
        # the mean of the climbers' places, not an 80 cm cell's corner
        self.assertTrue(any(c[0] % 80 or c[1] % 80 for c in cols["1009"]))

    def test_setting_off(self):
        bots._STATE["ladders"] = False
        b = self.bot()
        bots._advance(b, 0.5)
        bots._advance(b, 1.0)
        self.assertFalse(b.get("climb"))


# A short ladder whose top point is 60 cm across from the rungs, over the
# floor below (Dam's control rooms, Broadcast): the floor check on the walk off
# found the lower floor (Nov 16, a player's report: a bot bobbing at the top, 50-70 s on one ladder in the
# bot samples).
SHORT = {"nodes": [[-200, 0, 0], [50, 0, 0], [110, 176, 0], [400, 176, 0]],
         "edges": [[1], [0, 2], [1, 3], [2]]}


class LadderTop(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._NAV), {k: bots._STATE.get(k) for k in
                                        ("finished", "live_at", "paused", "sight3d", "danger_hook", "ladders",
                                         "ladder_cols", "ladder_snap", "ladder_top_finish")})
        bots.set_nav(SHORT)
        bots._STATE.update(finished=False, live_at=0.0, paused=False, sight3d=None, danger_hook=None, ladders=True,
                           ladder_snap=True, ladder_cols=[[50, 0, 0, 170, 50]])

        def grounded(x, y, z, from_y=None, to_y=None):
            # the lower floor under the ladder side (x < 100), the upper one past it
            return from_y if from_y is not None and x < 100 and from_y < 100 else y
        p = mock.patch.object(bots, "_grounded", grounded)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved[0])
        bots._STATE.update(self.saved[1])

    def climb(self, secs=8.0):
        b = {"pos": [50.0, 0.0, 0.0], "path": [2, 3], "last": 0.0, "yaw": 0, "moving": True}
        t, ys = 0.0, []
        while t < secs and b["path"]:
            t += 0.05
            bots._advance(b, t)
            ys.append(b["pos"][1])
        return b, ys

    def test_off_the_top_and_on(self):
        b, ys = self.climb()
        self.assertEqual(b["path"], [])                       # walked on along the top floor
        self.assertEqual(b["pos"], [400, 176, 0])
        self.assertTrue(all(b2 >= a - 1e-6 for a, b2 in zip(ys, ys[1:])))   # never back down

    def test_setting_off_bobs_as_before(self):
        bots._STATE["ladder_top_finish"] = False
        b, ys = self.climb()
        self.assertEqual(b["path"], [2, 3])                   # still on the ladder
        self.assertTrue(any(b2 < a - 100 for a, b2 in zip(ys, ys[1:])))     # dropped back to the foot


# Two floors joined by a ladder (foot at x 50, top at x 80), each floor a row
# of nodes; the enemy stands on the lower floor (Nov 9, a player's clip: bots
# fighting by a ladder went up and down it again and again).
TWO_FLOORS = {"nodes": [[0, 0, 0], [50, 0, 0], [80, 400, 0], [400, 400, 0], [-300, 0, 0], [700, 400, 0],
                        [-600, 0, 0]],
              "edges": [[1, 4], [0, 2], [1, 3], [2, 5], [0, 6], [3], [4]]}


class LadderQueue(Ladders):
    """One bot at a time up a ladder (Nov 15, a player's clip, Dam: three bots
    up one ladder at once, inside each other): a bot at the foot waits while
    another is less than LADDER_SPACING above it, at most LADDER_WAIT_MAX."""

    def setUp(self):
        super().setUp()
        saved = {k: bots._STATE.get(k) for k in ("bots", "ladder_one_at_a_time")}
        self.addCleanup(bots._STATE.update, saved)
        self.a, self.b = self.bot(), self.bot()
        self.a["id"], self.a["hp"], self.b["id"], self.b["hp"] = 1, 100, 2, 100
        bots._STATE["bots"] = {101: self.a, 102: self.b}
        bots._STATE["ladder_one_at_a_time"] = True

    def run_both(self, until, t=0.0, dt=0.25):
        trail = []
        while t < until:
            t += dt
            bots._advance(self.a, t)
            bots._advance(self.b, t)
            trail.append((t, self.a["pos"][1], self.b["pos"][1]))
        return trail

    def test_the_second_waits_until_the_first_is_well_up(self):
        top_a = top_b = 0.0
        t = 0.0
        while t < 8.0 and not (top_a >= 399 and top_b >= 399):
            t += 0.25
            bots._advance(self.a, t)
            bots._advance(self.b, t)
            ya, yb = self.a["pos"][1], self.b["pos"][1]
            if top_a < 399 and top_b < 399 and ya > 1.0 and yb > 1.0:     # both on their first climb
                self.assertGreaterEqual(abs(ya - yb), bots.LADDER_SPACING - bots.LADDER_SPEED * 0.5, (t, ya, yb))
            top_a, top_b = max(top_a, ya), max(top_b, yb)
        self.assertEqual((top_a >= 399, top_b >= 399), (True, True))      # both got up

    def test_never_stuck_for_long(self):
        self.a["hp"] = 100
        self.a["climb"], self.a["climb_col"] = True, bots._STATE["ladder_cols"][0]
        self.a["path"] = []                                # a hangs on the ladder at the foot, going nowhere
        t = 0.0
        while t < bots.LADDER_WAIT_MAX + 1.0:
            t += 0.25
            bots._advance(self.b, t)
        self.assertGreater(self.b["pos"][1], 0.0)          # b went up anyway after LADDER_WAIT_MAX

    def test_setting_off_both_at_once(self):
        bots._STATE["ladder_one_at_a_time"] = False
        trail = self.run_both(2.0)
        self.assertTrue(any(ya > 1.0 and yb > 1.0 and abs(ya - yb) < 50 for _t, ya, yb in trail))


class FightMoves(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._NAV), {k: bots._STATE.get(k) for k in
                                        ("ladder_cols", "fight_same_floor", "objective")})
        bots.set_nav(TWO_FLOORS)
        bots._STATE.update(ladder_cols=[[80, 0, 20, 380, 50]], fight_same_floor=True, objective=None)

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.saved[0])
        bots._STATE.update(self.saved[1])

    def test_a_bot_at_the_top_fights_on_the_top_floor(self):
        bot = {"pos": [400.0, 400.0, 0.0]}
        for _ in range(40):
            route = bots._fight_route(bot, [-100.0, 0.0, 0.0])
            self.assertFalse(bots._route_climbs(bot["pos"], route, TWO_FLOORS["nodes"]), route)
            self.assertTrue(all(TWO_FLOORS["nodes"][i][1] == 400 for i in route), route)

    def test_a_bot_at_the_foot_doesnt_climb_to_fight(self):
        bot = {"pos": [0.0, 0.0, 0.0]}
        for _ in range(40):
            route = bots._fight_route(bot, [600.0, 400.0, 0.0])
            self.assertTrue(all(TWO_FLOORS["nodes"][i][1] == 0 for i in route), route)

    def test_route_climbs(self):
        n = TWO_FLOORS["nodes"]
        self.assertTrue(bots._route_climbs([0.0, 0.0, 0.0], [1, 2, 3], n))       # up
        self.assertTrue(bots._route_climbs([400.0, 400.0, 0.0], [2, 1, 0], n))   # and down
        self.assertFalse(bots._route_climbs([0.0, 0.0, 0.0], [4, 6], n))

    def test_setting_off_keeps_the_old_moves(self):
        bots._STATE["fight_same_floor"] = False
        bot = {"pos": [400.0, 400.0, 0.0]}
        floors = {TWO_FLOORS["nodes"][r[-1]][1] for r in
                  (bots._fight_route(bot, [-100.0, 0.0, 0.0]) for _ in range(80)) if r}
        self.assertIn(0, floors)                    # it went down the ladder at times


if __name__ == "__main__":
    unittest.main()
