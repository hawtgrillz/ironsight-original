# SPDX-License-Identifier: AGPL-3.0-only
"""Bots in the role modes carry the role block and hold its slot (Nov 8)."""

import os
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

bots = lf.bots
ENT = 0x0BAD0001
REPLAY = Path(_REPLAY_17)


def role_of(d):
    n = d["tail"][33]
    return d["tail"][34:34 + n], d["tail"][34 + n]


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RoleBots(unittest.TestCase):
    def setUp(self):
        self.saved_path = lf.REPLAY_PATH
        lf.REPLAY_PATH = str(REPLAY)
        self.saved_bots = dict(bots._STATE.get("bots", {}))
        self.saved_prof = bots._STATE.get("weapon_profile")
        self.saved_ms = lf.match_settings
        lf.match_settings = lambda: {}
        bots._STATE["bots"] = {}
        d = lf._recorded_block()
        d = dict(d, weapons=list(d["weapons"]))
        d["weapons"][0] = [(194, 0xFFFF, 0), 1, [None] * 5]     # arm_bots: the crossbow in slot 0
        self.block = lf.build_loadout_block(d)
        bots._STATE["bots"][ENT] = {"id": 0x7F000001, "block": self.block, "af": None, "ent_at": None, "hp": 100.0,
                                    "team": 0, "pos": [0.0, 0.0, 0.0]}

    def tearDown(self):
        lf.REPLAY_PATH = self.saved_path
        bots._STATE["bots"] = self.saved_bots
        bots._STATE["weapon_profile"] = self.saved_prof
        lf.match_settings = self.saved_ms

    def parsed(self):
        return lf.parse_loadout_block(bots._STATE["bots"][ENT]["block"], 0)[0]

    def test_crossbow_bots_hold_slot_1(self):
        bots.set_weapon_profile("crossbow")
        self.assertEqual(lf._role_bots(65), 1)
        d = self.parsed()
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(d["weapons"][1][0][0], 194)
        self.assertEqual(role_of(d), (b"crossbow_player", 1))
        self.assertEqual(bots._STATE["bots"][ENT]["hold_slot"], 1)

    def test_a_respawn_keeps_it(self):
        bots.set_weapon_profile("crossbow")
        lf._role_bots(65)
        out = bots.resurrect(ENT)
        new = next(e for e in bots._STATE["bots"])
        self.assertEqual(bots._STATE["bots"][new]["hold_slot"], 1)
        change = [m for m in out if m[:1] == b"\x85"]
        self.assertTrue(change)
        self.assertEqual(change[0][5], 1)                      # ChangeWeapon 85 <entity> 01
        d = lf.parse_loadout_block(bots._STATE["bots"][new]["block"], 0)[0]
        self.assertEqual(role_of(d), (b"crossbow_player", 1))

    def test_rocketman_and_snowball(self):
        for mode, prof, slot, gun in ((62, "rocket", 1, 249), (69, "snowball", 2, 252)):
            bots.set_weapon_profile(prof)
            lf._role_bots(mode)
            d = self.parsed()
            self.assertEqual(d["weapons"][slot][0][0], gun)
            self.assertEqual(bots._STATE["bots"][ENT]["hold_slot"], slot)

    def test_boxing_bots_box(self):
        """Nov 13, a player's report. Boxing shares Melee's weapon profile; the profile alone gave
        its bots Melee's block."""
        saved = (bots._STATE.get("role_mode"), bots._STATE.get("role_knife"))
        self.addCleanup(lambda: (bots._STATE.__setitem__("role_mode", saved[0]),
                                 bots._STATE.__setitem__("role_knife", saved[1])))
        bots.set_weapon_profile("melee")
        self.assertEqual(lf._role_bots(52), 1)
        d = self.parsed()
        self.assertEqual([i for i, w in enumerate(d["weapons"]) if w and i != 9], [4])
        self.assertEqual(d["weapons"][4][0][0], 0)                # the FIST
        self.assertEqual(role_of(d), (b"boxing_player", 4))
        bots._STATE["role_knife"] = lf.ROLE_KNIFE.get(52)
        self.assertEqual(bots._knife_weapon(ENT), 0)             # its swings are the fist's
        # and Melee itself still gets Melee's
        bots._STATE["bots"][ENT]["block"] = self.block
        lf._role_bots(25)
        d = self.parsed()
        self.assertEqual(role_of(d)[0], b"knife_player")

    def test_firefly_war_bots_carry_the_python(self):
        """Nov 13, a player: a report (fire_fly_war_player: the Python held)."""
        bots.set_weapon_profile(lf.BOT_WEAPON_PROFILE[47])
        self.assertEqual(bots._profile()["weapon"], 184)
        self.assertEqual(lf._role_bots(47), 1)
        d = self.parsed()
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(d["weapons"][1][0][0], 184)
        self.assertEqual(role_of(d), (b"fire_fly_war_player", 1))
        self.assertEqual(bots._STATE["bots"][ENT]["hold_slot"], 1)

    def test_other_modes_untouched(self):
        bots.set_weapon_profile("sniper")
        self.assertEqual(lf._role_bots(61), 0)
        self.assertEqual(bots._STATE["bots"][ENT]["block"], self.block)
        self.assertIsNone(lf._role_life(ENT, self.block, None))

    def test_bots_never_run_low(self):
        saved = bots._STATE.get("bot_unlimited_ammo")
        self.addCleanup(bots._STATE.__setitem__, "bot_unlimited_ammo", saved)
        bots.set_weapon_profile("rocket")
        lf._role_bots(62)
        self.assertTrue(bots._STATE["bot_unlimited_ammo"])
        bot = {"reserve": 3}
        self.assertEqual(bots._bot_reload(ENT, bot, 1, 0.0, []), 1)
        self.assertEqual(bot["reserve"], 3)
        lf._role_bots(1)                                       # TDM: as before
        self.assertFalse(bots._STATE["bot_unlimited_ammo"])
        self.assertEqual(bots._bot_reload(ENT, bot, 1, 0.0, []), 1)
        self.assertEqual(bot["reserve"], 2)

    def test_snowball_bots_dont_reload(self):
        """Nov 12, a player's report: after each
        throw the next ball is in hand, no reload shown; other guns reload."""
        saved = bots._STATE.get("bot_snowball_reload")
        self.addCleanup(bots._STATE.__setitem__, "bot_snowball_reload", saved)
        bots._STATE["bot_snowball_reload"] = False
        bot, out = {"reserve": 5}, []
        left, mag = bots._empty_mag(ENT, bot, bots.WEAPON_PROFILES["snowball"], 10.0, out)
        self.assertEqual((left, mag), (0, 1))
        self.assertEqual(out, [])                               # no reload sub action
        self.assertNotIn("reload_done", bot)
        self.assertTrue(10.8 <= bot["next_shot"] <= 11.4)      # the throw pause, not a reload
        left, mag = bots._empty_mag(ENT, bot, bots.WEAPON_PROFILES["rocket"], 10.0, out)
        self.assertIn("reload_done", bot)
        bots._STATE["bot_snowball_reload"] = True               # as before
        bot = {"reserve": 5}
        bots._empty_mag(ENT, bot, bots.WEAPON_PROFILES["snowball"], 10.0, [])
        self.assertIn("reload_done", bot)

    def test_switched_off(self):
        lf.match_settings = lambda: {"bot_role_blocks": False}
        bots.set_weapon_profile("crossbow")
        self.assertEqual(lf._role_bots(65), 0)


if __name__ == "__main__":
    unittest.main()
