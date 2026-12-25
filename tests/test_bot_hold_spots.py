# SPDX-License-Identifier: AGPL-3.0-only
"""Bots hold angles where official players did (Nov 26, a report:
official TDM players stood on a spot ~17 % of the time, our bots hardly ever). bots._try_hold_spot stops a bot on
a quiet route at a spot from map_holds.json, facing that spot's way; _holding_spot keeps it facing there and lets
a shot from out of sight end it."""
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

KEYS = ("bot_hold_spots", "hold_spots")


class Always(random.Random):
    def random(self):
        return 0.0


class Never(random.Random):
    def random(self):
        return 0.99


class HoldSpots(unittest.TestCase):
    def setUp(self):
        saved_bots = dict(bots._STATE["bots"])
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in KEYS}

        def restore():
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_bots)
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        saved_nav = dict(bots._NAV)
        self.addCleanup(lambda: bots.set_nav(saved_nav or None))
        bots.set_nav(None)                       # no path points: no anchors (HoldAnchors sets its own)
        bots._STATE["bots"].clear()
        bots._STATE["bot_hold_spots"] = True
        bots.set_hold_spots([[1000, 0, 1000, 90.0, 12, 6.0]])
        self.now = 1000.0

    def bot(self, ent, pos, **kw):
        b = {"team": 0, "hp": 100, "pos": list(pos), "path": [5, 6]}
        b.update(kw)
        bots._STATE["bots"][ent] = b
        return b

    def test_no_watching_with_only_fists_or_a_knife(self):
        """"bot_melee_no_watch": no hold spot and no lookout for a bot that has nothing to shoot with."""
        self.addCleanup(bots._STATE.pop, "melee_no_watch", None)
        for on, melee, stops in ((False, True, True), (True, False, True), (True, True, False)):
            bots._STATE["melee_no_watch"] = on
            b = self.bot(1, (1080.0, 20.0, 1000.0), melee_only=melee)
            self.assertIs(bots._try_hold_spot(b, self.now, Always()), stops)
        self.assertEqual((bots._lookout_goal(b, Always(), 7), bots._hold_goal(b, Always(), 7)), (7, 7))
        self.assertNotIn("lookout", b)

    def test_stops_on_a_spot_facing_its_way(self):
        b = self.bot(1, (1080.0, 20.0, 1000.0))
        self.assertTrue(bots._try_hold_spot(b, self.now, Always()))
        self.assertEqual(b["hold_yaw"], bots._face_u16(90.0))
        held = b["hold_until"] - self.now
        self.assertTrue(bots.HOLD_SPOT_SECONDS[0] <= held <= bots.HOLD_SPOT_SECONDS[1])
        self.assertGreater(b["hold_spot_next"], b["hold_until"])
        b["yaw"] = 0
        bots._holding_spot(b, self.now + 1.0)
        self.assertEqual(b["yaw"], bots._face_u16(90.0))

    def test_not_too_far_or_another_floor(self):
        self.assertFalse(bots._try_hold_spot(self.bot(1, (1300.0, 0.0, 1000.0)), self.now, Always()))
        self.assertFalse(bots._try_hold_spot(self.bot(2, (1000.0, 400.0, 1000.0)), self.now, Always()))

    def test_only_on_a_quiet_route(self):
        for kw in ({"target": 9}, {"push": True}, {"climb": True}, {"focus": [0, 0, 0]}, {"flag_run": True},
                   {"seen_t": self.now - 1.0}, {"threat": (9, self.now - 1.0)}, {"hold_spot_next": self.now + 5}):
            b = self.bot(1, (1000.0, 0.0, 1000.0), **kw)
            self.assertFalse(bots._try_hold_spot(b, self.now, Always()), kw)

    def test_off_by_default_and_without_data(self):
        b = self.bot(1, (1000.0, 0.0, 1000.0))
        bots._STATE["bot_hold_spots"] = False
        self.assertFalse(bots._try_hold_spot(b, self.now, Always()))
        bots._STATE["bot_hold_spots"] = True
        bots.set_hold_spots(None)
        self.assertFalse(bots._try_hold_spot(b, self.now, Always()))

    def test_a_miss_still_waits_before_the_next_try(self):
        b = self.bot(1, (1000.0, 0.0, 1000.0))
        self.assertFalse(bots._try_hold_spot(b, self.now, Never()))
        self.assertNotIn("hold_until", b)
        self.assertGreater(b["hold_spot_next"], self.now + bots.HOLD_SPOT_COOLDOWN[0] - 0.01)

    def test_one_teammate_per_spot(self):
        mate = self.bot(1, (1000.0, 0.0, 1000.0))
        self.assertTrue(bots._try_hold_spot(mate, self.now, Always()))
        me = self.bot(2, (1050.0, 0.0, 1050.0))
        self.assertFalse(bots._try_hold_spot(me, self.now, Always()))
        enemy = self.bot(3, (1050.0, 0.0, 1050.0), team=1)
        self.assertTrue(bots._try_hold_spot(enemy, self.now, Always()))

    def test_shot_from_out_of_sight_ends_it(self):
        b = self.bot(1, (1000.0, 0.0, 1000.0))
        self.assertTrue(bots._try_hold_spot(b, self.now, Always()))
        b["threat"] = (9, self.now + 2.0)
        bots._holding_spot(b, self.now + 2.1)
        self.assertNotIn("hold_yaw", b)
        self.assertLessEqual(b["hold_until"], self.now + 2.1)

    def test_an_older_threat_doesnt_end_it(self):
        b = self.bot(1, (1000.0, 0.0, 1000.0), threat=(9, self.now - 10.0))
        self.assertTrue(bots._try_hold_spot(b, self.now, Always()))
        bots._holding_spot(b, self.now + 1.0)
        self.assertIn("hold_yaw", b)

    def test_the_hold_ends_on_time(self):
        b = self.bot(1, (1000.0, 0.0, 1000.0))
        self.assertTrue(bots._try_hold_spot(b, self.now, Always()))
        bots._holding_spot(b, b["hold_until"] + 0.1)
        self.assertNotIn("hold_yaw", b)

    def test_the_data_file(self):
        path = os.path.join(os.path.dirname(bots.__file__), "map_holds.json")
        maps = json.load(open(path))["maps"]
        for name in ("mart", "airport", "rust", "titan", "hide"):
            self.assertIn(name, maps)
            for r in maps[name]:
                self.assertEqual(len(r), 6)
                self.assertTrue(-180.0 <= r[3] <= 180.0)
                self.assertGreaterEqual(r[4], 3)
                self.assertTrue(3.0 <= r[5] <= 30.0)


class HoldAnchors(unittest.TestCase):
    """Dec 6: spots 1.5-3 m off the path points were never held (bots walk point to point), and spots off the
    usual routes only when a route passed them. A spot's anchor (its nearest path point within 3 m at its height)
    counts as the spot; a share of the wandering routes heads for an anchor and holds it on arrival."""

    bot = HoldSpots.bot

    def setUp(self):
        HoldSpots.setUp(self)
        saved_nav = dict(bots._NAV)
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in ("bot_hold_anchors", "bot_hold_goals")}

        def restore():
            bots.set_nav(saved_nav or None)
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        bots._STATE["bot_hold_anchors"] = True
        bots._STATE["bot_hold_goals"] = True
        # node 0: 2.2 m from the spot (its anchor); node 1: another floor; node 2: far away
        bots.set_nav({"nodes": [[1220.0, 0.0, 1000.0], [1000.0, 400.0, 1000.0], [5000.0, 0.0, 5000.0]],
                      "edges": [[2], [], [0]]})

    def test_the_anchor_counts_as_the_spot(self):
        b = self.bot(1, (1230.0, 10.0, 1010.0))             # at node 0, 2.3 m from the spot
        self.assertTrue(bots._try_hold_spot(b, self.now, Always()))
        self.assertEqual(b["hold_yaw"], bots._face_u16(90.0))

    def test_not_off_the_anchor_or_with_the_setting_off(self):
        self.assertFalse(bots._try_hold_spot(self.bot(1, (1400.0, 0.0, 1000.0)), self.now, Always()))
        bots._STATE["bot_hold_anchors"] = False
        self.assertFalse(bots._try_hold_spot(self.bot(2, (1220.0, 0.0, 1000.0)), self.now, Always()))

    def test_no_anchor_further_than_3_m_or_on_another_floor(self):
        bots.set_nav({"nodes": [[1350.0, 0.0, 1000.0], [1000.0, 400.0, 1000.0]], "edges": [[], []]})
        self.assertEqual(bots._hold_anchors()[1], [])

    def test_a_wandering_route_goes_to_a_spot_and_holds_it(self):
        b = self.bot(1, (5000.0, 0.0, 5000.0))
        self.assertEqual(bots._hold_goal(b, Always(), 2), 0)
        self.assertEqual(b["hold_goal"], 0)
        b["pos"] = [1220.0, 0.0, 1000.0]
        b["path"] = []
        b["hold_spot_next"] = self.now + 20.0                # a pass a while ago: the trip still holds it
        self.assertTrue(bots._hold_goal_arrived(b, 0, self.now, Never()))     # no coin toss
        self.assertIn("hold_yaw", b)
        self.assertNotIn("hold_goal", b)

    def test_arriving_elsewhere_or_not_sent_does_nothing(self):
        b = self.bot(1, (5000.0, 0.0, 5000.0), hold_goal=0)
        self.assertFalse(bots._hold_goal_arrived(b, 2, self.now, Always()))
        self.assertNotIn("hold_goal", b)
        self.assertFalse(bots._hold_goal_arrived(b, 0, self.now, Always()))

    def test_share_setting_and_mates(self):
        b = self.bot(1, (5000.0, 0.0, 5000.0))
        self.assertEqual(bots._hold_goal(b, Never(), 2), 2)                   # outside the share
        bots._STATE["bot_hold_goals"] = False
        self.assertEqual(bots._hold_goal(b, Always(), 2), 2)
        bots._STATE["bot_hold_goals"] = True
        self.bot(2, (1220.0, 0.0, 1000.0), hold_goal=0)                       # a teammate heads there
        self.assertEqual(bots._hold_goal(b, Always(), 2), 2)
        enemy = self.bot(3, (5000.0, 0.0, 5000.0), team=1)
        self.assertEqual(bots._hold_goal(enemy, Always(), 2), 0)

    def test_real_maps_gain_anchors(self):
        path = os.path.join(os.path.dirname(bots.__file__), "map_nav.json")
        navs = json.load(open(path))
        navs = navs.get("maps", navs)
        holds = json.load(open(os.path.join(os.path.dirname(bots.__file__), "map_holds.json")))["maps"]
        for name in ("ironwork", "outpost", "gas_station"):
            bots.set_nav(navs[name])
            bots.set_hold_spots(holds[name])
            pairs = bots._hold_anchors()[1]
            self.assertGreaterEqual(len(pairs), 0.75 * len(holds[name]), name)


if __name__ == "__main__":
    unittest.main()
