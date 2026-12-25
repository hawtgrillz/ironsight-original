# SPDX-License-Identifier: AGPL-3.0-only
"""Dropped guns keep their rounds, and picking one up throws the picker's own
primary down (Nov 5). Official, 8,576 primary pickups: the b5
carried what was left in the gun, and 7,985 came with the picker's b1 00 in
the same moment, before the b5."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
PICKER = 0x2B7C
VICTIM = 0x2B90
K2C, AK = 5, 21


def entry(gun: int) -> bytes:
    return struct.pack("<HHQB", gun, 0x77C8, 0, 0)


class KeptAmmo(unittest.TestCase):
    def setUp(self):
        self.hooks = {k: bots._STATE.get(k) for k in ("weapon_entry_hook", "drop_ammo_hook", "drop_broadcast")}
        bots._STATE["weapon_entry_hook"] = lambda e: entry(K2C if e == VICTIM else AK)
        bots._STATE["drop_ammo_hook"] = lambda e: (K2C, 12, 47) if e == VICTIM else None
        bots._STATE["drop_broadcast"] = lambda msgs: None
        now = time.monotonic()
        for e in (PICKER, VICTIM):
            bots._PLAYERS[e] = {"hp": 100.0, "dead": False, "spawned_at": now - 5, "pos": (100.0, 50.0, 200.0)}
        bots._PICKED.clear()

    def tearDown(self):
        for k, v in self.hooks.items():
            if v is None:
                bots._STATE.pop(k, None)
            else:
                bots._STATE[k] = v
        for e in (PICKER, VICTIM):
            bots._PLAYERS.pop(e, None)
        bots._PICKED.clear()

    def _drop(self, who):
        msgs = bots.weapon_drop(who)
        self.assertEqual(len(msgs), 1)
        return struct.unpack_from("<I", msgs[0], 2 + len(entry(K2C)))[0]

    def _ammo_of(self, out):
        b5 = [m for m in out if m[0] == 0xB5][0]
        return struct.unpack_from("<HH", b5, len(b5) - 4)

    def test_the_gun_comes_with_what_was_left_in_it(self):
        obj = self._drop(VICTIM)
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(self._ammo_of(out), (12, 47))
        nine_c = [m for m in out if m[0] == 0x9C][0]
        self.assertEqual(struct.unpack_from("<HH", nine_c, 15), (12, 47))
        self.assertNotIn(obj, bots._DROP_AMMO)

    def test_an_unfired_gun_is_full(self):
        bots._STATE["drop_ammo_hook"] = lambda e: None
        obj = self._drop(VICTIM)
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj))
        g = bots.GUNS[K2C]
        self.assertEqual(self._ammo_of(out), (g["mag"], g["max_ammo"] - g["mag"]))

    def test_a_tracked_count_for_another_gun_is_not_used(self):
        bots._STATE["drop_ammo_hook"] = lambda e: (AK, 3, 4)
        obj = self._drop(VICTIM)
        self.assertNotIn(obj, bots._DROP_AMMO)

    def test_a_bot_drops_its_magazine_and_reserve(self):
        bot_ent = 0x2BA0
        bot = {"pos": (0.0, 0.0, 0.0), "mag": 9, "reserve": 30}
        prof = bots.bot_profile(bot)
        gun = int(prof.get("weapon", K2C))
        bots._STATE["bots"][bot_ent] = bot
        try:
            self.assertEqual(bots._ammo_now(bot_ent, entry(gun)), (9, 30))
            bot.pop("reserve")
            g = bots.GUNS.get(gun) or {}
            self.assertEqual(bots._ammo_now(bot_ent, entry(gun)), (9, int(g.get("max_ammo") or 0) - int(g.get("mag") or 0)))
            bot.pop("mag")
            self.assertIsNone(bots._ammo_now(bot_ent, entry(gun)))     # never fired: full
        finally:
            bots._STATE["bots"].pop(bot_ent, None)

    def test_picking_up_throws_the_pickers_own_gun_down_first(self):
        obj = self._drop(VICTIM)
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        self.assertEqual([m[:2] for m in out], [b"\xb1\x00", b"\xb5" + struct.pack("<I", PICKER)[:1],
                                                 b"\xb4" + struct.pack("<I", PICKER)[:1],
                                                 b"\x9c" + struct.pack("<I", PICKER)[:1]])
        b1 = out[0]
        self.assertEqual(struct.unpack_from("<H", b1, 2)[0], AK)               # the picker's own primary
        own = struct.unpack_from("<I", b1, 2 + len(entry(AK)) + 4 + 12 + 6)[0]
        self.assertEqual(own, PICKER)
        dropped = struct.unpack_from("<I", b1, 2 + len(entry(AK)))[0]
        self.assertIn(dropped, bots._WEAPON_DROPS)                              # someone else can take it
        self.assertEqual(bots._picked_entry(PICKER), entry(K2C))                # a death drops the new one
        # and picking the thrown one back up gives the first gun back
        out2 = bots.pickup_weapon(VICTIM, b"\xb3" + struct.pack("<I", dropped), swap=False)
        self.assertEqual(struct.unpack_from("<H", out2[0], 6)[0], AK)

    def test_a_swapped_gun_keeps_its_rounds(self):
        bots._STATE["drop_ammo_hook"] = lambda e: (AK, 7, 20) if e == PICKER else (K2C, 12, 47)
        obj = self._drop(VICTIM)
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        dropped = struct.unpack_from("<I", out[0], 2 + len(entry(AK)))[0]
        self.assertEqual(bots._DROP_AMMO.get(dropped), (7, 20))

    def test_no_swap_without_the_setting(self):
        obj = self._drop(VICTIM)
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual([m[0] for m in out], [0xB5, 0xB4, 0x9C])


class Hook(unittest.TestCase):
    def test_tracked_primary(self):
        ent = 0x2BB0
        bots._PLAYERS[ent] = {"ammo": {0: [K2C, 0, 11, 60, 30, 120]}}
        try:
            self.assertEqual(lf._primary_ammo_now(ent), (K2C, 11, 60))
        finally:
            bots._PLAYERS.pop(ent, None)
        self.assertIsNone(lf._primary_ammo_now(ent))


if __name__ == "__main__":
    unittest.main()
