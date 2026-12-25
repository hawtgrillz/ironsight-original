# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy on Ironwork (1008): bomb sites, spawns and bomb from the map's own level (ironwork.bsn nodes
snd_tar_a/b, snd_bomb) and the base points of spawn_groups.json. Dec 17."""

import json
import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import hazards, login_flow, map_tables, snd  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..", "sightline_dev")


class IronworkSnd(unittest.TestCase):
    def setUp(self):
        self.m = snd.SND_MAPS["1008"]

    def test_sites_are_in_front_of_the_levels_snd_tar_desks(self):
        # the desks stand on snd_tar_a (-47,3,589) / snd_tar_b (3725,-195,955); a planter stands in front of them,
        # on the nearest path point (about 1.5-2 m away, like the official plant spots on other maps)
        self.assertEqual(self.m["sites"], {"a": [-188, 5, 520], "b": [3803, -205, 1150]})

    def test_spawns_are_the_bsn_bases_and_sides_swap(self):
        base = map_tables.spawns()["1008"]["base"]
        sp = self.m["spawns"]
        self.assertEqual(sp["0"]["0"], base["0"])
        self.assertEqual(sp["0"]["1"], base["1"])
        self.assertEqual(sp["1"]["1"], sp["0"]["0"])
        self.assertEqual(sp["1"]["0"], sp["0"]["1"])
        for side in "01":
            for team in "01":
                self.assertEqual(len(sp[side][team]), 6)

    def test_bomb_lies_at_snd_bomb_near_the_attackers_base(self):
        bomb = bytes.fromhex(self.m["bomb"])
        self.assertEqual(struct.unpack_from("<3h", bomb, 0), (-175, 0, -4175))
        self.assertTrue(self.m["bomb"].endswith("ffffffff000000000000"))
        base0 = self.m["spawns"]["0"]["0"][0]
        self.assertLess(math.hypot(-175 - base0[0], -4175 - base0[2]), 1200)

    def test_both_sites_nearer_the_defenders(self):
        att, dfn = self.m["spawns"]["0"]["0"][0], self.m["spawns"]["0"]["1"][0]
        for s in self.m["sites"].values():
            self.assertLess(math.hypot(s[0] - dfn[0], s[2] - dfn[2]), math.hypot(s[0] - att[0], s[2] - att[2]))

    def test_site_triggers_and_gate(self):
        self.assertEqual(snd.MAP_TRIGGERS["1008"], snd.MAP_TRIGGERS["1017"])
        # (Dec 18) its reset between rounds: Secure Point's recorded one without start_scp, as on every map
        # recorded in both; Team Deathmatch keeps its own opening (tdm_maps.json), not these rows
        self.assertEqual(len(snd.MAP_RESET["1008"]), 56)
        self.assertEqual(login_flow.tdm_map_reset(1008, 1),
                         [bytes.fromhex(h) for h in login_flow._tdm_maps()["1008"]["reset"]])
        self.assertTrue(login_flow.snd_map_ok(1008))
        self.assertIn(5, [m for m in (5, 44) if login_flow.map_fits_mode(m, 1008)])
        self.assertIn(44, [m for m in (5, 44) if login_flow.map_fits_mode(m, 1008)])

    def test_bots_reach_both_plant_spots(self):
        nav = json.load(open(os.path.join(HERE, "map_nav.json")))["ironwork"]["nodes"]
        for site, spot in self.m["sites"].items():
            d = min(math.hypot(n[0] - spot[0], n[2] - spot[2]) for n in nav if abs(n[1] - spot[1]) <= 250)
            self.assertLessEqual(d, snd.BOT_PLANT_RADIUS - 50, site)


if __name__ == "__main__":
    unittest.main()
