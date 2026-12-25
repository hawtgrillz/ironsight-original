# SPDX-License-Identifier: AGPL-3.0-only
"""Resource Takeover's Bombers and drones (Nov 21): with
match_settings "takeover_bombers_hit_drones" a Bomber that has a drone as its target runs under
it and goes off once it is close enough; without it a drone is no business of a Bomber's, as before."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import bots  # noqa: E402


class BomberDrones(unittest.TestCase):
    def setUp(self):
        saved = bots._STATE.get("bomber_drones")
        self.addCleanup(bots._STATE.__setitem__, "bomber_drones", saved)
        self.blasts = []
        for name, fn in (("_bomber_blast", lambda ent, bot, now, tcp, shots, bc: self.blasts.append(ent) or 1),
                         ("_trigger", lambda *a, **k: None),
                         ("_melee_route", lambda bot, tpos: [list(tpos)])):
            p = mock.patch.object(bots, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.bot = {"pos": [0.0, 0.0, 0.0], "hp": 100.0}

    def go(self, tpos, kind="drone"):
        bots._bomber_go(0x7101, self.bot, kind, 0x9001, tpos, 100.0, [], [], lambda m: None)

    def test_off_a_drone_is_left_alone(self):
        bots._STATE["bomber_drones"] = False
        self.go([100.0, 300.0, 0.0])
        self.assertEqual(self.blasts, [])
        self.assertFalse(self.bot.get("push"))

    def test_on_it_runs_under_a_far_drone(self):
        bots._STATE["bomber_drones"] = True
        self.go([1500.0, 300.0, 0.0])
        self.assertEqual(self.blasts, [])
        self.assertTrue(self.bot.get("push"))
        self.assertEqual(self.bot["path"], [[1500.0, 300.0, 0.0]])

    def test_on_it_goes_off_under_a_near_drone(self):
        bots._STATE["bomber_drones"] = True
        self.go([150.0, 350.0, 0.0])
        self.assertEqual(self.blasts, [0x7101])

    def test_too_high_a_drone_only_draws_it_on(self):
        bots._STATE["bomber_drones"] = True
        self.go([100.0, 700.0, 0.0])
        self.assertEqual(self.blasts, [])

    def test_players_as_before(self):
        bots._STATE["bomber_drones"] = False
        self.go([150.0, 0.0, 0.0], kind="player")
        self.assertEqual(self.blasts, [0x7101])


if __name__ == "__main__":
    unittest.main()
