# SPDX-License-Identifier: AGPL-3.0-only
"""A player's Dec 16 Bug Hunting list: a pointman per team on Secure Point / Front Line zones (bot_zone_roles),
no beeline across the map to a target the paths can't reach (bombers), a trial visual gun for the bomber's blast, and
a Cyborg human's first-spawn drones in a new match."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ZONE = [0.0, 0.0, 0.0]


class ZoneRoles(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("zone_roles", "objective", "objectives", "zone_men")}
        saved_bots = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE.update(saved), bots._STATE["bots"].clear(),
                                 bots._STATE["bots"].update(saved_bots)))
        bots._STATE["bots"].clear()
        bots._STATE.update(zone_roles=True, objective=list(ZONE), objectives={}, zone_men=None)
        for ent, team, x in ((1, 0, 500), (2, 0, 900), (3, 1, 300), (4, 1, 2000)):
            bots._STATE["bots"][ent] = {"team": team, "hp": 100, "pos": [float(x), 0.0, 0.0], "path": [9]}

    def test_the_nearest_of_each_team(self):
        men = bots.zone_pointmen(100.0)
        self.assertEqual(men, {0: 1, 1: 3})
        self.assertEqual(bots._STATE["bots"][1]["path"], [])               # off to the zone now
        self.assertEqual(bots._STATE["bots"][2]["path"], [9])
        self.assertEqual(bots._objective_for(bots._STATE["bots"][1]), (ZONE, 1.0, bots.ZONE_ROLE_RADIUS))
        self.assertNotEqual(bots._objective_for(bots._STATE["bots"][2])[1], 1.0)

    def test_it_sticks_until_it_dies(self):
        bots.zone_pointmen(100.0)
        bots._STATE["bots"][2]["pos"] = [10.0, 0.0, 0.0]                    # now nearer: the pointman stays
        self.assertEqual(bots.zone_pointmen(102.0)[0], 1)
        bots._STATE["bots"][1]["hp"] = 0
        self.assertEqual(bots.zone_pointmen(104.0)[0], 2)

    def test_a_new_zone_takes_the_nearest_again(self):
        bots.zone_pointmen(100.0)
        bots._STATE["objective"] = [2100.0, 0.0, 0.0]
        self.assertEqual(bots.zone_pointmen(100.5), {0: 2, 1: 4})

    def test_off_and_not_with_per_team_sites(self):
        bots._STATE["zone_roles"] = False
        self.assertEqual(bots.zone_pointmen(100.0), {})
        bots._STATE["zone_roles"] = True
        bots._STATE["objectives"] = {0: {"pos": [1, 0, 1]}}                 # Demolition / S&D style goals
        self.assertEqual(bots.zone_pointmen(100.0), {})


class Beeline(unittest.TestCase):
    def setUp(self):
        saved = (dict(bots._NAV), bots._STATE.get("melee_beeline_far"))
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved[0]),
                                 bots._STATE.__setitem__("melee_beeline_far", saved[1])))
        bots._NAV.clear()
        bots._NAV.update(nodes=[[0.0, 0.0, 0.0], [300.0, 0.0, 0.0], [5000.0, 0.0, 0.0]], edges=[[1], [0], []])
        bots._STATE["melee_beeline_far"] = False
        self.bot = {"pos": [0.0, 0.0, 0.0]}

    def route(self, goal):
        with mock.patch.object(bots, "_start_node", lambda pos: 0), mock.patch.object(bots, "_nearest", lambda p: goal):
            return bots._melee_route(self.bot, [0, 0, 0])

    def test_no_path_far_away_no_route(self):
        self.assertEqual(self.route(2), [])                  # node 2 has no link: no straight walk across the map
        bots._STATE["melee_beeline_far"] = True
        self.assertEqual(self.route(2), [2])                 # as before

    def test_a_reachable_one_as_before(self):
        self.assertTrue(self.route(1))


class BomberVisual(unittest.TestCase):
    def test_a_trial_gun_for_the_look(self):
        saved = bots._STATE.get("bomber_visual_gun")
        self.addCleanup(bots._STATE.__setitem__, "bomber_visual_gun", saved)
        bots._STATE["bomber_visual_gun"] = None
        self.assertEqual(struct.unpack_from("<H", bots._bomber_visual(5, (0, 0, 0), 9)[0], 1)[0], bots.BOMBER_GUN)
        bots._STATE["bomber_visual_gun"] = 220
        self.assertEqual(struct.unpack_from("<H", bots._bomber_visual(5, (0, 0, 0), 9)[0], 1)[0], 220)


class CyborgFirstSpawn(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_account_mode", lambda aid: 54),
                  mock.patch.object(lf, "_cyborg_on", lambda mode: mode == 54),
                  mock.patch.object(lf, "_cyborg_loot_on", lambda: True),
                  mock.patch.object(lf.cyborg, "active", lambda: False)):
            p.start()
            self.addCleanup(p.stop)
        self.own = [(1, 2, 3)]

    def test_a_new_match_starts_everyone_with_the_humans_drones(self):
        self.assertEqual(lf._cyborg_drones(7, self.own, fresh=True), [tuple(r) for r in lf.cyborg.HUMAN_DRONES])
        self.assertEqual(lf._cyborg_drones(7, self.own), self.own)            # not a new match, Cyborg not on yet
        self.settings["cyborg_first_spawn_drones"] = False
        self.assertEqual(lf._cyborg_drones(7, self.own, fresh=True), self.own)


if __name__ == "__main__":
    unittest.main()
