# SPDX-License-Identifier: AGPL-3.0-only
"""Dam's lifts carry the bots on them (Dec 17; hazards.gate_ride, match setting "bot_lift_ride"). A lift point stayed at the floor until the lift had
stopped at the top, then jumped up, and dropped to the floor the moment the lift was sent down. Now a moving lift's
points are on the way (official riders: up from 1 s to 7 s after the button, down from 2 s to 8 s), and nobody steps
on or off a moving lift."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import hazards as hz  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

DAM = 1009


def gate_event(gate=1, up=True):
    name = b"run_ani_t_gate%d_anma1" % gate
    return b"\x98" + bytes([len(name)]) + name + bytes(21) + bytes([0 if up else 1]) + bytes(10)


class _Lift(unittest.TestCase):
    def setUp(self):
        hz.reset(DAM)
        self.addCleanup(hz.reset, None)
        nodes = hz.GATE_LIFTS[DAM]["nodes"]
        # a gate-1 lift point with a floor under it, high enough to tell the heights apart
        self.low = next(n for n in nodes if n[4] == 1 and n[3] is not None and n[2] - n[3] > 200)
        x, z, yu, yd, _g = self.low
        self.yu, self.yd = float(yu), float(yd)
        # 0: the lift point; 1: a fixed point beside it on the floor; 2: a fixed point up top
        self.nodes = [[x, yu, z], [x, yd, z + 200], [x + 300, yu, z]]
        self.edges = [[1, 2], [0], [0]]

    def press(self, up, at):
        hz.on_sent(DAM, [gate_event(1, up)], now=at, switches_only=True)

    def h(self, now, ride=True):
        return hz.lift_node_heights(DAM, self.nodes, now=now, ride=ride)[0]


class LiftRide(_Lift):
    def test_rises_with_the_lift(self):
        self.press(True, 100.0)
        self.assertEqual(self.h(100.5), self.yd)                     # not moving yet
        self.assertAlmostEqual(self.h(104.0), (self.yd + self.yu) / 2, places=3)
        self.assertEqual(self.h(108.0), self.yu)                     # at the top, the lift still settling
        self.assertEqual(self.h(110.0), self.yu)                     # stopped (gate_up)
        self.assertLess(self.h(102.0), self.h(103.0))

    def test_goes_down_with_the_lift(self):
        self.press(True, 100.0)
        self.press(False, 200.0)
        self.assertEqual(self.h(201.5), self.yu)                     # still up there
        self.assertAlmostEqual(self.h(205.0), (self.yd + self.yu) / 2, places=3)
        self.assertEqual(self.h(208.5), self.yd)
        self.assertEqual(self.h(220.0), self.yd)

    def test_off_is_as_before(self):
        self.press(True, 100.0)
        self.assertEqual(self.h(104.0, ride=False), self.yd)         # the floor until it stopped
        self.assertEqual(self.h(110.0, ride=False), self.yu)
        self.press(False, 200.0)
        self.assertEqual(self.h(201.0, ride=False), self.yd)         # the floor at once

    def test_nobody_steps_on_or_off_a_moving_lift(self):
        self.assertNotIn((0, 1), hz.lift_blocked_links(DAM, self.nodes, self.edges, now=50.0, ride=True))
        self.press(True, 100.0)
        moving = hz.lift_blocked_links(DAM, self.nodes, self.edges, now=104.0, ride=True)
        self.assertIn((0, 1), moving)
        self.assertIn((1, 0), moving)
        self.assertIn((0, 2), moving)
        self.assertEqual(hz.lift_blocked_links(DAM, self.nodes, self.edges, now=110.0, ride=True), set())
        # without ride, a rising lift's point keeps the lowered rules: the floor beside it is open
        self.assertNotIn((0, 1), hz.lift_blocked_links(DAM, self.nodes, self.edges, now=104.0))

    def test_the_other_gate_doesnt_move_it(self):
        hz.on_sent(DAM, [gate_event(2, True)], now=100.0, switches_only=True)
        self.assertEqual(self.h(104.0), self.yd)


class LiftRideSetting(_Lift):
    """login_flow's hooks: the setting is on unless set false, and a bot on the point rides with it."""

    def setUp(self):
        super().setUp()
        self.saved_nav = dict(bots._NAV)
        self.addCleanup(self._restore)
        bots.set_nav({"nodes": [list(n) for n in self.nodes], "edges": [list(e) for e in self.edges]})

    def _restore(self):
        bots.set_nav(self.saved_nav or None)

    def run_hook(self, settings, now):
        clock = mock.Mock(monotonic=lambda: now)
        with mock.patch.object(lf, "match_settings", lambda: settings), \
                mock.patch.object(lf, "current_map", lambda: DAM), mock.patch.object(hz, "time", clock):
            return lf._nav_heights_now(), lf._links_through_whole_glass()

    def test_on_by_default(self):
        self.press(True, 100.0)
        heights, blocked = self.run_hook({}, 104.0)
        self.assertAlmostEqual(heights[0], (self.yd + self.yu) / 2, places=3)
        self.assertIn((0, 1), blocked)

    def test_false_is_as_before(self):
        self.press(True, 100.0)
        heights, blocked = self.run_hook({"bot_lift_ride": False}, 104.0)
        self.assertEqual(heights[0], self.yd)
        self.assertNotIn((0, 1), blocked)

    def test_a_bot_on_the_point_rides_up(self):
        bot = {"pos": [self.nodes[0][0], self.yd, self.nodes[0][2]], "hp": 100}
        saved_bots = bots._STATE.get("bots")
        saved_hook = bots._STATE.get("nav_heights_hook")
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        self.addCleanup(bots._STATE.__setitem__, "nav_heights_hook", saved_hook)
        bots._STATE["bots"] = {0x7001: bot}
        self.press(True, 100.0)
        seen = []
        for k in range(0, 101):
            now = 100.0 + k * 0.1
            heights, _b = self.run_hook({}, now)
            bots._STATE["nav_heights_hook"] = lambda h=heights: h
            bots._sync_nav_heights()
            seen.append(bot["pos"][1])
        self.assertEqual(seen[0], self.yd)
        self.assertEqual(seen[-1], self.yu)                          # carried all the way up
        self.assertTrue(all(b - a <= 15.0 for a, b in zip(seen, seen[1:])))    # no jump


if __name__ == "__main__":
    unittest.main()
