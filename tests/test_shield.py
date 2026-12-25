# SPDX-License-Identifier: AGPL-3.0-only
"""The Ballistic Shield against bots' bullets (Oct 26)."""
import unittest

from sightline_dev import bots, login_flow


class ShieldBlocks(unittest.TestCase):
    def setUp(self):
        self.saved_hook = bots._STATE.get("holds_shield_hook")
        self.holding = True
        bots._STATE["holds_shield_hook"] = lambda e: self.holding
        # facing +z (yaw 0: forward is (-sin, cos))
        bots._PLAYERS[90001] = {"pos": (0, 0, 0), "yaw": 0, "hp": 100.0, "team": 1}

    def tearDown(self):
        bots._PLAYERS.pop(90001, None)
        bots._STATE["holds_shield_hook"] = self.saved_hook

    def test_front_chest_is_blocked(self):
        self.assertTrue(bots.shield_blocks(90001, (0, 0, 1000), 2, roll=0.0))
        self.assertTrue(bots.shield_blocks(90001, (-500, 0, 1000), 3, roll=0.5))    # 27 deg off

    def test_some_get_through(self):
        self.assertFalse(bots.shield_blocks(90001, (0, 0, 1000), 2, roll=0.9))

    def test_head_and_legs_show(self):
        self.assertFalse(bots.shield_blocks(90001, (0, 0, 1000), 0, roll=0.0))
        self.assertFalse(bots.shield_blocks(90001, (0, 0, 1000), 5, roll=0.0))

    def test_side_and_back_are_open(self):
        self.assertFalse(bots.shield_blocks(90001, (1000, 0, 0), 2, roll=0.0))
        self.assertFalse(bots.shield_blocks(90001, (0, 0, -1000), 2, roll=0.0))

    def test_the_yaw_turns_the_shield(self):
        # yaw 0x4000: facing (-1, 0)
        bots._PLAYERS[90001]["yaw"] = 0x4000
        self.assertTrue(bots.shield_blocks(90001, (-1000, 0, 0), 2, roll=0.0))
        self.assertFalse(bots.shield_blocks(90001, (0, 0, 1000), 2, roll=0.0))

    def test_only_with_the_shield_in_hand(self):
        self.holding = False
        self.assertFalse(bots.shield_blocks(90001, (0, 0, 1000), 2, roll=0.0))

    def test_hook_from_login_flow(self):
        self.assertIs(self.saved_hook, login_flow._holds_shield)

    def test_shield_in_hand_from_the_ammo_tracker(self):
        p = bots._PLAYERS[90001]
        p["ammo"] = {0: [209, 0, 0, 0, 0, 0], 1: [180, 0, 7, 21, 7, 28], 12: [210, 0, 7, 21, 7, 28]}
        p["ammo_slot"] = 0
        self.assertTrue(login_flow._holds_shield(90001))
        p["ammo_slot"] = 1
        self.assertFalse(login_flow._holds_shield(90001))
        p["ammo"] = {0: [29, 0, 30, 90, 30, 120]}
        p["ammo_slot"] = 0
        self.assertFalse(login_flow._holds_shield(90001))


class ShieldBlasts(unittest.TestCase):
    """Nov 1, a player: the shield takes a blast in front of it whole
    (official: never less damage, landed in full or not at all)."""
    def setUp(self):
        self.saved_hook = bots._STATE.get("holds_shield_hook")
        self.holding = True
        bots._STATE["holds_shield_hook"] = lambda e: self.holding
        bots._PLAYERS[90002] = {"pos": (0, 0, 0), "yaw": 0, "hp": 100.0, "team": 1}

    def tearDown(self):
        bots._PLAYERS.pop(90002, None)
        bots._STATE["holds_shield_hook"] = self.saved_hook

    def test_close_in_front_always_stopped(self):
        self.assertTrue(bots.shield_stops_blast(90002, (100, 0, 300), 320, roll=0.99))

    def test_further_or_wider_mostly_stopped(self):
        self.assertTrue(bots.shield_stops_blast(90002, (0, 0, 600), 600, roll=0.5))
        self.assertFalse(bots.shield_stops_blast(90002, (0, 0, 600), 600, roll=0.7))
        wide = (-500, 0, 500 * 0.6)        # ~59 degrees off
        self.assertTrue(bots.shield_stops_blast(90002, wide, 300, roll=0.4))
        self.assertFalse(bots.shield_stops_blast(90002, wide, 300, roll=0.5))

    def test_side_back_and_no_shield_unchanged(self):
        self.assertFalse(bots.shield_stops_blast(90002, (300, 0, 0), 300, roll=0.0))
        self.assertFalse(bots.shield_stops_blast(90002, (0, 0, -300), 300, roll=0.0))
        self.holding = False
        self.assertFalse(bots.shield_stops_blast(90002, (0, 0, 300), 300, roll=0.0))

    def test_blast_direction_points_at_the_blast(self):
        import struct
        msg = bots.grenade_attack(5, 6, 222, 7, (0.0, 100.0, 500.0), (0.0, 100.0, 0.0), 50.0, 500.0)
        u = struct.unpack_from("<3f", msg, 1 + 4 + 1 + 4 + 4 + 4 + 2 + 4 + 4 + 12)
        self.assertAlmostEqual(u[2], 1.0, places=4)       # body at z 0, blast at z 500


class ShieldAndFire(unittest.TestCase):
    """Nov 21 (a player): standing in an incendiary's fire with the shield held
    towards its middle took no damage. "shield_stops_fire": false lets the
    fire through; blasts are as before."""
    def setUp(self):
        self.saved_hook = bots._STATE.get("holds_shield_hook")
        bots._STATE["holds_shield_hook"] = lambda e: True
        bots._PLAYERS[90003] = {"pos": (0, 0, 0), "yaw": 0, "hp": 100.0, "team": 1}
        bots._FIRES[77001] = {"lit": 1.0, "at": (0.0, 0.0, 100.0)}
        self.saved_ms = login_flow.match_settings
        self.settings = {}
        login_flow.match_settings = lambda: dict(self.saved_ms(), **self.settings)

    def tearDown(self):
        bots._PLAYERS.pop(90003, None)
        bots._FIRES.pop(77001, None)
        bots._STATE["holds_shield_hook"] = self.saved_hook
        login_flow.match_settings = self.saved_ms

    def test_fire_as_before_by_default(self):
        self.assertTrue(login_flow._shield_takes_blast(90003, (0, 0, 100), 100, 77001))

    def test_fire_gets_through_with_the_trial(self):
        self.settings["shield_stops_fire"] = False
        self.assertFalse(login_flow._shield_takes_blast(90003, (0, 0, 100), 100, 77001))
        # a grenade's blast (not a lit fire) is still stopped
        self.assertTrue(login_flow._shield_takes_blast(90003, (0, 0, 100), 100, 12345))

    def test_shield_blasts_off(self):
        self.settings["shield_blasts"] = False
        self.assertFalse(login_flow._shield_takes_blast(90003, (0, 0, 100), 100, 12345))


if __name__ == "__main__":
    unittest.main()
