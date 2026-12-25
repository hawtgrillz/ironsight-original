# SPDX-License-Identifier: AGPL-3.0-only
"""Bots and Dam's crane platforms (Nov 5: when the crane has
swung its platform away, bots still walked across where it parks): the path
points official players stood on only at some points of the crane cycle are
closed at the others (crane_cells.json, hazards.crane_blocked_links)."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
DAM = 1009
START = 5000.0


def run_msg(direction: int) -> bytes:
    name = b"run_ani_sw_crane1ama1"
    body = bytes.fromhex("00000000c0463440249096a4060000000000000000") + bytes([direction]) + bytes(18)
    return b"\x98" + bytes([len(name)]) + name + body


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "crane_cells.json").exists(), "no Dam data")
class DamCranes(unittest.TestCase):
    def setUp(self):
        self.saved_s = dict(hazards._S)
        nav = json.loads((ROOT / "map_nav.json").read_text())["dam"]
        self.nodes = [list(n) for n in nav["nodes"]]
        self.edges = [list(e) for e in nav["edges"]]
        hazards._crane_cache.clear()
        hazards.reset(DAM)

    def tearDown(self):
        hazards._S.clear()
        hazards._S.update(self.saved_s)
        hazards._crane_cache.clear()

    def blocked(self, t):
        return hazards.crane_blocked_links(DAM, self.nodes, self.edges, now=START + t)

    def test_the_platform_points(self):
        shut = hazards.crane_nodes(DAM, self.nodes)
        self.assertGreaterEqual(len(shut), 40)
        for i in shut:                                 # by the gate, at the catwalks' level
            x, y, z = self.nodes[i]
            self.assertTrue(-5000 <= x <= -1500 and -50 <= y <= 700, self.nodes[i])

    def test_they_open_and_close_with_the_cycle(self):
        shut = hazards.crane_nodes(DAM, self.nodes)
        hazards.on_sent(DAM, [run_msg(0)], now=START)
        for half, direction in ((0.0, 0), (22.0, 1)):
            if direction:
                hazards.on_sent(DAM, [run_msg(1)], now=START + 22.0)
            for s in range(0, 22, 2):
                b = int((half + s) // 2)
                lb = hazards.crane_link_bins(DAM, self.nodes, self.edges)
                want = {(a, c) for (u, v), bins in lb.items() if b in bins for a, c in ((u, v), (v, u))}
                bl = self.blocked(half + s + 1.0)
                self.assertEqual(bl, want, b)
                on_points = {(i, v) for i, bins in shut.items() if b in bins for v in self.edges[i]}
                self.assertLessEqual(on_points, bl)          # every link of a closed point
        # some open, some closed at any one time: not all of them at once
        hazards.on_sent(DAM, [run_msg(0)], now=START + 44.0)
        bl = self.blocked(44.0 + 13.0)
        n_closed = sum(1 for i in shut if any((i, v) in bl for v in self.edges[i]))
        self.assertTrue(0 < n_closed < len(shut))

    def test_before_the_first_run(self):
        b = hazards.crane_bin(DAM, now=START)
        self.assertEqual(b, 21)                        # the cycle's last bin: the first run is a 0

    def test_no_run_for_too_long_closes_them_all(self):
        hazards.on_sent(DAM, [run_msg(0)], now=START)
        self.assertIsNone(hazards.crane_bin(DAM, now=START + 60.0))
        bl = self.blocked(60.0)
        for i in hazards.crane_nodes(DAM, self.nodes):
            for v in self.edges[i]:
                self.assertIn((i, v), bl)
        self.assertEqual(len(bl), 2 * len(hazards.crane_link_bins(DAM, self.nodes, self.edges)))

    def test_the_same_run_twice_is_one(self):
        hazards.on_sent(DAM, [run_msg(0)], now=START)
        hazards.on_sent(DAM, [run_msg(0)], now=START + 1.0)     # the ambient tick and the broadcast
        self.assertEqual(hazards._S["crane"]["t"], START)

    def test_other_maps(self):
        self.assertEqual(hazards.crane_blocked_links(1007, self.nodes, self.edges, now=START), set())
        self.assertIsNone(hazards.crane_bin(1007, now=START))

    def test_bots_on_their_way_choose_again(self):
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {"crane_closed_maps": []}       # the cycle, as before Nov 9
        self.addCleanup(bots.set_nav, None)
        bots.set_nav({"nodes": self.nodes, "edges": self.edges})
        lf._crane_tick_bin.clear()
        hazards.on_sent(DAM, [run_msg(0)], now=START)
        shut = hazards.crane_nodes(DAM, self.nodes)
        t = next(s + 0.5 for s in range(0, 22, 2)
                 if any(int(s // 2) in b for b in shut.values()))
        i = next(i for i, b in shut.items() if int((t - 0.5) // 2) in b)
        u, v = i, self.edges[i][0]
        self.addCleanup(bots._STATE["bots"].clear)
        bots._STATE["bots"][0x7101] = {"pos": list(self.nodes[u]), "path": [v]}
        self.assertEqual(lf._crane_paths_tick(DAM, now=START + t), 1)
        self.assertEqual(bots._STATE["bots"][0x7101]["path"], [])
        self.assertEqual(lf._crane_paths_tick(DAM, now=START + t), 0)     # the same bin: nothing new

    def test_closed_for_good_by_default(self):
        # Nov 9, a player's report
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        self.assertTrue(lf._crane_always_closed(DAM))
        self.assertFalse(lf._crane_always_closed(TITAN))
        everything = 2 * len(hazards.crane_link_bins(DAM, self.nodes, self.edges))
        hazards.on_sent(DAM, [run_msg(0)], now=START)
        for t in (1.0, 13.0, 21.0):
            self.assertLess(len(self.blocked(t)), everything)              # the cycle alone
            got = hazards.crane_blocked_links(DAM, self.nodes, self.edges, now=START + t, always=True)
            self.assertEqual(len(got), everything)
        lf.match_settings = lambda: {"crane_closed_maps": []}
        self.assertFalse(lf._crane_always_closed(DAM))


TITAN = 1001


def tower_msg() -> bytes:
    name = b"run_ani_t_m01ma1"
    return b"\x98" + bytes([len(name)]) + name + bytes(40)


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "crane_cells.json").exists(), "no Titan data")
class TitanTower(unittest.TestCase):
    """Titan's launch tower (a player)."""
    def setUp(self):
        self.saved_s = dict(hazards._S)
        nav = json.loads((ROOT / "map_nav.json").read_text())["titan"]
        self.nodes = [list(n) for n in nav["nodes"]]
        self.edges = [list(e) for e in nav["edges"]]
        hazards._crane_cache.clear()
        hazards.reset(TITAN)

    def tearDown(self):
        hazards._S.clear()
        hazards._S.update(self.saved_s)
        hazards._crane_cache.clear()

    def test_points_near_the_silo_follow_its_cycle(self):
        shut = hazards.crane_nodes(TITAN, self.nodes)
        self.assertTrue(shut)
        for i in shut:
            x, _y, z = self.nodes[i]
            self.assertLess(((x + 925) ** 2 + (z + 410) ** 2) ** 0.5, 2600)
        # and the links across the tower's cells, not only those of points in them
        lb = hazards.crane_link_bins(TITAN, self.nodes, self.edges)
        self.assertGreater(len(lb), sum(len(self.edges[i]) for i in shut) // 2)
        hazards.on_sent(TITAN, [tower_msg()], now=START)
        for s in range(0, 73, 2):
            b = hazards.crane_bin(TITAN, now=START + s + 1.0)
            self.assertEqual(b, s // 2)
            lb = hazards.crane_link_bins(TITAN, self.nodes, self.edges)
            want = {(a, c) for (u, v), bins in lb.items() if b in bins for a, c in ((u, v), (v, u))}
            self.assertEqual(hazards.crane_blocked_links(TITAN, self.nodes, self.edges, now=START + s + 1.0), want)
        hazards.on_sent(TITAN, [tower_msg()], now=START + 73.35)     # the next cycle, one way only
        self.assertEqual(hazards.crane_bin(TITAN, now=START + 74.0), 0)


if __name__ == "__main__":
    unittest.main()
