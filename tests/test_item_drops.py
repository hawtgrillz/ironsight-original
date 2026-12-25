# SPDX-License-Identifier: AGPL-3.0-only
"""A syringe, stimpack, health grenade or other throwable never lies on the
ground as a gun (Nov 21, TDM on Titan, "F - Swap to [ Syringe ]" on the floor):
bots.not_a_gun_drop in weapon_drop and swap_drop_sidearm;
"drop_items_as_guns": true = as before."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

VICTIM = 0x2346


class ItemDrops(unittest.TestCase):
    def setUp(self):
        keys = ("weapon_entry_hook", "drop_broadcast", "no_weapon_drops", "drop_items_as_guns", "drop_log_hook")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        self.addCleanup(setattr, bots, "WEAPON_DROPS", bots.WEAPON_DROPS)
        bots.WEAPON_DROPS = True
        timers = list(bots._STATE.get("timers", []))
        self.addCleanup(lambda: bots._STATE.__setitem__("timers", timers))
        self.addCleanup(bots._WEAPON_DROPS.clear)
        self.addCleanup(bots._DROP_POS.clear)
        self.addCleanup(bots._DROP_AMMO.clear)
        bots._STATE["drop_broadcast"] = None
        bots._STATE["no_weapon_drops"] = False
        bots._STATE["drop_items_as_guns"] = False
        self.logged = []
        bots._STATE["drop_log_hook"] = lambda **kw: self.logged.append(kw)
        self.gun = 235
        bots._STATE["weapon_entry_hook"] = lambda v: struct.pack("<HHQ", self.gun, 0xFFFF, 0) + bytes(5)

    def drop(self):
        return bots.weapon_drop(VICTIM, pos=(100.0, 0.0, 100.0))

    def test_a_syringe_and_a_health_grenade_stay_off_the_ground(self):
        for g in (235, 233, 234, 220):
            self.gun = g
            self.assertEqual(self.drop(), [], g)
        self.assertEqual([k["gun"] for k in self.logged], [235, 233, 234, 220])
        self.assertEqual(self.logged[0]["path"], "death")

    def test_stimpack_variants_knives_and_flags_stay_off_the_ground(self):
        # Nov 28, a player (Rust, TDM): a report (the 300-303 Stimpacks were not in the list)
        for g in (300, 301, 302, 303, 196, 197, 214, 211, 212, 248):
            self.gun = g
            self.assertEqual(self.drop(), [], g)

    def test_a_gun_still_drops(self):
        for g in (5, 112, 193, 209):           # 209: the Ballistic Shield, as on the official server (Dec 22)
            self.gun = g
            self.assertEqual(len(self.drop()), 1, g)

    def test_a_dead_bot_s_loot_gun_lies_ownerless(self):
        # Nov 28, a player, Battle Royale Solo: a report
        bots_saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(bots_saved)))
        bots._STATE["bots"][VICTIM] = {"hp": 0, "team": 0, "pos": [100.0, 0.0, 100.0]}
        self.gun = 5                                          # weapon_entry_hook gives item 0xffff: loot
        out = self.drop()
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<I", out[0], len(out[0]) - 28)[0], 0)      # no owner
        bots._STATE["loot_death_ownerless"] = False
        self.addCleanup(bots._STATE.pop, "loot_death_ownerless", None)
        out = self.drop()
        self.assertEqual(struct.unpack_from("<I", out[0], len(out[0]) - 28)[0], VICTIM)

    def test_a_gun_without_parts_goes_out_as_official(self):
        # Dec 22: two sight pieces lay alone beside a dropped SPAS-12. Official: parts flag 0, no empty places
        bare = struct.pack("<HHQB", 191, 2005, 0, 1) + b"\xff\xff" * 5
        sight = struct.pack("<HHQB", 5, 112, 0, 1) + struct.pack("<HHQ", 12, 3006, 0) + b"\xff\xff" * 4
        bots._STATE["weapon_entry_hook"] = lambda v: self.entry
        for self.entry, sent in ((bare, bare[:12] + b"\0"), (sight, sight)):
            msg = self.drop()[0]
            self.assertEqual(msg[2:2 + len(sent)], sent)
            obj = struct.unpack_from("<I", msg, 2 + len(sent))[0]
            self.assertEqual(struct.unpack_from("<h", msg, 6 + len(sent))[0], bots._i16(100.0))
            b5 = next(m for m in bots.pickup_weapon(0x7D02, b"\xb3" + struct.pack("<I", obj)) if m[:1] == b"\xb5")
            self.assertEqual(b5[6:-4], sent)
        bots._STATE["bare_gun_entry"] = False
        self.addCleanup(bots._STATE.pop, "bare_gun_entry", None)
        self.entry = bare
        self.assertEqual(self.drop()[0][2:25], bare)
        self.addCleanup(bots._PICKED_SIDE.pop, 0x7D02, None)
        self.addCleanup(bots._PICKED.pop, 0x7D02, None)

    def test_setting_as_before(self):
        bots._STATE["drop_items_as_guns"] = True
        self.assertEqual(len(self.drop()), 1)


if __name__ == "__main__":
    unittest.main()
