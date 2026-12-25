# SPDX-License-Identifier: AGPL-3.0-only
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def block(gun):
    ref = lf._gun_ref(gun)
    return {"weapons": [[ref, 1, [None] * 5], None] + [None] * 11}


class ModeWeapon(unittest.TestCase):
    def test_pistol_match_swaps_a_sniper(self):
        d = lf._force_mode_weapon(block(112), 67)            # DSR-1 in Pistol Match TDM
        self.assertIn(d["weapons"][0][0][0], lf.PISTOLS)

    def test_pistol_own_sidearm_setting(self):
        # (Dec 17) with "pistol_own_sidearm" the pistol modes leave the primary empty and put the
        # player's own semi-automatic pistol in slot 1 (an M9A1 kept, parts and all), else a plain M1911; slot 1 held
        from unittest import mock
        M1911, M9A1, GLOCK18C, M93R, KARD, MP = 180, 183, 213, 244, 195, 242
        tail = bytes(lf.gungame.ROLE_AT) + b"\x00" + b"\x00" + b"\x07"      # no role, held slot 0, then the rest

        def two(side):
            b = block(112)                                         # DSR-1 primary
            b["weapons"][1] = [lf._gun_ref(side), 1, [(57, 0, 0)] + [None] * 4]
            b["tail"] = tail
            return b
        default = lf._force_mode_weapon(block(112), 67)["weapons"][0][0][0]
        with mock.patch.object(lf, "match_settings", return_value={}):
            self.assertEqual(lf._force_mode_weapon(two(M9A1), 67)["weapons"][0][0][0], default)   # off: as before
        with mock.patch.object(lf, "match_settings", return_value={"pistol_own_sidearm": True}):
            for mode in (64, 67, 68):
                d = lf._force_mode_weapon(two(M9A1), mode)
                self.assertIsNone(d["weapons"][0])                                    # no primary
                self.assertEqual(d["weapons"][1][0][0], M9A1)                         # their own, semi-auto
                self.assertEqual(d["weapons"][1][2][0], (57, 0, 0))                   # with its parts
                n = d["tail"][lf.gungame.ROLE_AT]
                self.assertEqual(d["tail"][lf.gungame.ROLE_AT + 1 + n], 1)            # slot 1 in hand
            for burst_or_auto in (GLOCK18C, M93R, KARD):
                d = lf._force_mode_weapon(two(burst_or_auto), 67)
                self.assertIsNone(d["weapons"][0])
                self.assertEqual(d["weapons"][1][0][0], M1911)                        # the default M1911
            d = lf._force_mode_weapon(block(112), 67)                                 # no sidearm at all
            self.assertIsNone(d["weapons"][0])
            self.assertEqual(d["weapons"][1][0][0], M1911)
            self.assertEqual(lf._force_mode_weapon(two(M9A1), 70)["weapons"][0][0][0], 191)   # shotgun mode untouched
        self.assertFalse(lf._semi_auto_pistol(lf.SHIELD_PISTOL))
        self.assertTrue(all(lf._semi_auto_pistol(g) for g in (180, 181, 182, 183, 184, 185, 186, 187, 202, 207, MP)))
        # (Dec 17) the KARD too; and no other sidearm the game fires automatic or in bursts is let in
        self.assertEqual(lf.AUTO_OR_BURST_PISTOLS, {KARD, GLOCK18C, M93R})
        for g in (KARD, GLOCK18C, M93R, 206, 189, 193, 194, 198, 205):     # + Taser, shotgun, launchers, crossbow
            self.assertFalse(lf._semi_auto_pistol(g), g)
        with mock.patch.object(lf, "match_settings", return_value={"pistol_own_sidearm": True}):
            self.assertEqual(lf._force_mode_weapon(two(MP), 67)["weapons"][1][0][0], MP)      # semi-auto by the data

    def test_fitting_gun_is_kept(self):
        self.assertEqual(lf._force_mode_weapon(block(112), 61)["weapons"][0][0][0], 112)   # DSR-1, Team Sniper
        self.assertEqual(lf._force_mode_weapon(block(189), 70)["weapons"][0][0][0], 189)   # M1014, Shotgun TDM

    def test_shotgun_and_sniper_swaps(self):
        self.assertEqual(lf._force_mode_weapon(block(1), 70)["weapons"][0][0][0], 191)     # AK12 -> SPAS12
        # AK12 -> the default DSR-1, item ffff, as the official server gave
        # whoever had no bolt-action rifle (test_sniper_role)
        self.assertEqual(lf._force_mode_weapon(block(1), 71)["weapons"][0][0][:2], (112, 0xFFFF))

    def test_sniper_knife_setting(self):
        """Nov 21, a player: no melee in Sniper Match. Official (and default):
        the Karambit in slot 4; "sniper_no_knife" leaves slot 4 empty."""
        from unittest import mock
        with mock.patch.object(lf, "match_settings", return_value={}):
            self.assertEqual(lf._force_mode_weapon(block(112), 61)["weapons"][4][0][0], lf.SNIPER_KNIFE)
        with mock.patch.object(lf, "match_settings", return_value={"sniper_no_knife": True}):
            for mode in (61, 71):
                w = lf._force_mode_weapon(block(112), mode)["weapons"]
                self.assertIsNone(w[4])
                self.assertEqual(w[0][0][0], 112)
                self.assertEqual(w[2][0][0], lf.SNIPER_CLAYMORE)

    def test_sniper_own_knife_setting(self):
        """Nov 21, a player: the player's own knife (with its skin) in the
        sniper modes; unset, the role's Karambit as official."""
        from unittest import mock
        own = [(199, 0x1234, 77), 0, []]
        b = block(112)
        b["weapons"][4] = own
        with mock.patch.object(lf, "match_settings", return_value={}):
            self.assertEqual(lf._force_mode_weapon(dict(b, weapons=list(b["weapons"])), 61)["weapons"][4][0][0],
                             lf.SNIPER_KNIFE)
        with mock.patch.object(lf, "match_settings", return_value={"sniper_own_knife": True}):
            self.assertEqual(lf._force_mode_weapon(dict(b, weapons=list(b["weapons"])), 71)["weapons"][4], own)
            self.assertEqual(lf._force_mode_weapon(block(112), 61)["weapons"][4][0][0], lf.SNIPER_KNIFE)  # none of its own

    def test_gungame_players_setting(self):
        """Nov 21, a player: Gun Game with Free For All's 8 places ("4v4");
        unset, its player_max (12)."""
        from unittest import mock
        with mock.patch.object(lf, "match_settings", return_value={"bots_per_team": 6}):
            self.assertEqual(sum(lf.ffa_bot_split(lf.GUNGAME, 1, 6).values()), 11)
        with mock.patch.object(lf, "match_settings", return_value={"gungame_players": 8}):
            self.assertEqual(lf.ffa_bot_split(lf.GUNGAME, 1, 6), {0: 4, 1: 3})
            self.assertEqual(sum(lf.ffa_bot_split(lf.GUNGAME, 3, 6).values()), 5)
            self.assertEqual(sum(lf.ffa_bot_split(2, 1, 6).values()), 7)          # Free For All as it was

    def test_room_places(self):
        """Nov 22, a player: the Gun Game vote screen said 8/12 with the room at
        8. room_places (the 41 reply's max players, a full match, the bot
        trim) takes gungame_players; other modes and an unset one as before."""
        from unittest import mock
        with mock.patch.object(lf, "match_settings", return_value={"gungame_players": 8}):
            self.assertEqual(lf.room_places(lf.GUNGAME), 8)
            self.assertEqual(lf.room_places(2, 8), int(lf.mode_rule(2).get("player_max") or 8))
        with mock.patch.object(lf, "match_settings", return_value={}):
            self.assertEqual(lf.room_places(lf.GUNGAME), int(lf.mode_rule(lf.GUNGAME).get("player_max") or 12))
        with mock.patch.object(lf, "match_settings", return_value={"gungame_players": 20}):
            self.assertEqual(lf.room_places(lf.GUNGAME), int(lf.mode_rule(lf.GUNGAME).get("player_max") or 12))
        with mock.patch.object(lf, "match_settings", return_value={"gungame_players": "x"}):
            self.assertEqual(lf.room_places(lf.GUNGAME), int(lf.mode_rule(lf.GUNGAME).get("player_max") or 12))

    def test_other_modes_untouched(self):
        self.assertEqual(lf._force_mode_weapon(block(112), 1)["weapons"][0][0][0], 112)
        self.assertEqual(lf._force_mode_weapon(block(112), None)["weapons"][0][0][0], 112)


if __name__ == "__main__":
    unittest.main()
