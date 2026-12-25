# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale with Cyborg's loot and pickup rules (Nov 15).

With "brm_cyborg_loot" on, Battle Royale lays Cyborg's mix (guns with a
magazine each, magazines, grenades and tacticals, sights) and a player with
no gun leaves magazines and sights lying, as a Cyborg human does.
"""

import os
import random
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, brm, cyborg, login_flow as lf  # noqa: E402

ENT = 0x7E51
PISTOL = 183


class Player:
    entity = ENT
    account_id = 19


class BrmCyborgLoot(unittest.TestCase):
    def setUp(self):
        saved_b, saved_c = dict(brm.S), dict(cyborg.S)
        self.addCleanup(lambda: (brm.S.clear(), brm.S.update(saved_b)))
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(saved_c)))
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        self.settings = {"brm_cyborg_loot": True}
        lf.match_settings = lambda: dict(self.settings)
        brm.reset(True)
        cyborg.reset(False)
        for t in (bots._PICKED, bots._PICKED_SIDE, bots._WEAPON_DROPS, bots._DROPS, bots._DROP_ITEMS):
            saved = dict(t)
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)

    def obj_of(self, msg):
        return struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]

    def pay(self, obj):
        return b"\xb3" + struct.pack("<I", obj)

    def test_the_loot_is_cyborgs_mix(self):
        nodes = [[x * 300.0, 0.0, z * 300.0] for x in range(20) for z in range(20)]
        msgs = []
        guns, mags = lf._brm_loot_cyborg_style(nodes, 6, msgs, random.Random(5))
        self.assertEqual(len(guns), max(cyborg.LOOT_MIN_GUNS, cyborg.LOOT_GUNS_PER_HUMAN * 6))
        self.assertEqual(len(mags), max(cyborg.LOOT_MIN_MAGS, cyborg.LOOT_MAGS_PER_HUMAN * 6))
        items = [struct.unpack_from("<H", m, 2)[0] for m in msgs if m[:2] == b"\xb1\x06"]
        self.assertTrue(set(items) & set(cyborg.LOOT_NADES))
        self.assertTrue(set(items) & set(cyborg.LOOT_SIGHTS))
        self.assertEqual(items.count(7016), len(mags))
        self.assertNotIn(bots.DROP_ITEM, items)              # no green magazine boxes
        self.assertEqual(sum(1 for m in msgs if m[:2] == b"\xb1\x00"), len(guns))

    def test_no_gun_no_magazine(self):
        mag = self.obj_of(bots.place_item(7016, (0.0, 0.0, 0.0)))
        nade = self.obj_of(bots.place_item(5001, (0.0, 0.0, 0.0)))
        self.assertTrue(lf._cyborg_pickup_refused(ENT, Player(), self.pay(mag)))
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(nade)))
        bots._WEAPON_DROPS[921] = bots.loot_entry(PISTOL)
        bots.pickup_weapon(ENT, self.pay(921))
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(mag)))

    def test_setting_off_or_no_royale_untouched(self):
        mag = self.obj_of(bots.place_item(7016, (0.0, 0.0, 0.0)))
        self.settings["brm_cyborg_loot"] = False
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(mag)))
        self.settings["brm_cyborg_loot"] = True
        brm.reset(False)
        self.assertFalse(lf._cyborg_pickup_refused(ENT, Player(), self.pay(mag)))


if __name__ == "__main__":
    unittest.main()
