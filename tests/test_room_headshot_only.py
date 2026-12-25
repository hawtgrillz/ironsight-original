# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's Head shot only ("Set the game as head shot only mode", Nov 26): a gun's bullet does damage only on the head, for players and bots alike; knives,
grenades and the like still hurt anywhere. Bots go for the head in such a room."""
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

AK = 1            # bullet_ar
KNIFE = 240       # melee
CROSSBOW = 194    # arrow


class HeadshotOnly(unittest.TestCase):
    def setUp(self):
        had, old = "headshot_only" in bots._STATE, bots._STATE.get("headshot_only")

        def restore():
            if had:
                bots._STATE["headshot_only"] = old
            else:
                bots._STATE.pop("headshot_only", None)
        self.addCleanup(restore)

    def test_off_blocks_nothing(self):
        bots._STATE["headshot_only"] = False
        self.assertFalse(bots.headshot_only_blocks(AK, 2))

    def test_guns_need_the_head(self):
        bots._STATE["headshot_only"] = True
        self.assertFalse(bots.headshot_only_blocks(AK, 0))
        for part in range(1, 7):
            self.assertTrue(bots.headshot_only_blocks(AK, part))
        self.assertTrue(bots.headshot_only_blocks(CROSSBOW, 2))

    def test_knives_still_hurt_anywhere(self):
        bots._STATE["headshot_only"] = True
        self.assertFalse(bots.headshot_only_blocks(KNIFE, 2))
        self.assertFalse(bots.headshot_only_blocks(999999, 2))      # unknown weapon: not a gun

    def test_bots_aim_for_the_head(self):
        diff = {"damage": 10.0}
        wp = dict(bots.WEAPON_PROFILES["rifle"])
        rng = random.Random(7)
        with mock.patch("random.random", rng.random):
            bots._STATE["headshot_only"] = False
            off = sum(bots._bot_hit(diff, 500.0, wp)[1] == 0 for _ in range(4000)) / 4000
            bots._STATE["headshot_only"] = True
            on = sum(bots._bot_hit(diff, 500.0, wp)[1] == 0 for _ in range(4000)) / 4000
        self.assertLess(off, 0.12)
        self.assertGreater(on, 0.25)

    def test_carried_into_the_match_when_on(self):
        room = {"mode": 1, "headshot_only": 1}
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True, "room_headshot_only": True}):
            self.assertEqual(lf._room_times_asked(room), {"headshot_only": 1})
            self.assertIsNone(lf._room_times_asked({"mode": 1, "headshot_only": 0}))
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True}):
            self.assertIsNone(lf._room_times_asked(room))


if __name__ == "__main__":
    unittest.main()
