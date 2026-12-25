# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's lock gates as walls for the bots' eyes (Nov 30: bots see through the metal barricade between
the swing bridge and the rest of the map; tools/oceanfront_gates.py, hazards.GATES)."""
from pathlib import Path
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
sys.path.insert(0, str(ROOT.parent))

from sightline_dev import hazards, sight3d  # noqa: E402

START = 1000.0
# across the east gates' line (x ~2281-2915), at head height, from the canal's east end to the west
THROUGH_EAST = ((3200.0, 300.0, -100.0), (1900.0, 300.0, -100.0))


class Gates(unittest.TestCase):
    def setUp(self):
        self.saved = dict(hazards._S)
        self.addCleanup(self._restore)
        hazards.reset(1007)
        hazards._ship_sent(1007, {hazards.SHIPS[1007]["start"]}, START)

    def _restore(self):
        hazards._S.clear()
        hazards._S.update(self.saved)

    def test_grids_are_there(self):
        for name in hazards.GATES[1007]:
            self.assertTrue(os.path.isfile(os.path.join(sight3d.SIGHT_DIR, name + ".bin")), name)
            self.assertIsNotNone(sight3d.part_for(name), name)

    def _names(self, t):
        got = {id(g) for g in hazards.gate_walls(1007, START + t)}
        return {n for n in hazards.GATES[1007] if id(sight3d.part_for(n)) in got}

    def test_poses_by_time(self):
        self.assertEqual(self._names(10.0), {"oceanfront_gate_1_closed", "oceanfront_gate_2_closed",
                                             "oceanfront_gate_3_up", "oceanfront_gate_4_closed",
                                             "oceanfront_gate_5_closed"})
        self.assertEqual(self._names(29.0), {"oceanfront_gate_4_closed", "oceanfront_gate_5_closed"})  # moving
        self.assertEqual(self._names(50.0), {"oceanfront_gate_1_open", "oceanfront_gate_2_open",
                                             "oceanfront_gate_4_closed", "oceanfront_gate_5_closed"})
        self.assertEqual(self._names(300.0), {"oceanfront_gate_1_closed", "oceanfront_gate_2_closed",
                                              "oceanfront_gate_3_up", "oceanfront_gate_4_open",
                                              "oceanfront_gate_5_open"})

    def test_closed_east_gates_block_and_open_ones_dont(self):
        def blocked(t):
            return any(not g.clear(*THROUGH_EAST) for g in hazards.blockers(1007, START + t))
        self.assertTrue(blocked(300.0))
        self.assertFalse(any(not g.clear(*THROUGH_EAST) for g in hazards.blockers(1007, START + 300.0,
                                                                                    gate_walls_on=False)))

    @unittest.skipUnless((ROOT / "map_nav.json").exists(), "no map_nav.json")
    def test_paths_through_a_standing_gate_close(self):
        # Dec 5, a player: bots walked through the gates by the little bridge as the ship came in
        import json
        nav = json.loads((ROOT / "map_nav.json").read_text())["oceanfront"]
        nodes, edges = nav["nodes"], nav["edges"]
        closed = hazards.gate_blocked_links(1007, nodes, edges, START + 10.0)
        swung = hazards.gate_blocked_links(1007, nodes, edges, START + 50.0)
        self.assertTrue(closed)
        self.assertTrue(swung)
        self.assertNotEqual(closed, swung)                      # the gates stand elsewhere when open
        self.assertEqual(hazards.gate_blocked_links(1007, nodes, edges, START + 29.0), set())   # moving
        for u, v in closed:
            self.assertIn((v, u), closed)
        self.assertEqual(hazards.gate_blocked_links(1001, nodes, edges, START + 10.0), set())

    def test_nothing_before_the_round_or_elsewhere(self):
        hazards.reset(1007)
        self.assertEqual(hazards.gate_walls(1007, START + 300.0), [])
        self.assertEqual(hazards.gate_walls(1001, START + 300.0), [])


if __name__ == "__main__":
    unittest.main()
