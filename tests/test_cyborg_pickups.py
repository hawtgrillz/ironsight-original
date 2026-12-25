# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 15, a player's Cyborg round: cyborgs pick up nothing
(their own throwing knives aside), a human with no gun leaves magazines
lying, a picked-up sidearm goes into the sidearm slot (it replaced the
primary, and magazines then gave it nothing), and dead characters drop
plain guns. login_flow._cyborg_pickup_refused / ammo_picked_gun /
_weapon_entry_of, bots.SIDEARM_GUNS / pickup_weapon."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, cyborg, login_flow as lf  # noqa: E402

ENT = 0x7E41
PISTOL = 183                      # M9A1
RIFLE = 5


class Player:
    entity = ENT
    account_id = 9


class Base(unittest.TestCase):
    def setUp(self):
        saved_s = dict(cyborg.S)
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(saved_s)))
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        cyborg.S["on"] = True
        cyborg.S["roles"] = {}
        for t in (bots._PICKED, bots._PICKED_SIDE, bots._WEAPON_DROPS):
            saved = dict(t)
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)
        msg = bots.place_item(7016, (0.0, 0.0, 0.0))
        self.mag = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.addCleanup(lambda: bots.pickup_drop(1, b"\xb3" + struct.pack("<I", self.mag)))
        msg = bots.place_item(5001, (0.0, 0.0, 0.0))
        self.nade = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.addCleanup(lambda: bots.pickup_drop(1, b"\xb3" + struct.pack("<I", self.nade)))

    def pay(self, obj):
        return b"\xb3" + struct.pack("<I", obj)


class CyborgPickups(Base):
    def test_a_cyborg_picks_up_nothing(self):
        cyborg.S["roles"][("pid", 9)] = cyborg.ROLE_CYBORG
        self.assertTrue(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.nade)))
        self.assertTrue(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.mag)))
        self.settings["cyborg_no_pickups"] = False
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.nade)))

    def test_a_human_without_a_gun_leaves_the_magazine(self):
        self.assertTrue(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.mag)))
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.nade)))   # grenades: fine
        bots._WEAPON_DROPS[911] = bots.loot_entry(PISTOL)
        bots.pickup_weapon(ENT, self.pay(911))
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.mag)))  # a sidearm counts

    def test_other_modes_untouched(self):
        cyborg.S["on"] = False
        cyborg.S["roles"][("pid", 9)] = cyborg.ROLE_CYBORG
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(self.mag)))


class SidearmSlot(Base):
    def test_a_pistol_goes_to_slot_1_and_keeps_the_primary(self):
        bots._WEAPON_DROPS[912] = bots.loot_entry(PISTOL)
        out = bots.pickup_weapon(ENT, self.pay(912), swap=True)
        self.assertEqual([m[0] for m in out], [0xB5, 0xB4, 0x9C])     # no swap drop of the primary
        self.assertEqual(out[0][5], 1)
        self.assertEqual(bots.last_pick_slot(ENT), 1)
        self.assertIsNone(bots.picked_gun(ENT))
        self.assertEqual(bots.picked_sidearm(ENT)[0], PISTOL)

    def test_a_rifle_still_goes_to_slot_0(self):
        bots._WEAPON_DROPS[913] = bots.loot_entry(RIFLE)
        out = bots.pickup_weapon(ENT, self.pay(913))
        self.assertEqual(out[-3][5], 0)
        self.assertEqual(bots.last_pick_slot(ENT), 0)
        self.assertEqual(bots.picked_gun(ENT)[0], RIFLE)

    def test_the_ammo_state_takes_it_in_slot_1(self):
        st = {}
        saved = lf._ammo_state
        self.addCleanup(setattr, lf, "_ammo_state", saved)
        lf._ammo_state = lambda e: st
        bots._WEAPON_DROPS[914] = bots.loot_entry(PISTOL)
        bots.pickup_weapon(ENT, self.pay(914))
        lf.ammo_picked_gun(ENT)
        self.assertEqual(st[1][0], PISTOL)
        self.assertNotIn(0, st)
        self.assertEqual(bots._PLAYERS[ENT]["ammo_slot"], 1)

    def test_setting_off_is_slot_0(self):
        bots._STATE["pickup_sidearm_slot"] = False
        self.addCleanup(bots._STATE.__setitem__, "pickup_sidearm_slot", True)
        bots._WEAPON_DROPS[915] = bots.loot_entry(PISTOL)
        out = bots.pickup_weapon(ENT, self.pay(915))
        self.assertEqual(out[0][5], 0)

    def test_the_sidearm_list(self):
        self.assertTrue({180, 185, 191, 193, 194}.issubset(bots.SIDEARM_GUNS))
        self.assertFalse({1, 5, 112, 209, 210} & bots.SIDEARM_GUNS)


class PlainDrops(Base):
    def test_cyborg_drops_have_no_skin(self):
        block_entry = struct.pack("<HHQB", RIFLE, 0x77C8, 0x1122, 1)
        saved = lf.parse_loadout_block, lf.loadout_block
        self.addCleanup(lambda: (setattr(lf, "parse_loadout_block", saved[0]), setattr(lf, "loadout_block", saved[1])))
        lf.parse_loadout_block = lambda block, at: ({"weapons": [[(RIFLE, 0x77C8, 0x1122), 1, [None] * 5]]}, 0)
        bots._STATE["bots"][ENT] = {"block": b"x"}
        self.addCleanup(bots._STATE["bots"].pop, ENT, None)
        self.assertEqual(lf._weapon_entry_of(ENT), bots.loot_entry(RIFLE))
        cyborg.S["on"] = False
        self.assertNotEqual(lf._weapon_entry_of(ENT)[:4], bots.loot_entry(RIFLE)[:4])
        self.assertEqual(lf._weapon_entry_of(ENT)[:4], block_entry[:4])


if __name__ == "__main__":
    unittest.main()
