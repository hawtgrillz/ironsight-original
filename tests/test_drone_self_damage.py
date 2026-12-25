# SPDX-License-Identifier: AGPL-3.0-only
"""A Crawler, Firefly, Blade or Striker blast hurts its own owner too, as a
grenade hurts its thrower (official self-kills: 17, 29, 19 and 4 in 400
recordings); Zeus / Hellbird / Hydra shells still spare the owner (none)."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

OWNER = 0x4B1


class DroneSelfDamage(BotCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.saved_hook = bots._STATE.get("grenade_player_hook")
        bots._STATE["grenade_player_hook"] = lambda *a, **k: (self.calls.append(k), [])[1]
        bots._PLAYERS[OWNER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}

    def tearDown(self):
        bots._STATE["grenade_player_hook"] = self.saved_hook
        super().tearDown()

    def test_kamikaze_drones_hurt_their_owner(self):
        for gun in (9102, 9105, 9111):
            self.calls.clear()
            bots.drone_blast(OWNER, gun, 0x9301, (0.0, 0.0, 0.0), lambda m: None)
            self.assertTrue(self.calls[0].get("hurt_thrower"), gun)

    def test_striker_bombs_hurt_their_caller(self):
        # the planes' missiles (9b 9114) count as the Striker's gun, 9110
        saved = bots.drone_shooter
        bots.drone_shooter = lambda ent: (OWNER, 0x9303) if ent == 0x9303 else (None, None)
        try:
            throw = b"\x9b\x00" + bots.struct.pack("<IH", 0x9303, 9114) + bytes(52) + bots.struct.pack("<I", 3000)
            bots.on_throw(throw, lambda m: None, OWNER)
        finally:
            bots.drone_shooter = saved
        obj = max(k for k, g in bots._GRENADES.items() if g.get("via") == 0x9303)
        self.assertEqual(bots._GRENADES[obj]["weapon"], 9110)
        bots.explode_at(obj, (0.0, 0.0, 0.0), lambda m: None)
        self.assertTrue(self.calls[0].get("hurt_thrower"))

    def test_shells_spare_their_owner(self):
        bots._GRENADES[0x7301] = {"thrower": OWNER, "weapon": 9106, "t": time.monotonic(), "via": 0x9302, "shell": True}
        bots.explode_at(0x7301, (0.0, 0.0, 0.0), lambda m: None)
        self.assertFalse(self.calls[0].get("hurt_thrower"))

    def test_grenades_unchanged(self):
        bots._GRENADES[0x7302] = {"thrower": OWNER, "weapon": 220, "t": time.monotonic()}
        bots.explode_at(0x7302, (0.0, 0.0, 0.0), lambda m: None)
        self.assertNotIn("hurt_thrower", self.calls[0])      # the hook's default: the thrower is hurt


if __name__ == "__main__":
    unittest.main()
