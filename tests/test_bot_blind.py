# SPDX-License-Identifier: AGPL-3.0-only
"""Flash, stun and tear gas grenades blind the bots they catch (Nov 11)."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

PLAYER = 0x4B7
FLASH, STUN, FRAG = 228, 229, 220


class GrenadeBlind(BotCase):
    def setUp(self):
        super().setUp()
        bots.set_nav(None)
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, -3000], "team": 1, "t": time.monotonic(), "hp": 100}
        self.near = make_bot(0x2701, 0, (0, 0, 200))
        self.far = make_bot(0x2702, 0, (0, 0, 750))
        self.mate = make_bot(0x2703, 1, (0, 0, 200))
        bots._STATE["bots"] = {0x2701: self.near, 0x2702: self.far, 0x2703: self.mate}
        p = mock.patch.dict(bots._STATE, {"grenade_player_hook": None, "drone_blast_hook": None,
                                          "bot_grenade_blind": True})
        p.start()
        self.addCleanup(p.stop)

    def go_off(self, weapon):
        g = {"thrower": PLAYER, "weapon": weapon, "t": time.monotonic()}
        bots.explode_at(0x7100, (0.0, 0.0, 0.0), lambda msgs: None, g)
        return time.monotonic()

    def test_a_flash_blinds_the_enemy_bots_it_catches(self):
        self.near["target"] = PLAYER
        now = self.go_off(FLASH)
        self.assertGreater(self.near["stunned_until"], now + 3.5)          # up close: 4 s
        self.assertGreater(self.far["stunned_until"], now + 1.5)           # near the edge: less
        self.assertLess(self.far["stunned_until"], self.near["stunned_until"])
        self.assertIsNone(self.near["target"])
        self.assertNotIn("stunned_until", self.mate)                       # not a teammate

    def test_stun_too_a_frag_no(self):
        now = self.go_off(STUN)
        self.assertGreater(self.near["stunned_until"], now + 2.5)
        self.near.pop("stunned_until")
        self.go_off(FRAG)
        self.assertNotIn("stunned_until", self.near)

    def test_setting_off(self):
        bots._STATE["bot_grenade_blind"] = False
        self.go_off(FLASH)
        self.assertNotIn("stunned_until", self.near)


if __name__ == "__main__":
    unittest.main()
