# SPDX-License-Identifier: AGPL-3.0-only
"""Bio Lab's train is a wall while it is on the map (Nov 10, and bots shot
them through them). Its two locomotives and two cars block the bots' eyes
(hazards.blockers) and close the paths across them
(hazards.train_blocked_links); the 2 m gaps between them stay open, as the
official players stood and shot through those."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from sightline_dev import bots, hazards  # noqa: E402

SD = ROOT / "sightline_dev"
BIOLAB = 1015


def load(name):
    with open(SD / name, encoding="utf-8") as fh:
        return json.load(fh)


class TrainWalls(unittest.TestCase):
    def setUp(self):
        saved = dict(hazards._S)

        def restore():
            hazards._S.clear()
            hazards._S.update(saved)
        self.addCleanup(restore)
        self.now = 1000.0

    def run_at(self, seconds):
        """The train's run started `seconds` ago."""
        hazards._S.clear()
        hazards._S.update({"map": BIOLAB, "on": {0: {"start": self.now - seconds, "until": self.now - seconds + 106.0,
                                                     "next": self.now}}, "cloud": {}})

    def blocked(self, a, b, walls=True):
        return any(hazards.blocks(a, b, m) for m in hazards.blockers(BIOLAB, self.now, train_walls=walls))

    def test_standing_train_blocks_sight_across_a_car(self):
        self.run_at(50.0)                       # it stands at the platform from 27 s to 85 s
        a, b = (-2000.0, 70.0, -1700.0), (-2850.0, 70.0, -1700.0)
        self.assertTrue(self.blocked(a, b))
        self.assertTrue(self.blocked((-2000.0, 70.0, -3000.0), (-2850.0, 70.0, -3000.0)))   # the front locomotive
        self.assertTrue(self.blocked((-2000.0, 70.0, 1000.0), (-2850.0, 70.0, 1000.0)))     # the rear one
        self.assertFalse(self.blocked(a, b, walls=False))

    def test_the_gaps_between_cars_stay_open(self):
        self.run_at(50.0)
        for z in (-2160.0, -1180.0, -190.0):
            self.assertFalse(self.blocked((-2000.0, 70.0, z), (-2850.0, 70.0, z)), z)

    def test_over_the_roof_stays_open(self):
        self.run_at(50.0)
        self.assertFalse(self.blocked((-2000.0, 400.0, -1700.0), (-2850.0, 400.0, -1700.0)))

    def test_no_wall_before_it_comes_or_after_it_goes(self):
        for t in (3.0, 104.0, 107.0):
            self.run_at(t)
            # far off down the line (320 m out at the start), or gone
            self.assertTrue(all(b[4] > 10000.0 or b[5] < -10000.0 for b in hazards.train_boxes(BIOLAB, self.now)), t)
            self.assertFalse(self.blocked((-2000.0, 70.0, -1700.0), (-2850.0, 70.0, -1700.0)), t)

    def test_moving_train_is_where_its_run_puts_it(self):
        self.run_at(20.0)
        z = hazards.anim_z("biolab_train", 20.0)
        boxes = hazards.train_boxes(BIOLAB, self.now)
        self.assertEqual(len(boxes), 4)
        self.assertAlmostEqual(boxes[0][4], -4000.0 - z)


@unittest.skipUnless((SD / "map_nav.json").exists(), "no paths")
class TrainLinks(unittest.TestCase):
    def setUp(self):
        saved = dict(hazards._S)
        saved_nav = dict(bots._NAV)
        saved_bots = bots._STATE.get("bots")

        def restore():
            hazards._S.clear()
            hazards._S.update(saved)
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            bots._STATE["bots"] = saved_bots
        self.addCleanup(restore)
        nav = load("map_nav.json")["farm"]
        self.nodes, self.edges = nav["nodes"], nav["edges"]
        self.now = 1000.0

    def run_at(self, seconds):
        hazards._S.clear()
        hazards._S.update({"map": BIOLAB, "on": {0: {"start": self.now - seconds, "until": self.now - seconds + 106.0,
                                                     "next": self.now}}, "cloud": {}})

    def parts(self, blocked):
        seen = [-1] * len(self.nodes)
        sizes = []
        for s in range(len(self.nodes)):
            if seen[s] >= 0:
                continue
            q, k = [s], 0
            seen[s] = len(sizes)
            while k < len(q):
                u = q[k]
                k += 1
                for v in self.edges[u]:
                    if v < len(self.nodes) and seen[v] < 0 and (u, v) not in blocked:
                        seen[v] = len(sizes)
                        q.append(v)
            sizes.append(len(q))
        return sorted(sizes, reverse=True)

    def test_paths_across_the_standing_train_are_closed(self):
        self.run_at(50.0)
        blocked = hazards.train_blocked_links(BIOLAB, self.nodes, self.edges, self.now)
        self.assertGreaterEqual(len(blocked), 20)
        self.assertTrue(all((v, u) in blocked for u, v in blocked))
        for u, v in blocked:
            a, b = self.nodes[u], self.nodes[v]
            self.assertTrue(any(hazards.segment_hits_box((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), box)
                                for h in hazards.TRAIN_LINK_HEIGHTS for box in hazards.train_boxes(BIOLAB, self.now)))
        # the rest of the map stays joined up
        self.assertGreaterEqual(self.parts(blocked)[0], 520)

    def test_open_again_once_it_has_gone(self):
        self.run_at(104.0)
        self.assertEqual(hazards.train_blocked_links(BIOLAB, self.nodes, self.edges, self.now), set())

    def test_a_bot_whose_path_crosses_it_chooses_again(self):
        from sightline_dev import login_flow
        self.run_at(50.0)
        blocked = sorted(hazards.train_blocked_links(BIOLAB, self.nodes, self.edges, self.now))
        u, v = blocked[0]
        bots._NAV.clear()
        bots._NAV.update({"nodes": [list(n) for n in self.nodes], "edges": [list(e) for e in self.edges]})
        far = next(i for i, n in enumerate(self.nodes) if abs(n[0] - self.nodes[v][0]) > 3000)
        crossing = {"pos": list(self.nodes[u]), "path": [v], "last": self.now}
        elsewhere = {"pos": list(self.nodes[far]), "path": [far], "last": self.now}
        bots._STATE["bots"] = {1: crossing, 2: elsewhere}
        login_flow._train_tick_links.clear()
        self.assertEqual(login_flow._train_paths_tick(BIOLAB, self.now), 1)
        self.assertEqual(crossing["path"], [])
        self.assertEqual(elsewhere["path"], [far])
        # nothing new closed: nobody is sent again
        crossing["path"] = [v]
        self.assertEqual(login_flow._train_paths_tick(BIOLAB, self.now), 0)


if __name__ == "__main__":
    unittest.main()
