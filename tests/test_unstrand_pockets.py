# SPDX-License-Identifier: AGPL-3.0-only
"""Out of a small shut-in pocket of path points (Dec 18, Oceanfront; bots._unstrand,
match setting "bot_unstrand_pockets", off by default). Points 726-730 between the docked bow and the quay: lock gate 3
(77 s) and the ship close every link out, but each point keeps links to the other four, so a bot shut in there never
counted as stranded and stood there the rest of the round."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

# 0-2: a pocket (linked to each other; their links to 3 closed); 3-12: the rest of the map, a line of points
NODES = [[2100.0, 518.0, -600.0], [2110.0, 518.0, -500.0], [2280.0, 518.0, -500.0]] + \
        [[1700.0 - 100.0 * k, 530.0, -500.0] for k in range(10)]
EDGES = [[1, 3], [0, 2, 3], [1]] + [[k - 1, k + 1] for k in range(3, 13)]
EDGES[3] = [0, 1, 4]
EDGES[12] = [11]
CLOSED = {(0, 3), (3, 0), (1, 3), (3, 1)}


class UnstrandPockets(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("unstrand_pockets",)}
        self.nav = dict(bots._NAV)
        bots._NAV["nodes"] = [list(n) for n in NODES]
        bots._NAV["edges"] = [list(e) for e in EDGES]

    def tearDown(self):
        bots._STATE.update(self.saved)
        bots._NAV.clear()
        bots._NAV.update(self.nav)

    def run_for(self, here, on, closed=CLOSED, wait=True):
        bots._STATE["unstrand_pockets"] = on
        bot = {"pos": list(NODES[here])}
        with mock.patch.object(bots, "_blocked_links", return_value=set(closed)), \
                mock.patch.object(bots.time, "monotonic", return_value=100.0):
            bots._unstrand(bot, here, bots._NAV["nodes"])
        if wait:
            with mock.patch.object(bots, "_blocked_links", return_value=set(closed)), \
                    mock.patch.object(bots.time, "monotonic", return_value=100.0 + bots.STRANDED_SECONDS + 0.1):
                bots._unstrand(bot, here, bots._NAV["nodes"])
        return bot

    def test_reach(self):
        self.assertEqual(bots._open_reach(0, CLOSED, EDGES, bots.POCKET_MAX), {0, 1, 2})
        self.assertGreater(len(bots._open_reach(5, CLOSED, EDGES, bots.POCKET_MAX)), bots.POCKET_MAX)

    def test_off_stays_in_the_pocket(self):
        bot = self.run_for(1, False)
        self.assertEqual(bot["pos"], NODES[1])

    def test_on_steps_out_to_the_nearest_point_with_a_way_on(self):
        bot = self.run_for(1, True)
        self.assertEqual(bot["pos"], NODES[3])          # the nearest point outside the pocket that reaches more
        self.assertNotIn("stranded_at", bot)

    def test_on_waits_stranded_seconds_first(self):
        bot = self.run_for(1, True, wait=False)
        self.assertEqual(bot["pos"], NODES[1])
        self.assertIn("stranded_at", bot)

    def test_on_leaves_a_point_with_a_way_out_alone(self):
        bot = self.run_for(1, True, closed=set())       # nothing closed: the pocket's points reach the map
        self.assertEqual(bot["pos"], NODES[1])
        self.assertNotIn("stranded_at", bot)

    def test_every_link_closed_as_before(self):
        # (point 185's case: all its links closed) _unstrand moved it already, with the setting on or off
        closed = {(2, 1), (1, 2)}
        for on in (False, True):
            bot = self.run_for(2, on, closed=closed)
            self.assertNotEqual(bot["pos"], NODES[2])

    def test_setting_default_off(self):
        saved = bots._STATE.get("unstrand_pockets")
        try:
            bots.set_extras({})
            self.assertFalse(bots._STATE["unstrand_pockets"])
            bots.set_extras({"bot_unstrand_pockets": True})
            self.assertTrue(bots._STATE["unstrand_pockets"])
        finally:
            bots.set_extras({})
            bots._STATE["unstrand_pockets"] = saved


if __name__ == "__main__":
    unittest.main()
