# SPDX-License-Identifier: AGPL-3.0-only
"""Modes that play on every map of another one (match_settings "more_mode_maps", Dec 23): in the vote and in rooms, also
a map added later; off by default. Cyborg's loot on those maps lies on floor a player can get to and back from."""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import bots, custom_rooms as cr, hazards, login_flow as lf  # noqa: E402
from test_more_mode_maps import RoomMap as _Room, voted  # noqa: E402
from test_room_join import A, Base, enter, start  # noqa: E402

ON = {"more_mode_maps": True}


class Follow(unittest.TestCase):
    def test_off_by_default(self):
        for mode in lf.MODE_MAPS_OF:
            for st in ({}, {"more_mode_maps": False}):
                with mock.patch.object(lf, "match_settings", lambda: st):
                    self.assertEqual(lf.more_mode_maps(mode), [])
        self.assertNotIn(1001, voted(54, {}))

    def test_every_map_of_the_mode_it_follows(self):
        for mode, parents in lf.MODE_MAPS_OF.items():
            on = voted(mode, ON)
            for p in parents:
                with mock.patch.object(lf, "match_settings", lambda: ON):
                    want = {m for m in lf.mode_maps(p) if lf.map_fits_mode(p, m)}
                self.assertFalse(want - on, (mode, p))
            self.assertFalse(voted(mode, {}) - on, mode)              # its own stay
            with mock.patch.object(lf, "match_settings", lambda: ON):
                self.assertTrue(all(lf.map_fits_mode(mode, m) for m in on), mode)

    def test_the_wishes(self):
        self.assertEqual(voted(68, ON), voted(53, ON) | voted(68, {}))
        self.assertEqual(voted(57, ON), voted(1, ON))
        self.assertEqual(voted(54, ON), voted(1, ON))
        self.assertEqual(voted(58, ON), voted(14, ON))
        self.assertEqual(voted(42, ON), {1011, 1021, 1022})
        for mode in (44, 59, 60):
            self.assertEqual(voted(mode, ON), voted(5, ON))
        for mode in (56, 62, 65, 70, 71):
            self.assertLessEqual(voted(2, ON), voted(mode, ON))

    def test_a_map_added_to_a_mode_comes_to_those_that_follow_it(self):
        with mock.patch.dict(lf.MORE_MODE_MAPS, {5: (1027,), 2: (1020, 1005)}), \
                mock.patch.object(lf, "match_settings", lambda: ON):
            self.assertIn(1027, lf.mode_maps(60))
            self.assertIn(1005, lf.mode_maps(65))

    def test_some_modes_only(self):
        some = {"more_mode_maps": {"57": [1006]}}
        self.assertEqual(voted(57, some), voted(57, {}) | {1006})
        self.assertEqual(voted(54, some), voted(54, {}))


class Rooms(_Room):
    test_the_master_picks_one_by_name = test_only_the_master_and_only_the_modes_maps = None
    test_an_unknown_name_lists_them = test_its_match_starts_there = None
    test_a_room_on_titan_stays_there_for_capture_the_flag = test_off_it_is_ordinary_chat = None
    settings = dict(Base.settings, more_mode_maps=True, raw_modes=True, restored_modes=True, cyborg_infection=True)

    def now(self):
        r = cr.room_of(A)
        return r["mode"], r["map"]

    def test_a_raw_or_cut_mode_stays_what_it_is_on_the_new_map(self):
        for word, mode, name, m in (("cyborg", 54, "titan", 1001), ("massivetdm", 42, "outpost", 1011),
                                    ("massivesnd", 44, "gas station", 1028), ("nodrone", 10, "paloo", 1027)):
            self.say(A, "!mode " + word)
            self.assertEqual(self.now()[0], mode)
            self.say(A, "!map " + name)
            self.assertEqual(self.now(), (mode, m), word)

    def test_pistol_ctf_on_titan_as_capture_the_flag(self):
        self.say(A, "!mode pistolctf")
        self.say(A, "!map titan")
        self.assertEqual(self.now(), (68, 1001))
        cr.update(A, mode=1, map=1001)
        self.say(A, "!mode pistolctf")
        self.assertEqual(self.now(), (68, 1001))

    def test_not_a_map_the_mode_has_nothing_on(self):
        self.say(A, "!mode scprank")
        was = self.now()
        self.say(A, "!map oceanfront")
        self.assertEqual(self.now(), was)


class LootPlaces(unittest.TestCase):
    # a line of points 0-9 from the base; 10 a drop (no way back), 11 cut off, 12 on a lift, 13 over a hole
    NODES = [[i * 300.0, 0.0, 0.0] for i in range(10)] + [[1500.0, -500.0, 300.0], [0.0, 0.0, 9000.0],
                                                         [900.0, 0.0, 300.0], [1200.0, 0.0, 300.0]]

    def setUp(self):
        edges = [[] for _ in self.NODES]
        for i in range(9):
            edges[i].append(i + 1)
            edges[i + 1].append(i)
        edges[5].append(10)
        for i in (12, 13):
            edges[4].append(i)
            edges[i].append(4)

        class Grid:
            def floor_below(self, x, y, z, depth):
                return None if abs(x - 1200) < 60 and abs(z - 300) < 60 else y - 20
        for p in (mock.patch.dict(bots._NAV, {"nodes": self.NODES, "edges": edges}),
                  mock.patch.dict(bots._STATE, {"sight3d": Grid(), "elevators": [{"b": 12, "t": 12}]}),
                  mock.patch.object(bots, "_blocked_links", lambda: set()),
                  mock.patch.object(lf, "_bsn_spawns", lambda: {"999": {"base": {"0": [[0.0, 0.0, 0.0]], "1": [[2700.0, 0.0, 0.0]]}}}),
                  mock.patch.object(lf, "current_map", lambda: 999),
                  mock.patch.dict(lf._loot_places_cache, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.edges = edges

    def places(self):
        with mock.patch.object(lf, "_log_event") as ev:
            lf.loot_places(self.NODES, self.edges)
        return ev

    def test_floor_reachable_both_ways_and_out_of_the_bases(self):
        with mock.patch.object(lf, "LOOT_PLACES_LEAST", 3):
            got = lf.loot_places(self.NODES, self.edges)
        self.assertEqual([p[0] for p in got], [600.0, 900.0, 1200.0, 1500.0, 1800.0, 2100.0])
        self.assertTrue(all(p[1] == 0.0 and p[2] == 0.0 for p in got))

    def test_power_ups_keep_off_moving_and_cut_off_points_but_use_the_bases(self):
        """Dec 24: three of Oceanfront's lay on the ship, one on a moving part of Cruise."""
        with mock.patch.object(lf, "LOOT_PLACES_LEAST", 3):
            got = lf._live_points()
            loot = lf.loot_places(self.NODES, self.edges)       # Cyborg's own list stays without the bases
        self.assertEqual([p[0] for p in got if p[2] == 0.0], [300.0 * i for i in range(10)])
        self.assertTrue(all(p[1] == 0.0 for p in got))
        self.assertEqual(len(loot), 6)

    def test_too_few_left_uses_them_all(self):
        self.assertEqual(self.places().call_args[0][0], "loot_places_few")

    def test_as_before_without_the_setting(self):
        for st, n in (({}, len(self.NODES)), ({"more_mode_maps": {"55": [1006]}}, len(self.NODES))):
            with mock.patch.object(lf, "match_settings", lambda: st), mock.patch.object(lf, "loot_places") as lp:
                self.assertEqual(len(lf._cyborg_loot_points()), n)
                lp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
