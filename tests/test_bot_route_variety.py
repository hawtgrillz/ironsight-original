# SPDX-License-Identifier: AGPL-3.0-only
"""Some randomness in which way a bot goes (Dec 11). match_settings "bot_route_variety"."""
import random
import unittest

from sightline_dev import bots


def grid(w, h):
    """A w x h grid of points 100 cm apart, linked both ways to the 4 neighbours."""
    nodes, edges = [], []
    for j in range(h):
        for i in range(w):
            nodes.append([i * 100.0, 0.0, j * 100.0])
    for j in range(h):
        for i in range(w):
            e = []
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = i + di, j + dj
                if 0 <= a < w and 0 <= b < h:
                    e.append(b * w + a)
            edges.append(e)
    return nodes, edges


class BotRouteVariety(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        saved = bots._STATE.get("route_variety")

        def restore():
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            bots._STATE["route_variety"] = saved
        self.addCleanup(restore)
        nodes, edges = grid(8, 8)
        bots._NAV.clear()
        bots._NAV.update(nodes=nodes, edges=edges)
        self.goal = 63

    def valid(self, route):
        edges = bots._NAV["edges"]
        self.assertEqual(route[0], 0)
        self.assertEqual(route[-1], self.goal)
        for u, v in zip(route, route[1:]):
            self.assertIn(v, edges[u])
        self.assertEqual(len(set(route)), len(route))         # never doubles back

    def test_off_is_the_one_shortest(self):
        bots._STATE["route_variety"] = False
        rng = random.Random(3)
        first = bots._varied_route(0, self.goal, {}, rng)
        self.assertEqual(first, bots._route(0, self.goal))
        for _ in range(10):
            self.assertEqual(bots._varied_route(0, self.goal, {}, rng), first)

    def test_on_varies_and_stays_short(self):
        bots._STATE["route_variety"] = True
        rng = random.Random(5)
        shortest = len(bots._route(0, self.goal))
        seen = set()
        for _ in range(60):
            r = bots._varied_route(0, self.goal, {}, rng)
            self.valid(r)
            self.assertLessEqual(len(r), bots.ROUTE_DETOUR_STRETCH * shortest)
            seen.add(tuple(r))
        self.assertGreater(len(seen), 10)

    def test_errands_keep_the_shortest(self):
        bots._STATE["route_variety"] = True
        rng = random.Random(7)
        for bot in ({"focus": [0.0, 0.0, 0.0]}, {"flag_run": True}, {"bomber": True}):
            for _ in range(5):
                self.assertEqual(bots._varied_route(0, self.goal, bot, rng), bots._route(0, self.goal))

    def test_short_trip_no_detour(self):
        bots._STATE["route_variety"] = True
        rng = random.Random(9)
        for _ in range(20):
            self.assertEqual(len(bots._varied_route(0, 2, {}, rng)), 3)

    def test_blocked_link_still_respected(self):
        bots._STATE["route_variety"] = True
        saved = bots._blocked_links
        bots._blocked_links = lambda: {(0, 1), (1, 0)}
        try:
            rng = random.Random(11)
            for _ in range(20):
                r = bots._varied_route(0, self.goal, {}, rng)
                self.assertNotEqual(r[1], 1)
        finally:
            bots._blocked_links = saved

    def test_setting(self):
        saved = dict(bots._STATE)
        try:
            bots.set_extras({"bot_route_variety": True})
            self.assertTrue(bots._STATE["route_variety"])
            bots.set_extras({})
            self.assertFalse(bots._STATE["route_variety"])
        finally:
            bots._STATE.update(saved)


if __name__ == "__main__":
    unittest.main()
