# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale and Cyborg loot pickups (Nov 15).

- The main gun (Battle Royale): a player's old
  loot gun went down with the player, alive, as its owner. A loot gun (item 0xffff)
  swapped out now lies with no owner, as the loot does (bots.swap_drop,
  "swap_loot_ownerless"); other guns go down as the official swap.
- Grenades (Cyborg): a loot
  grenade now comes with its PickupWeapon b5 into its slot, as official
  (login_flow._loot_nade, "loot_nade_b5").
- "F - Swap to [ Magazine ]" with no gun: magazines are walked over again
  ("loot_mag_pick_kind" 5)."""

import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, cyborg, login_flow as lf  # noqa: E402

ENT = 0x7E61
OLD, NEW = 154, 34


def b1_owner(msg):
    """(entry, owner) of a b1 00 gun drop."""
    o = 2 + 12
    has = msg[o]
    o += 1
    if has == 1:
        for _ in range(5):
            o += 2 if msg[o:o + 2] == b"\xff\xff" else 12
    entry = msg[2:o]
    return entry, struct.unpack_from("<I", msg, o + 4 + 12 + 6)[0]


class Base(unittest.TestCase):
    def setUp(self):
        for t in (bots._PICKED, bots._PICKED_SIDE, bots._WEAPON_DROPS, bots._DROP_AMMO):
            saved = dict(t)
            self.addCleanup(lambda t=t, saved=saved: (t.clear(), t.update(saved)))
        for key, val in (("swap_loot_ownerless", True), ("no_weapon_drops", False), ("loot_real_items", False)):
            self.addCleanup(bots._STATE.__setitem__, key, bots._STATE.get(key, val))
            bots._STATE[key] = val
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5,
                              "pos": (1000.0, 200.0, -500.0), "yaw": 0x1234, "pitch": 0}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)
        hook = mock.patch.dict(bots._STATE, {"weapon_entry_hook": lambda e: None, "drop_ammo_hook": None})
        hook.start()
        self.addCleanup(hook.stop)

    def lay(self, gun):
        m = bots.place_weapon(gun, (0.0, 0.0, 0.0), ammo=(30, 0))
        return b"\xb3" + struct.pack("<I", struct.unpack_from("<I", m, 2 + 13)[0])


class SwapDrop(Base):
    def test_a_loot_gun_lies_with_no_owner(self):
        bots.pickup_weapon(ENT, self.lay(OLD), swap=True)            # empty-handed: nothing goes down
        out = bots.pickup_weapon(ENT, self.lay(NEW), swap=True)
        self.assertEqual([m[:1] for m in out], [b"\xb1", b"\xb5", b"\xb4", b"\x9c"])
        drop = out[0]
        self.assertEqual(drop[:2], b"\xb1\x00")
        entry, owner = b1_owner(drop)
        self.assertEqual(owner, 0)
        self.assertEqual(entry, bots.sent_entry(bots.loot_entry(OLD)))
        self.assertEqual(out[1][:1], b"\xb5")
        self.assertEqual(struct.unpack_from("<H", out[1], 6)[0], NEW)
        # and it can be picked up again
        obj = struct.unpack_from("<I", drop, 2 + len(entry))[0]
        again = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", obj), swap=True)
        self.assertEqual(struct.unpack_from("<H", again[1], 6)[0], OLD)

    def test_setting_off_the_owners_drop(self):
        bots._STATE["swap_loot_ownerless"] = False
        bots.pickup_weapon(ENT, self.lay(OLD), swap=True)
        out = bots.pickup_weapon(ENT, self.lay(NEW), swap=True)
        self.assertEqual(b1_owner(out[0])[1], ENT)

    def test_a_shop_gun_goes_down_as_official(self):
        own = struct.pack("<HHQB", OLD, 253, 0, 0)
        with mock.patch.dict(bots._STATE, {"weapon_entry_hook": lambda e: own}):
            out = bots.pickup_weapon(ENT, self.lay(NEW), swap=True)
        entry, owner = b1_owner(out[0])
        self.assertEqual((entry, owner), (own, ENT))


class RealItems(Base):
    """Nov 15, a player: a report (the drop had no owner then): loot guns now carry their
    plain item, as the official loot did, and go down as any gun does."""
    def test_the_plain_item_and_the_official_swap(self):
        bots._STATE["loot_real_items"] = True
        with mock.patch.dict(bots._STATE, {"loot_item_hook": lambda gun: {OLD: 1502, NEW: 33105}.get(gun)}):
            self.assertEqual(struct.unpack_from("<HH", bots.loot_entry(OLD)), (OLD, 1502))
            self.assertEqual(struct.unpack_from("<HH", bots.loot_entry(999)), (999, 0xFFFF))   # none known
            bots.pickup_weapon(ENT, self.lay(OLD), swap=True)
            out = bots.pickup_weapon(ENT, self.lay(NEW), swap=True)
        entry, owner = b1_owner(out[0])
        self.assertEqual(struct.unpack_from("<HH", entry), (OLD, 1502))
        self.assertEqual(owner, ENT)                                        # the official swap
        self.assertEqual(struct.unpack_from("<HH", out[1], 6), (NEW, 33105))


class Player:
    entity = ENT
    account_id = 9
    launch_id = b"N" * 16


class Nades(unittest.TestCase):
    def setUp(self):
        saved_s = dict(cyborg.S)
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(saved_s)))
        cyborg.S["on"] = True
        cyborg.S["roles"] = {}
        self.settings = {}
        self.sent = []
        self.st = {0: [151, 0, 30, 60, 30, 90]}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_entity_of", lambda s: ENT),
                  mock.patch.object(lf, "_player_of", lambda s: Player()),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf, "_log_event", lambda *a, **k: None),
                  mock.patch.object(lf, "_ammo_tracking", lambda: True),
                  mock.patch.object(lf, "_ammo_state", lambda e: self.st)):
            p.start()
            self.addCleanup(p.stop)
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)

    def pick(self, item):
        m = bots.place_item(item, (0.0, 0.0, 0.0), 4)
        obj = struct.unpack_from("<I", m, 14)[0]
        self.sent.clear()
        lf.pickup(object(), b"\xb3" + struct.pack("<I", obj))
        return list(self.sent)

    def b5(self, out):
        m = next(m for m in out if m[:1] == b"\xb5")
        return struct.unpack_from("<IBHHQBHH", m, 1), len(m)

    def test_into_its_slot_before_the_b4(self):
        out = self.pick(5001)
        self.assertEqual([m[:1] for m in out], [b"\xb5", b"\x9c", b"\xb4"])   # the grenade's own count (Nov 28)
        self.assertEqual(self.b5(out), ((ENT, 2, 220, 5001, 0, 0, 1, 0), 23))   # official 23 bytes
        self.assertEqual(self.st[2][:4], [220, 0, 1, 0])
        out = self.pick(5233)                                              # a tactical: slot 3
        self.assertEqual(self.b5(out)[0][1:4], (3, 233, 5233))

    def test_a_second_of_the_same_and_no_more(self):
        self.pick(5018)
        self.assertEqual(self.b5(self.pick(5018))[0][6:], (1, 1))
        self.assertEqual(self.b5(self.pick(5018))[0][6:], (1, 1))          # 2 at most
        self.assertEqual(self.b5(self.pick(5008))[0][2:], (230, 5008, 0, 0, 1, 0))   # another kind: swapped
        self.assertEqual(self.st[3][:4], [230, 0, 1, 0])

    def test_the_hud_count_two_of_the_same(self):
        # Nov 28, a player's report: 9c magazine 2, reserve 0
        self.pick(5001)
        out = self.pick(5001)
        sync = next(m for m in out if m[:1] == b"\x9c")
        self.assertEqual(struct.unpack_from("<IQHHH", sync, 1), (ENT, 0, 220, 2, 0))
        self.assertEqual(self.st[2][:4], [220, 0, 2, 0])
        self.settings["cyborg_nade_count_9c"] = False
        out = self.pick(5008)
        self.assertFalse(any(m[:1] == b"\x9c" for m in out))

    def test_the_one_swapped_out_goes_down(self):
        """Nov 15, a player's report"""
        bots._PLAYERS[ENT]["pos"] = [500.0, 100.0, -200.0]
        self.st[2] = [225, 0, 1, 0, 1, 2]                                  # the kit's Claymore
        out = self.pick(5001)
        self.assertEqual([m[:1] for m in out], [b"\xb1", b"\xb5", b"\x9c", b"\xb4"])
        self.assertEqual(out[0][:2], b"\xb1\x06")
        drop = out[0]
        self.assertEqual(struct.unpack_from("<H", drop, 2)[0], 5005)            # a Claymore on the ground
        self.assertEqual(struct.unpack_from("<3h", drop, 18), (500, 105, -200))
        obj = struct.unpack_from("<I", drop, 14)[0]
        self.sent.clear()
        lf.pickup(object(), b"\xb3" + struct.pack("<I", obj))                 # taken again: back in slot 2
        self.assertEqual(self.b5(self.sent)[0][1:4], (2, 225, 5005))
        self.assertEqual(struct.unpack_from("<H", self.sent[0], 2)[0], 5001)    # and the frag goes down
        self.settings["loot_nade_drop_old"] = False
        self.assertEqual([m[:1] for m in self.pick(5002)], [b"\xb5", b"\x9c", b"\xb4"])

    def test_setting_off_the_b4_alone(self):
        self.settings["loot_nade_b5"] = False
        with mock.patch.object(lf, "_magazine_refill", lambda me, **kw: []):
            out = self.pick(5001)
        self.assertEqual([m[:1] for m in out], [b"\xb4"])


class MagazineKind(unittest.TestCase):
    def test_magazines_are_walked_over(self):
        with mock.patch.object(lf, "match_settings", lambda: {"loot_pick_kind": 4}):
            self.assertEqual(lf._loot_pick_kind(cyborg.LOOT_MAG_ITEMS[0]), 5)
            self.assertEqual(lf._loot_pick_kind(5001), 4)
            self.assertEqual(lf._loot_pick_kind(), 4)
        with mock.patch.object(lf, "match_settings", lambda: {"loot_pick_kind": 4, "loot_mag_pick_kind": 4}):
            self.assertEqual(lf._loot_pick_kind(cyborg.LOOT_MAG_ITEMS[0]), 4)


if __name__ == "__main__":
    unittest.main()
