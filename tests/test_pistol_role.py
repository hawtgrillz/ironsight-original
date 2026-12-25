# SPDX-License-Identifier: AGPL-3.0-only
"""The pistol modes hand out the game's own pistol_player role (Dec 21; "pistol_own_sidearm": "role")."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import gungame, login_flow as lf  # noqa: E402

M1911, M9A1, GLOCK18C, DSR1, M320 = 180, 183, 213, 112, 193


class PistolRole(unittest.TestCase):
    """player_role.lua pistol_player: slot 0 none, 1 the loadout's pistol (held), 2 none, 3 a Flash Grenade, 4 none."""
    def setUp(self):
        self.settings = {"pistol_own_sidearm": "role"}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)

    def block(self, side):
        w = [[lf._gun_ref(DSR1), 1, [None] * 5], [lf._gun_ref(side), 1, [(57, 0, 0)] + [None] * 4] if side else None,
             [(225, 0xFFFF, 0), 0, []], [(230, 0xFFFF, 0), 0, []], [(197, 0xFFFF, 0), 0, []]] + [None] * 8
        return {"weapons": w, "tail": bytes(gungame.ROLE_AT) + b"\x00" + b"\x00" + b"\x07"}

    def test_the_role_in_every_pistol_mode(self):
        for mode in (64, 67, 68):
            d = lf._force_mode_weapon(self.block(M9A1), mode)
            w = d["weapons"]
            self.assertEqual([w[0], w[2], w[4]], [None, None, None])
            self.assertEqual((w[1][0][0], w[1][2][0]), (M9A1, (57, 0, 0)))          # its own, parts and all
            self.assertEqual(w[3][0][0], lf.FLASH_GRENADE_GUN)
            n = d["tail"][gungame.ROLE_AT]
            self.assertEqual(d["tail"][gungame.ROLE_AT + 1:gungame.ROLE_AT + 1 + n], b"pistol_player")
            self.assertEqual(d["tail"][gungame.ROLE_AT + 1 + n:], b"\x01\x07")       # slot 1 held, the rest as it was

    def test_any_pistol_stays_anything_else_gives_the_m1911(self):
        self.assertEqual(lf._force_mode_weapon(self.block(GLOCK18C), 67)["weapons"][1][0][0], GLOCK18C)
        for other in (M320, None):
            self.assertEqual(lf._force_mode_weapon(self.block(other), 67)["weapons"][1][0][0], M1911)
        shield = self.block(M9A1)
        shield["weapons"][1] = [(lf.SHIELD_PISTOL, 0xFFFF, 0), 0, []]
        self.assertEqual(lf._force_mode_weapon(shield, 67)["weapons"][1][0][0], M1911)

    def test_the_testers_rule_is_as_before(self):
        self.settings["pistol_own_sidearm"] = True
        w = lf._force_mode_weapon(self.block(GLOCK18C), 67)["weapons"]
        self.assertEqual((w[1][0][0], w[4][0][0]), (M1911, 197))


if __name__ == "__main__":
    unittest.main()
