# SPDX-License-Identifier: AGPL-3.0-only
"""Outpost's fallen wind tower as a ramp (Dec 18; the sweep's 13 no-floor points at
(1615, 388, 2046)). Official players walked down the fallen middle segment from a roof (y ~610) to the street, so
the bots' path points run along it; before the storm's end those points hang in the air. Their links stay closed
until the segment is down (hazards.fan_blocked_links, "bot_fan_paths", default off)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import hazards, sight3d  # noqa: E402

OUTPOST = 1011
GRID = sight3d.read(str(Path(__file__).resolve().parents[1] / "sightline_dev" / "map_sight" / "outpost.bin"))
# 0, 1: on the fallen segment (no floor under them); 2: the roof it lies on; 3: the street far from it
NODES = [[1553.0, 479.0, 1985.0], [1289.0, 649.0, 2117.0], [1070.0, 637.0, 2262.0], [-2000.0, 100.0, -2000.0]]
EDGES = [[1], [0, 2], [1], []]


def boom() -> bytes:
    n = hazards.FAN_EVENT
    return b"\x98" + bytes([len(n)]) + n + bytes(40)


class FanPaths(unittest.TestCase):
    def setUp(self):
        hazards._fan_cache.clear()
        self.addCleanup(hazards.reset, None)
        hazards.reset(OUTPOST)

    def test_the_ramps_points(self):
        self.assertEqual(set(hazards.fan_nodes(OUTPOST, NODES, GRID)), {0, 1})
        self.assertEqual(hazards.fan_nodes(1001, NODES, GRID), {})

    def test_closed_until_the_segment_is_down(self):
        closed = hazards.fan_blocked_links(OUTPOST, NODES, EDGES, GRID, now=100.0)
        self.assertEqual(closed, {(0, 1), (1, 0), (1, 2), (2, 1)})            # the roof's link onto it too
        hazards.on_sent(OUTPOST, [boom()], now=200.0)
        self.assertTrue(hazards.fan_blocked_links(OUTPOST, NODES, EDGES, GRID, now=203.0))    # still falling
        self.assertEqual(hazards.fan_blocked_links(OUTPOST, NODES, EDGES, GRID, now=205.2), set())

    def test_a_new_match_closes_them_again(self):
        hazards.on_sent(OUTPOST, [boom()], now=200.0)
        hazards.reset(OUTPOST)
        self.assertTrue(hazards.fan_blocked_links(OUTPOST, NODES, EDGES, GRID, now=300.0))


class InTheServer(unittest.TestCase):
    def test_off_unless_set(self):
        from sightline_dev import login_flow as lf, bots
        hazards._fan_cache.clear()
        self.addCleanup(hazards.reset, None)
        hazards.reset(OUTPOST)
        saved = (dict(bots._NAV), bots._STATE.get("sight3d"))
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved[0]),
                                 bots._STATE.__setitem__("sight3d", saved[1])))
        bots._NAV.update(nodes=NODES, edges=EDGES)
        bots._STATE["sight3d"] = GRID
        with mock.patch.object(lf, "current_map", lambda: OUTPOST):
            with mock.patch.object(lf, "match_settings", lambda: {}):
                self.assertNotIn((0, 1), lf._links_through_whole_glass())
            with mock.patch.object(lf, "match_settings", lambda: {"bot_fan_paths": True}):
                self.assertIn((0, 1), lf._links_through_whole_glass())


if __name__ == "__main__":
    unittest.main()
