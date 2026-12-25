# SPDX-License-Identifier: AGPL-3.0-only
"""Two settings from a player's reports (Nov 21):

- "pickup_swap_sidearm": a sidearm picked
  up (into slot 1) throws the picker's own sidearm down, as a primary pickup throws the primary (bots.swap_drop).
- "bot_ext_mags": a bot's magazine
  counts the magazine attachment on its gun (login_flow.gun_capacity), and so does a picked-up gun's.
"""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
PICKER = 0x2C7C
VICTIM = 0x2C90
SIDE_A = sorted(bots.SIDEARM_GUNS)[0]
SIDE_B = sorted(bots.SIDEARM_GUNS)[1]


def entry(gun: int, item: int = 0x77C8) -> bytes:
    return struct.pack("<HHQB", gun, item, 0, 0)


class SidearmSwap(unittest.TestCase):
    KEYS = ("weapon_entry_hook", "drop_ammo_hook", "drop_broadcast", "sidearm_entry_hook", "sidearm_ammo_hook",
            "pickup_swap_sidearm", "pickup_sidearm_slot")

    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in self.KEYS}
        bots._STATE["weapon_entry_hook"] = lambda e: entry(SIDE_B)
        bots._STATE["drop_ammo_hook"] = lambda e: None
        bots._STATE["drop_broadcast"] = lambda msgs: None
        bots._STATE["sidearm_entry_hook"] = lambda e: entry(SIDE_A) if e == PICKER else None
        bots._STATE["sidearm_ammo_hook"] = lambda e: (SIDE_A, 3, 14) if e == PICKER else None
        bots._STATE["pickup_sidearm_slot"] = True
        now = time.monotonic()
        for e in (PICKER, VICTIM):
            bots._PLAYERS[e] = {"hp": 100.0, "dead": False, "spawned_at": now - 5, "pos": (100.0, 50.0, 200.0)}
        bots._PICKED.clear()
        bots._PICKED_SIDE.clear()

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                bots._STATE.pop(k, None)
            else:
                bots._STATE[k] = v
        for e in (PICKER, VICTIM):
            bots._PLAYERS.pop(e, None)
        bots._PICKED.clear()
        bots._PICKED_SIDE.clear()

    def _lying_sidearm(self):
        msgs = bots.weapon_drop(VICTIM)
        self.assertEqual(struct.unpack_from("<H", msgs[0], 2)[0], SIDE_B)
        return struct.unpack_from("<I", msgs[0], 2 + len(entry(SIDE_B)))[0]

    def test_off_nothing_goes_down(self):
        bots._STATE["pickup_swap_sidearm"] = False
        obj = self._lying_sidearm()
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        self.assertEqual([m[0] for m in out], [0xB5, 0xB4, 0x9C])
        self.assertEqual(out[0][5], 1)                                   # into slot 1

    def test_on_the_own_sidearm_goes_down_first_with_its_rounds(self):
        bots._STATE["pickup_swap_sidearm"] = True
        obj = self._lying_sidearm()
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        self.assertEqual([m[0] for m in out], [0xB1, 0xB5, 0xB4, 0x9C])
        b1 = out[0]
        self.assertEqual(struct.unpack_from("<H", b1, 2)[0], SIDE_A)     # the picker's own sidearm
        dropped = struct.unpack_from("<I", b1, 2 + len(entry(SIDE_A)))[0]
        self.assertIn(dropped, bots._WEAPON_DROPS)
        self.assertEqual(bots._DROP_AMMO.get(dropped), (3, 14))
        self.assertEqual(bots.picked_sidearm(PICKER)[0], SIDE_B)

    def test_a_sidearm_picked_up_this_life_is_the_one_that_goes(self):
        bots._STATE["pickup_swap_sidearm"] = True
        bots._STATE["sidearm_ammo_hook"] = lambda e: None
        obj = self._lying_sidearm()
        bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        # a third sidearm: the one just picked up (SIDE_B) goes down, with what it came with
        bots._STATE["weapon_entry_hook"] = lambda e: entry(SIDE_A, 0x1234)
        obj2 = struct.unpack_from("<I", bots.weapon_drop(VICTIM)[0], 2 + len(entry(SIDE_A)))[0]
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj2), swap=True)
        self.assertEqual(struct.unpack_from("<H", out[0], 2)[0], SIDE_B)

    def test_a_primary_pickup_still_drops_the_primary(self):
        bots._STATE["pickup_swap_sidearm"] = True
        bots._STATE["weapon_entry_hook"] = lambda e: entry(21) if e == PICKER else entry(5)
        msgs = bots.weapon_drop(VICTIM)
        obj = struct.unpack_from("<I", msgs[0], 2 + len(entry(5)))[0]
        out = bots.pickup_weapon(PICKER, b"\xb3" + struct.pack("<I", obj), swap=True)
        self.assertEqual(struct.unpack_from("<H", out[0], 2)[0], 21)


class BotExtMags(unittest.TestCase):
    BOT = 0x2CA0

    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("bot_cap_hook", "bot_ext_mags")}
        self.gun = 5
        self.base = int((bots.GUNS.get(self.gun) or {}).get("mag") or 0)
        bots._STATE["bot_cap_hook"] = lambda e, g: (self.base + 10, 200) if (e == self.BOT and g == self.gun) else None

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                bots._STATE.pop(k, None)
            else:
                bots._STATE[k] = v
        bots._STATE["bots"].pop(self.BOT, None)

    def test_off_the_guns_own_magazine(self):
        bots._STATE["bot_ext_mags"] = False
        self.assertEqual(bots.bot_capacity(self.BOT, self.gun)[0], self.base)

    def test_on_the_attachment_counts(self):
        bots._STATE["bot_ext_mags"] = True
        self.assertEqual(bots.bot_capacity(self.BOT, self.gun), (self.base + 10, 200))
        self.assertEqual(bots.bot_capacity(self.BOT + 1, self.gun)[0], self.base)      # no hook answer

    def test_a_bots_drop_has_the_bigger_magazine(self):
        bots._STATE["bot_ext_mags"] = True
        bot = {"pos": (0.0, 0.0, 0.0)}
        gun = int(bots.bot_profile(bot).get("weapon"))
        base = int((bots.GUNS.get(gun) or {}).get("mag") or 0)
        bots._STATE["bot_cap_hook"] = lambda e, g: (base + 10, 200) if (e == self.BOT and g == gun) else None
        bot["mag"] = base + 10
        bots._STATE["bots"][self.BOT] = bot
        self.assertEqual(bots._ammo_now(self.BOT, entry(gun)), (base + 10, 200 - base - 10))

    def test_login_flow_hook_reads_the_bots_block(self):
        # gun_capacity with a magazine attachment (attach_info 2 = +10) on the gun in the block
        cap, _total = lf.gun_capacity(self.gun, [(2, 3000, 0)])
        self.assertEqual(cap, lf._gun_ammo_info(self.gun)[0] + 10)

    def test_entry_parts(self):
        e = struct.pack("<HHQB", 5, 1, 0, 1) + struct.pack("<HHQ", 2, 3000, 0) + b"\xff\xff" * 4
        self.assertEqual(lf._entry_parts(e), [(2, 3000, 0)])
        self.assertEqual(lf._entry_parts(entry(5)), [])
        self.assertEqual(lf._entry_parts(b"\x00"), [])


if __name__ == "__main__":
    unittest.main()
