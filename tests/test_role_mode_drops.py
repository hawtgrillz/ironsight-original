# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 16, a player (Melee): a report. In a role mode
(login_flow.ROLE_SLOTS: Melee, Crossbow, Rocketman, Boxing, ...) a dead character drops only what the mode's kit
holds, so a bot whose block kept its class rifle drops nothing in Melee ("role_mode_kit_drops_only")."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
ENT = 0x7E61
RIFLE, PISTOL = 5, 180


class RoleModeDrops(unittest.TestCase):
    def setUp(self):
        for name in ("parse_loadout_block", "match_settings"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        weapons = [[(RIFLE, 30071, 0x11), 1, [None] * 5], [(PISTOL, 31783, 0x22), 0, []]] + [None] * 11
        lf.parse_loadout_block = lambda block, at: ({"weapons": [list(w) if w else w for w in weapons]}, 0)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        bots._STATE["bots"][ENT] = {"block": b"x", "hold_slot": 0}
        self.addCleanup(bots._STATE["bots"].pop, ENT, None)
        old = bots._STATE.get("role_mode")
        self.addCleanup(bots._STATE.__setitem__, "role_mode", old)

    def test_melee_drops_nothing(self):
        bots._STATE["role_mode"] = lf.MELEE_MODE
        self.assertIsNone(lf._weapon_entry_of(ENT))

    def test_setting_off_drops_the_rifle(self):
        bots._STATE["role_mode"] = lf.MELEE_MODE
        self.settings["role_mode_kit_drops_only"] = False
        self.assertEqual(struct.unpack_from("<H", lf._weapon_entry_of(ENT), 0)[0], RIFLE)

    def test_a_normal_mode_drops_the_rifle(self):
        bots._STATE["role_mode"] = 1
        self.assertEqual(struct.unpack_from("<H", lf._weapon_entry_of(ENT), 0)[0], RIFLE)

    def test_melee_and_boxing_leave_no_ammo_refill(self):
        for mode in (lf.MELEE_MODE, 52):
            bots._STATE["role_mode"] = mode
            self.assertTrue(lf._cyborg_no_ammo_drop(ENT))
        self.settings["kit_mode_no_ammo_drops"] = False
        self.assertFalse(lf._cyborg_no_ammo_drop(ENT))
        bots._STATE["role_mode"] = 1
        self.settings.pop("kit_mode_no_ammo_drops")
        self.assertFalse(lf._cyborg_no_ammo_drop(ENT))

    def test_random_deathmatch_keeps_its_own_primary(self):
        bots._STATE["role_mode"] = 49
        self.assertEqual(struct.unpack_from("<H", lf._weapon_entry_of(ENT), 0)[0], RIFLE)


if __name__ == "__main__":
    unittest.main()
