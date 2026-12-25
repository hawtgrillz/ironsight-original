# SPDX-License-Identifier: AGPL-3.0-only
"""SND map data (Oct 22): Outpost from a player's replays, and both
bomb sites' triggers on every SND map."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow, snd  # noqa: E402


class SndData(unittest.TestCase):
    def test_every_snd_map_has_both_sites(self):
        for map_id in snd.SND_MAPS:
            for site in "ab":
                t = snd.MAP_TRIGGERS.get(map_id, {}).get(site, {})
                self.assertEqual(len(t.get("plant", [])), 4, (map_id, site))
                self.assertEqual(len(t.get("loop", [])), 4, (map_id, site))
                self.assertTrue(all(n.endswith(("_" + site + "_sde1", "_" + site + "_lp", "_" + site + "_sat1",
                                                "_" + site + "_s", "_" + site + "_lpde1"))
                                    for n, _b in t["plant"] + t["loop"]), (map_id, site))

    def test_outpost_is_a_full_snd_map(self):
        m = snd.SND_MAPS["1011"]
        self.assertEqual(len(m["spawns"]["0"]["0"]), 6)
        self.assertEqual(m["spawns"]["1"]["1"], m["spawns"]["0"]["0"])      # sides swap
        self.assertTrue(m["bomb"].endswith("ffffffff000000000000"))
        self.assertEqual(len(snd.MAP_RESET["1011"]), 9)     # (Dec 18) no outlines between rounds (outpost.lua)
        with mock.patch("random.sample", side_effect=lambda pop, k: list(pop)[:k]), \
             mock.patch("random.shuffle", side_effect=lambda x: None):
            seen = set()
            for _ in range(5):
                seen.update(login_flow.vote_maps(5, count=30))
        self.assertIn(1011, seen)

    def test_bots_can_reach_every_plant_spot(self):
        """Oct 30: the bots' plant spots (official plants) each have a nav
        point within the bots' plant reach."""
        import json
        import math
        import os
        nav = json.load(open(os.path.join(os.path.dirname(snd.__file__), "map_nav.json")))
        names = {1001: "titan", 1006: "mart", 1009: "dam", 1014: "island", 1017: "airport",
                 1020: "cruise", 1022: "rust", 1025: "haruyama", 1028: "gas_station"}
        for mid, nm in names.items():
            sites = snd.SND_MAPS[str(mid)].get("sites") or {}
            self.assertTrue(sites, mid)
            for site, spot in sites.items():
                d = min(math.hypot(n[0] - spot[0], n[2] - spot[2]) for n in nav[nm]["nodes"]
                        if abs(n[1] - spot[1]) <= 250)
                self.assertLessEqual(d, snd.BOT_PLANT_RADIUS - 50, (mid, site))


if __name__ == "__main__":
    unittest.main()
