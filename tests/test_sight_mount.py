# SPDX-License-Identifier: AGPL-3.0-only
"""A sight picked up goes on the gun (Nov 15:
a report in Cyborg). Official (the three 2021 Cyborg
recordings, 6 of 6 sight pickups): PickupWeapon b5 for the picker's primary
(slot 0) with the sight as its first part ref, then the b4.
bots.with_sight / mount_sight, login_flow._sight_mount / pickup."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, cyborg, login_flow as lf  # noqa: E402

ENT = 0x7E51
LMG = 151


class Player:
    entity = ENT
    account_id = 9
    launch_id = b"S" * 16


class WithSight(unittest.TestCase):
    def test_a_plain_gun_gets_the_sight_first(self):
        new = bots.with_sight(bots.loot_entry(LMG), 3006)
        item = struct.unpack_from("<H", bots.loot_entry(LMG), 2)[0]            # its plain item (or 0xffff)
        self.assertEqual(struct.unpack_from("<HHQB", new, 0), (LMG, item, 0, 1))
        self.assertEqual(struct.unpack_from("<HHQ", new, 13), (12, 3006, 0))       # official: 0c00 be0b
        self.assertEqual(new[25:], b"\xff\xff" * 4)

    def test_its_other_parts_stay(self):
        viper = struct.pack("<HHQ", 19, 3013, 0x100000004B)
        bipod = struct.pack("<HHQ", 23, 3017, 0x100000004F)
        entry = struct.pack("<HHQB", 153, 253, 0, 1) + viper + bipod + b"\xff\xff" * 3
        new = bots.with_sight(entry, 3002)
        self.assertEqual(new[13:25], struct.pack("<HHQ", 7, 3002, 0))
        self.assertEqual(new[25:37], bipod)
        self.assertEqual(len(new), len(entry))

    def test_not_a_sight_or_no_gun(self):
        self.assertIsNone(bots.with_sight(bots.loot_entry(LMG), 7016))
        self.assertIsNone(bots.with_sight(b"\xff\xff", 3006))


class Pickup(unittest.TestCase):
    def setUp(self):
        saved_s = dict(cyborg.S)
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(saved_s)))
        for t in (bots._PICKED, bots._PICKED_SIDE, bots._WEAPON_DROPS):
            saved = dict(t)
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        cyborg.S["on"] = True
        cyborg.S["roles"] = {}
        self.settings = {}
        self.sent = []
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_entity_of", lambda s: ENT),
                  mock.patch.object(lf, "_player_of", lambda s: Player()),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf, "_log_event", lambda *a, **k: None),
                  mock.patch.object(lf, "_ammo_tracking", lambda: False)):
            p.start()
            self.addCleanup(p.stop)
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)
        msg = bots.place_item(3006, (0.0, 0.0, 0.0))
        self.sight = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.addCleanup(lambda: bots.pickup_drop(1, b"\xb3" + struct.pack("<I", self.sight)))

    def pay(self, obj):
        return b"\xb3" + struct.pack("<I", obj)

    def test_the_sight_goes_on_the_picked_gun(self):
        bots._WEAPON_DROPS[921] = bots.loot_entry(LMG)
        bots.pickup_weapon(ENT, self.pay(921))
        self.assertEqual(lf.pickup(object(), self.pay(self.sight)), [])
        self.assertEqual([m[0] for m in self.sent], [0xB5, 0xB4])                 # official order
        b5 = self.sent[0]
        self.assertEqual(struct.unpack_from("<IB", b5, 1), (ENT, 0))
        entry = bots.with_sight(bots.loot_entry(LMG), 3006)
        self.assertEqual(b5[6:6 + len(entry)], entry)
        mag, res = struct.unpack_from("<HH", b5, 6 + len(entry))
        self.assertEqual((mag, res), bots.picked_gun(ENT)[2])                    # its ammo as it was
        self.assertEqual(bots._picked_entry(ENT), entry)                           # its drop keeps the sight

    def test_without_a_gun_it_stays_lying_in_cyborg(self):
        self.assertEqual(lf.pickup(object(), self.pay(self.sight)), [])
        self.assertEqual(self.sent, [])
        self.assertEqual(bots.drop_item_of(self.sight), 3006)
        cyborg.S["on"] = False                                                     # elsewhere: just the b4
        lf.pickup(object(), self.pay(self.sight))
        self.assertEqual([m[0] for m in self.sent], [0xB4])

    def test_off(self):
        self.settings["sight_mount"] = False
        bots._WEAPON_DROPS[922] = bots.loot_entry(LMG)
        bots.pickup_weapon(ENT, self.pay(922))
        lf.pickup(object(), self.pay(self.sight))
        self.assertEqual([m[0] for m in self.sent], [0xB4])


if __name__ == "__main__":
    unittest.main()
