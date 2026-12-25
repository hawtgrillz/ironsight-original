# SPDX-License-Identifier: AGPL-3.0-only
"""Gun Game bots fire their level gun the way it fires (Nov 19): bots.bot_profile(bot, ent) takes the bot_gun_hook gun."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

L96A1, AK = 125, 1


class GunGameBotProfile(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("bot_gun_hook", "gg_bot_profile", "weapon_profile")}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        bots._STATE["weapon_profile"] = "rifle"
        bots._STATE["gg_bot_profile"] = True
        self.bot = {"gun": AK}

    def test_level_gun_sets_the_fire(self):
        bots._STATE["bot_gun_hook"] = lambda ent: L96A1
        wp = bots.bot_profile(self.bot, 0x2001)
        self.assertEqual(wp["weapon"], L96A1)
        self.assertEqual(wp["kind"], "sniper")
        self.assertEqual(wp["burst"], (1, 1))

    def test_outside_gun_game_the_class_gun(self):
        bots._STATE["bot_gun_hook"] = lambda ent: None
        self.assertEqual(bots.bot_profile(self.bot, 0x2001)["weapon"], AK)

    def test_switch_off(self):
        bots._STATE["bot_gun_hook"] = lambda ent: L96A1
        bots._STATE["gg_bot_profile"] = False
        self.assertEqual(bots.bot_profile(self.bot, 0x2001)["weapon"], AK)

    def test_without_the_entity_as_before(self):
        bots._STATE["bot_gun_hook"] = lambda ent: L96A1
        self.assertEqual(bots.bot_profile(self.bot)["weapon"], AK)


if __name__ == "__main__":
    unittest.main()
