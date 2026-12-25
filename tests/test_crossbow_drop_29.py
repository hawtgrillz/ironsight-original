# SPDX-License-Identifier: AGPL-3.0-only
"""A crossbow never lies on the ground as a gun (Dec 18, Secure
Point): the game takes a crossbow's field object on contact, as its own bolts, so a dropped crossbow was picked up
(and the picker's own thrown down) every time they touched it. bots._crossbow_drop, match setting "crossbow_drops"."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

ENT = 0x2901


def entry(gun, item):
    return struct.pack("<HHQ", gun, item, 0) + b"\x00"


class CrossbowDrops(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("crossbow_drops", "no_weapon_drops", "drop_broadcast", "weapon_entry_hook"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["crossbow_drops"] = False
        bots._STATE["no_weapon_drops"] = False
        bots._STATE["drop_broadcast"] = None
        bots._STATE["bots"] = {ENT: make_bot(ENT, 0, (0, 0, 0))}
        saved = (dict(bots._WEAPON_DROPS), dict(bots._DROP_POS), dict(bots._DROP_AMMO))
        self.addCleanup(lambda: [t.clear() or t.update(s) for t, s in
                                 zip((bots._WEAPON_DROPS, bots._DROP_POS, bots._DROP_AMMO), saved)])

    def drop(self, e):
        return bots.weapon_drop(ENT, pos=(0.0, 0.0, 0.0), entry=e, ammo=(1, 4))

    def test_a_crossbow_stays_in_hand(self):
        self.assertEqual(self.drop(entry(194, 2005)), [])       # the loadout crossbow: nothing on the ground
        self.assertEqual(self.drop(entry(201, 2005)), [])       # CROSSBOW_M too

    def test_other_sidearms_and_loot_as_before(self):
        self.assertTrue(self.drop(entry(185, 2003)))            # a Desert Eagle goes down
        self.assertTrue(self.drop(entry(194, 0xFFFF)))          # the map's loot crossbow (Battle Royale, Cyborg)

    def test_setting_true_as_before(self):
        bots._STATE["crossbow_drops"] = True
        self.assertTrue(self.drop(entry(194, 2005)))

    def test_the_setting_is_read(self):
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        bots.set_extras({})
        self.assertFalse(bots._STATE["crossbow_drops"])
        bots.set_extras({"crossbow_drops": True})
        self.assertTrue(bots._STATE["crossbow_drops"])

    def test_a_swap_drops_no_crossbow(self):
        bots._STATE["sidearm_entry_hook"] = lambda e: entry(194, 2005)
        self.addCleanup(bots._STATE.pop, "sidearm_entry_hook", None)
        with mock.patch.object(bots, "_drop_pos", return_value=(0.0, 0.0, 0.0)):
            self.assertEqual(bots.swap_drop_sidearm(ENT), [])


class DeathDropWithCrossbowInHand(unittest.TestCase):
    PRIMARY = [(9, 30026, 0), 0, []]

    def weapons(self, side):
        return {"weapons": [self.PRIMARY, side] + [None] * 11}

    def entry_of(self, side, **kw):
        real = lf.match_settings
        bots_saved = bots._STATE.get("bots")
        self.addCleanup(bots._STATE.__setitem__, "bots", bots_saved)
        bots._STATE["bots"] = {ENT: {"block": b"x"}}
        with mock.patch.object(lf, "parse_loadout_block", lambda b, o: (self.weapons(side), 0)), \
                mock.patch.object(lf, "_held_slot", lambda e: 1), \
                mock.patch.object(lf.cyborg, "active", lambda: False), \
                mock.patch.dict(bots._STATE, {"role_mode": None}), \
                mock.patch.object(lf, "match_settings", lambda: dict(real(), drop_held_secondary=True, **kw)):
            e = lf._weapon_entry_of(ENT)
        return struct.unpack_from("<H", e, 0)[0]

    def test_the_primary_drops(self):
        self.assertEqual(self.entry_of([(194, 2005, 0), 0, []]), 9)

    def test_another_sidearm_as_before(self):
        self.assertEqual(self.entry_of([(185, 2003, 0), 0, []]), 185)

    def test_setting_true_as_before(self):
        self.assertEqual(self.entry_of([(194, 2005, 0), 0, []], crossbow_drops=True), 194)


if __name__ == "__main__":
    unittest.main()
