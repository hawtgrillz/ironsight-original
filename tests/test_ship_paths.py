# SPDX-License-Identifier: AGPL-3.0-only
"""Bots and Oceanfront's ship (Nov 7): no walking on the deck
before it docks, nor through its containers where they are."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards, sight3d  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
START = 1000.0


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "oceanfront.bin").exists()
                     and (ROOT / "map_sight" / "oceanfront_ship.bin").exists(), "no Oceanfront data")
class OceanfrontShip(unittest.TestCase):
    def setUp(self):
        self.saved_s = dict(hazards._S)
        nav = json.loads((ROOT / "map_nav.json").read_text())["oceanfront"]
        bots.set_nav({"nodes": [list(n) for n in nav["nodes"]], "edges": [list(e) for e in nav["edges"]]})
        self.addCleanup(bots._STATE.__setitem__, "climbs", bots._STATE.get("climbs"))
        bots._STATE["climbs"] = lf.map_climbs("oceanfront")
        self.addCleanup(bots.set_walkgrid, None)
        bots.set_walkgrid(json.loads((ROOT / "map_walkgrid.json").read_text()).get("oceanfront"))
        bots.set_sight("oceanfront")
        hazards._ship_links_cache.clear()
        hazards.reset(1007)
        self.nodes, self.edges = bots._NAV["nodes"], bots._NAV["edges"]

    def tearDown(self):
        hazards._S.clear()
        hazards._S.update(self.saved_s)
        hazards._ship_links_cache.clear()
        bots.set_nav(None)
        bots._STATE["bots"].clear()

    def sail(self):
        hazards.on_sent(1007, [b"\x98" + bytes([len(hazards.SHIPS[1007]["start"])]) + hazards.SHIPS[1007]["start"]],
                        now=START)

    def blocked(self, t):
        return hazards.ship_blocked_links(1007, self.nodes, self.edges, now=START + t)

    def test_low_cargo_closes_more_level_deck_links(self):
        # (Dec 15: bots drawn on the deck's little boxes) docked, a level link over a 44 cm box is
        # closed too; with the setting off, as before
        self.sail()
        try:
            hazards.SHIP_LOW_CARGO = False
            before = set(self.blocked(200.0))
            hazards.SHIP_LOW_CARGO = True
            after = set(self.blocked(200.0))
        finally:
            hazards.SHIP_LOW_CARGO = True
        self.assertTrue(before < after)
        extra = after - before
        self.assertTrue(all(abs(self.nodes[u][1] - self.nodes[v][1]) <= hazards.SHIP_LOW_RISE for u, v in extra))

    def test_the_deck(self):
        deck = hazards.deck_nodes(1007, self.nodes)
        self.assertGreaterEqual(len(deck), 8)
        for i in deck:                                       # in the canal, at the quays' level
            x, y, z = self.nodes[i]
            self.assertTrue(-3000 <= x < 1800 and -1000 <= z < 200 and 300 <= y <= 700)

    def test_no_deck_before_it_docks(self):
        # (but the middle bridge's point in the deck's cells while it's out)
        deck = hazards.deck_nodes(1007, self.nodes) - hazards.bridge_nodes(1007, self.nodes)
        self.sail()
        for t in (0.0, 30.0, 69.0):
            bl = self.blocked(t)
            for i in deck:
                for v in self.edges[i]:
                    self.assertIn((i, v), bl)
                    self.assertIn((v, i), bl)
        bl = self.blocked(71.0)
        self.assertTrue(any((i, v) not in bl for i in deck for v in self.edges[i]))

    def test_not_before_it_sets_off_either(self):
        deck = hazards.deck_nodes(1007, self.nodes)
        bl = self.blocked(0.0)                               # no start seen this round
        i = next(iter(deck))
        self.assertIn((i, self.edges[i][0]), bl)

    def test_not_through_the_containers_on_board(self):
        self.sail()
        docked = float(hazards.ANIMS["oceanfront_ship"]["z"][-1])
        all_twelve = [hazards.Shifted(sight3d.part_for("oceanfront_ship"), docked)]
        # until the crane is done (185 s) all twelve where they stood on deck,
        # then the eight left on board (and the four on the quays)
        for t, walls in ((100.0, all_twelve), (200.0, hazards.ship_walls(1007, START + 200.0))):
            bl = self.blocked(t)
            self.assertTrue(bl)
            walk = hazards.walkway_nodes(1007, self.nodes) | hazards.bridge_nodes(1007, self.nodes)  # gone by then
            for (u, v) in bl:
                if u in walk or v in walk:
                    continue
                a, b = self.nodes[u], self.nodes[v]
                hs = tuple(hazards.SHIP_LINK_HEIGHTS)
                if abs(b[1] - a[1]) <= hazards.SHIP_LOW_RISE:
                    hs = (hazards.SHIP_LOW_HEIGHT,) + hs          # (Dec 15) the deck's low cargo too
                self.assertTrue(any(not w.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0)
                                    for w in walls for h in hs))
        self.assertLess(len(self.blocked(200.0)), len(self.blocked(100.0)))

    def test_across_the_docked_deck(self):
        # Nov 9, a player: bots never boarded the docked
        # ship. Its deck's path points (tools/ship_deck_nav.py) take them
        # from one quay to the other once it has docked, not before.
        import heapq
        import math
        self.sail()
        a = min(range(len(self.nodes)), key=lambda i: math.dist(self.nodes[i], (-1500, 490, 700)))
        b = min(range(len(self.nodes)), key=lambda i: math.dist(self.nodes[i], (-1500, 490, -1500)))

        def walk(t):
            bl = self.blocked(t)
            d, h = {a: 0.0}, [(0.0, a)]
            while h:
                c, u = heapq.heappop(h)
                if u == b:
                    return c
                if c > d[u]:
                    continue
                for v in self.edges[u]:
                    if (u, v) not in bl and c + math.dist(self.nodes[u], self.nodes[v]) < d.get(v, 1e18):
                        d[v] = c + math.dist(self.nodes[u], self.nodes[v])
                        heapq.heappush(h, (d[v], v))
            return None
        self.assertLess(walk(30.0), 8000)                   # across the middle bridge while it's out
        self.assertGreater(walk(50.0), 12000)              # round by the bridge while it sails in
        self.assertLess(walk(200.0), 8000)                  # across the deck once it's docked

    def test_routes_keep_off(self):
        self.sail()
        deck = hazards.deck_nodes(1007, self.nodes) - hazards.bridge_nodes(1007, self.nodes)
        self.addCleanup(setattr, lf, "current_map", lf.current_map)
        lf.current_map = lambda: 1007
        self.addCleanup(setattr, hazards.time, "monotonic", hazards.time.monotonic)
        hazards.time.monotonic = lambda: START + 20.0
        far = [i for i in range(len(self.nodes)) if i not in deck]
        for goal in deck:
            for s in far[:40:4]:
                self.assertNotIn(goal, bots._route(s, goal)[:-1])
        hazards.time.monotonic = lambda: START + 100.0
        self.assertTrue(any(bots._route(far[0], g) for g in deck))

    def test_kept_off_the_docked_deck_when_asked(self):
        """The ship's own walls aren't in the grids, so on
        "bot_ship_deck_closed" nothing leads onto the deck once it docks
        either; a bot already on it can still walk off."""
        self.sail()
        deck = hazards.deck_nodes(1007, self.nodes)
        bl = hazards.ship_blocked_links(1007, self.nodes, self.edges, now=START + 200.0, keep_off=True)
        onto = [(u, v) for u, es in enumerate(self.edges) if u not in deck for v in es if v in deck]
        off = [(v, u) for u, v in onto if u in self.edges[v]]
        base = set(self.blocked(200.0))                    # off by default: only the containers
        self.assertTrue(onto and off)
        self.assertTrue(all(link in bl for link in onto))
        self.assertFalse(all(link in base for link in onto))
        self.assertEqual({link for link in off if link in bl}, {link for link in off if link in base})
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        self.assertFalse(lf._ship_keep_off())
        lf.match_settings = lambda: {"bot_ship_deck_closed": True}
        self.assertTrue(lf._ship_keep_off())

    def test_a_bot_on_its_way_chooses_again(self):
        self.sail()
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        bl = self.blocked(50.0)
        u, v = next(iter(bl))
        bots._STATE["bots"][0x7001] = {"pos": list(self.nodes[u]), "path": [v]}
        self.assertEqual(lf._ship_paths_tick(1007, now=START + 50.0), 1)
        self.assertEqual(bots._STATE["bots"][0x7001]["path"], [])
        self.assertEqual(lf._ship_paths_tick(1007, now=START + 120.0), 0)    # docked: nothing moves

    def test_the_gangways_until_the_ship_comes(self):
        """Nov 10, a player's report"""
        walk = hazards.walkway_nodes(1007, self.nodes)
        self.assertGreaterEqual(len(walk), 20)
        # found by position after the load's pruning renumbered the paths
        # (one point with only a one-way link goes: bots.one_way_drops)
        self.assertGreaterEqual(len(walk), len(hazards.SHIP_DECKS["1007"]["walkways"]["points"]) - 3)
        self.assertTrue(any(self.nodes[i][0] > 2000 for i in walk) and any(self.nodes[i][0] < -2000 for i in walk))
        deck = hazards.deck_nodes(1007, self.nodes)           # (closed until it docks, as before)
        onto = [(u, v) for u, es in enumerate(self.edges) if u not in walk and u not in deck
                for v in es if v in walk]
        off = [(u, v) for u, es in enumerate(self.edges) if u in walk for v in es if v not in walk and v not in deck]
        along = [(u, v) for u, es in enumerate(self.edges) if u in walk for v in es if v in walk]
        self.assertTrue(onto and off and along)
        bl = self.blocked(0.0)                                   # before it sets off: open
        self.assertFalse(any(link in bl for link in onto + along))
        self.sail()
        bl = self.blocked(30.0)
        self.assertFalse(any(link in bl for link in onto + along))
        bl = self.blocked(60.0)                                  # going: nobody steps on
        self.assertTrue(all(link in bl for link in onto))
        self.assertFalse(all(link in bl for link in off))
        bl = self.blocked(75.0)                                  # gone
        self.assertTrue(all(link in bl for link in onto + along + off))
        # a route across the east one early on
        self.addCleanup(setattr, lf, "current_map", lf.current_map)
        lf.current_map = lambda: 1007
        self.addCleanup(setattr, hazards.time, "monotonic", hazards.time.monotonic)
        hazards.time.monotonic = lambda: START + 20.0
        east = [i for i in walk if self.nodes[i][0] > 2000]
        start = next(u for u, v in onto if v in east)
        self.assertTrue(any(bots._route(start, g) for g in east))
        hazards.time.monotonic = lambda: START + 80.0
        self.assertFalse(any(bots._route(start, g) for g in east))

    def test_each_gangway_at_its_own_time(self):
        """Nov 21, a player (their clip, 63 s after the ship set off: a
        bot in the air beside the lock pillar at the east mouth). The east
        gates open at 27 s and the west bridge goes at 48 s; the east points
        at the water's height were only ever stood on from the passing ship."""
        walk = hazards.walkway_nodes(1007, self.nodes)
        east_hi = {i for i in walk if self.nodes[i][0] > 0 and self.nodes[i][1] >= 600}
        east_lo = {i for i in walk if self.nodes[i][0] > 0 and self.nodes[i][1] < 600}
        west = {i for i in walk if self.nodes[i][0] < 0}
        self.assertTrue(east_hi and east_lo and west)
        self.assertEqual(east_hi | east_lo | west, walk)

        deck = hazards.deck_nodes(1007, self.nodes)             # (closed until it docks, as before)

        def onto(ids):
            return [(u, v) for u, es in enumerate(self.edges) if u not in walk and u not in deck
                    for v in es if v in ids]

        def links(ids):
            return [(u, v) for u, es in enumerate(self.edges) for v in es if u in ids or v in ids]

        def bl(t):
            return hazards.ship_blocked_links(1007, self.nodes, self.edges, now=START + t, gangway_times=True)
        self.sail()
        b = bl(10.0)                                             # early: the gates and the bridge are out
        self.assertFalse(any(link in b for link in onto(east_hi) + onto(west)))
        self.assertTrue(all(link in b for link in links(east_lo)))   # never: only from the passing ship
        b = bl(24.0)                                             # the gates about to open: nobody steps on
        self.assertTrue(onto(east_hi) and all(link in b for link in onto(east_hi)))
        self.assertFalse(any(link in b for link in onto(west)))
        b = bl(30.0)                                             # open: none of their links
        self.assertTrue(all(link in b for link in links(east_hi)))
        self.assertFalse(any(link in b for link in onto(west)))
        b = bl(45.0)                                             # the west bridge about to go
        self.assertTrue(all(link in b for link in onto(west)))
        b = bl(63.0)                                             # the clip's moment: nothing out there
        self.assertTrue(all(link in b for link in links(walk)))
        # off: as before, every gangway open until 58 s
        b = self.blocked(30.0)
        self.assertFalse(any(link in b for link in onto(east_hi) + onto(west)))

    def node_at(self, p):
        return next(i for i, n in enumerate(self.nodes) if tuple(int(round(v)) for v in n[:3]) == p)

    def test_the_middle_bridge_until_it_is_pulled_back(self):
        """Nov 10, a player: a report (bots never crossed it: one of
        its points is in the docked deck's cells)."""
        bridge = hazards.bridge_nodes(1007, self.nodes)
        self.assertEqual(len(bridge), 3)
        north, south = self.node_at((-244, 496, 232)), self.node_at((-425, 497, -1045))
        self.assertTrue(hazards.deck_nodes(1007, self.nodes) & bridge)
        self.addCleanup(setattr, lf, "current_map", lf.current_map)
        lf.current_map = lambda: 1007
        self.addCleanup(setattr, hazards.time, "monotonic", hazards.time.monotonic)
        self.sail()

        def across(t):
            hazards.time.monotonic = lambda: START + t
            r = bots._route(north, south)
            return bool(r) and any(i in bridge for i in r)
        self.assertTrue(across(0.0))
        self.assertTrue(across(30.0))
        bl = self.blocked(35.0)                                   # going: nobody steps on, off is open
        onto = [(u, v) for u, es in enumerate(self.edges) if u not in bridge for v in es if v in bridge]
        off = [(u, v) for u, es in enumerate(self.edges) if u in bridge for v in es if v not in bridge]
        self.assertTrue(onto and all(link in bl for link in onto))
        self.assertTrue(any(link not in bl for link in off))
        self.assertFalse(across(35.0))
        for t in (41.0, 60.0, 120.0):                             # gone, and the ship's deck there later
            bl = self.blocked(t)
            self.assertTrue(all((u, v) in bl for u in bridge for v in self.edges[u]), t)
            self.assertFalse(across(t), t)
        # the rest of the deck still opens once it docks
        bl = self.blocked(120.0)
        deck = hazards.deck_nodes(1007, self.nodes) - bridge
        self.assertTrue(any((u, v) not in bl for u in deck for v in self.edges[u] if v in deck))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "oceanfront.bin").exists()
                     and (ROOT / "map_sight" / "oceanfront_ship.bin").exists(), "no Oceanfront data")
class OceanfrontShipLane(OceanfrontShip):
    """Dec 6 (the owner): bots keep out of where the sailing hull is about to be, and one standing there
    walks off, until it has docked."""

    def test_the_lane_moves_with_the_ship_and_ends_when_it_docks(self):
        self.assertEqual(hazards.ship_lane_nodes(1007, self.nodes, now=START + 10.0), set())   # not set off yet
        self.sail()
        early, late = (hazards.ship_lane_nodes(1007, self.nodes, now=START + t) for t in (35.0, 55.0))
        self.assertTrue(early or late)
        docked = hazards.SHIPS[1007]["dock"] + hazards.SHIP_LANE_AFTER_S + 1.0
        self.assertEqual(hazards.ship_lane_nodes(1007, self.nodes, now=START + docked), set())

    def test_into_the_lane_closed_out_of_it_open(self):
        self.sail()
        for t in (35.0, 45.0, 55.0, 65.0):
            lane = hazards.ship_lane_nodes(1007, self.nodes, now=START + t)
            links = hazards.ship_lane_links(1007, self.nodes, self.edges, now=START + t)
            for u, v in links:
                self.assertIn(v, lane)
                self.assertNotIn(u, lane)
            for u in lane:
                for v in self.edges[u]:
                    self.assertNotIn((u, v), links)

    def test_a_bot_in_the_lane_walks_off(self):
        self.sail()
        def edge_of_lane(t):
            lane = hazards.ship_lane_nodes(1007, self.nodes, now=START + t)
            return any(any(v not in lane for v in self.edges[i]) for i in lane)
        t = next(t for t in (35.0, 40.0, 45.0, 50.0, 55.0, 60.0) if edge_of_lane(t))
        lane = hazards.ship_lane_nodes(1007, self.nodes, now=START + t)
        i = next(i for i in lane if any(v not in lane for v in self.edges[i]))
        bots._STATE["bots"][0x7777] = {"pos": list(self.nodes[i]), "hp": 100, "path": []}
        with bots._STATE["lock"]:
            self.assertEqual(lf._ship_lane_walk_off(1007, self.nodes, self.edges, START + t), 1)
        path = bots._STATE["bots"][0x7777]["path"]
        self.assertTrue(path)
        self.assertNotIn(path[-1], lane)
