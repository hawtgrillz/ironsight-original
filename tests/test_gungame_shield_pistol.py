# SPDX-License-Identifier: AGPL-3.0-only
"""The shield level of Gun Game after a death (Dec 23): the shield's own handgun, never the player's Desert Eagle
("shield_pistol_own_deagle"), with which the game stood still until the next gun."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import gungame, login_flow as lf  # noqa: E402

SHIELD = [(209, 2016, 0), 0, []]
OWN = [(210, 2017, 0), 0, []]


class ShieldPistol(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(lf, "match_settings", lambda: {"shield_pistol_own_deagle": True}),
                  mock.patch.object(lf, "_shield_deagle_ref", lambda aid: (185, 2003, 0))):
            p.start()
            self.addCleanup(p.stop)
        self.block = {"weapons": [SHIELD] + [None] * 11 + [OWN]}

    def slot12(self, running):
        with mock.patch.object(gungame, "active", lambda: running), mock.patch.object(lf.gungame, "active", lambda: running):
            return lf._shield_deagle_block(self.block, 1)["weapons"][12][0][:2]

    def test_gun_game_keeps_the_shields_own(self):
        self.assertEqual(self.slot12(True), (210, 2017))

    def test_other_modes_as_before(self):
        self.assertEqual(self.slot12(False), (185, 2003))

    def test_the_level_brings_the_same_one_by_a_kill_and_in_a_new_life(self):
        w = {"base": 209, "item": 2016, "slot": 0, "mag": 0, "reserve": 0}
        given = gungame.give_msgs(7, w)[0]
        self.assertEqual((given[5], given[6:10]), (12, bytes.fromhex("d200e107")))
        with mock.patch.object(gungame, "weapon", lambda key: w), mock.patch.object(gungame, "remember_skins", lambda *a: None):
            d = gungame.apply_block({"weapons": [None] * 13}, 1)
        self.assertEqual(d["weapons"][12][0][:2], (210, 2017))


if __name__ == "__main__":
    unittest.main()
