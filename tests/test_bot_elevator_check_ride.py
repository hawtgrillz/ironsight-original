# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's elevator ride needs the car at the far stop when its doors open (Nov 22: bots stuck in
Island's elevator). Trial "bot_elevator_check_ride"."""
import unittest

from sightline_dev import bots


class ElevatorCheckRide(unittest.TestCase):
    def setUp(self):
        keys = ("elevators", "elevator_state_hook", "elevator_check_ride", "elevator_closed", "elevator_log_hook")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        self.nodes = [[0.0, 0.0, 0.0], [0.0, 800.0, 0.0], [300.0, 0.0, 0.0], [300.0, 800.0, 0.0]]
        self.cfg = {"name": "elev_test", "b": 0, "t": 1, "bx_node": 2, "tx_node": 3,
                    "up_open": 5.0, "down_open": 5.0, "up_ride": (1.0, 4.0), "down_ride": (1.0, 4.0)}
        bots._STATE["elevators"] = [self.cfg]
        bots._STATE["elevator_closed"] = {}
        self.logged = []
        bots._STATE["elevator_log_hook"] = lambda **kw: self.logged.append(kw)

    def _bot(self):
        return {"pos": [0.0, 400.0, 0.0], "path": [1, 3], "elev": {"to": 1, "way": "up", "t0": 0.0}}

    def test_car_never_went(self):
        bots._STATE["elevator_check_ride"] = True
        bots._STATE["elevator_state_hook"] = lambda cfg: {"level": "bottom", "moving": False, "dir": None, "t0": None}
        bot = self._bot()
        self.assertTrue(bots._elevator_step(bot, self.nodes, 6.0))
        self.assertEqual(bot["pos"][1], 0.0)
        self.assertEqual(bot["path"], [])
        self.assertNotIn("elev", bot)
        self.assertIn("elev_test", bots._STATE["elevator_closed"])
        self.assertEqual(self.logged[0]["what"], "no_ride")

    def test_car_arrived(self):
        bots._STATE["elevator_check_ride"] = True
        bots._STATE["elevator_state_hook"] = lambda cfg: {"level": "top", "moving": False, "dir": None, "t0": None}
        bot = self._bot()
        bots._elevator_step(bot, self.nodes, 6.0)
        self.assertEqual(bot["pos"][1], 800.0)
        self.assertEqual(bot["path"], [3])

    def test_off_as_before(self):
        bots._STATE["elevator_check_ride"] = False
        bots._STATE["elevator_state_hook"] = lambda cfg: {"level": "bottom", "moving": False, "dir": None, "t0": None}
        bot = self._bot()
        bots._elevator_step(bot, self.nodes, 6.0)
        self.assertEqual(bot["pos"][1], 800.0)


if __name__ == "__main__":
    unittest.main()
