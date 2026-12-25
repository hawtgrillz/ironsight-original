# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 21, a player: a report (match_settings "drop_held_secondary"): login_flow._weapon_entry_of drops the
sidearm in hand (a bot's hold_slot, a player's last ChangeWeapon) instead of the primary."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
ENT = 0x7E52
RIFLE, PISTOL = 5, 180


class HeldSecondary(unittest.TestCase):
    def setUp(self):
        for name in ("parse_loadout_block", "loadout_block", "match_settings"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        weapons = [[(RIFLE, 30071, 0x11), 1, [None] * 5], [(PISTOL, 31783, 0x22), 0, []]] + [None] * 11
        lf.parse_loadout_block = lambda block, at: ({"weapons": weapons}, 0)
        self.settings = {"drop_held_secondary": True}
        lf.match_settings = lambda: dict(self.settings)
        bots._STATE["bots"][ENT] = {"block": b"x", "hold_slot": 1}
        self.addCleanup(bots._STATE["bots"].pop, ENT, None)

    def gun(self):
        return struct.unpack_from("<HH", lf._weapon_entry_of(ENT), 0)

    def test_a_bot_holding_its_pistol_drops_it(self):
        self.assertEqual(self.gun(), (PISTOL, 31783))
        bots._STATE["bots"][ENT]["hold_slot"] = 0
        self.assertEqual(self.gun(), (RIFLE, 30071))

    def test_off_drops_the_primary(self):
        self.settings["drop_held_secondary"] = False
        self.assertEqual(self.gun(), (RIFLE, 30071))

    def test_a_players_last_change_weapon(self):
        bots._STATE["bots"].pop(ENT, None)

        class Pl:
            entity = ENT
            account_id = 4242
        saved_players = dict(lf.matchstate.MATCH.players)
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved_players)))
        lf.matchstate.MATCH.players[b"P1"] = Pl()
        lf.loadout_block = lambda aid: b"x"
        bots._PLAYERS[ENT] = {"ammo_slot": 1}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)
        self.assertEqual(self.gun(), (PISTOL, 31783))
        bots._PLAYERS[ENT]["ammo_slot"] = 4          # a knife in hand: the primary as before
        self.assertEqual(self.gun(), (RIFLE, 30071))


if __name__ == "__main__":
    unittest.main()
