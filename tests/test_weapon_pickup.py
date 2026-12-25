# SPDX-License-Identifier: AGPL-3.0-only
"""A gun picked up from the ground comes with ammo (Oct 23): the official server followed b5 + b4 with a
SyncBulletCount 9c of the same counts."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
ENT = 0x2B7C
K2C = 5
# gun, item, uid, 1, five part refs (as in a loadout block)
ENTRY = (struct.pack("<HHQB", K2C, 0x77C8, 0x1122334455667788, 1)
         + bytes.fromhex("0300b90b0000000000000000") + bytes.fromhex("1f00d10b0000000000000000")
         + bytes.fromhex("ffff") + bytes.fromhex("ffff") + bytes.fromhex("8000257a0000000000000000"))


class Pickup(unittest.TestCase):
    def setUp(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._WEAPON_DROPS[901] = ENTRY
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}

    def tearDown(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._PLAYERS.pop(ENT, None)

    def test_pickup_sends_the_gun_and_its_ammo(self):
        out = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 901))
        self.assertEqual([m[0] for m in out], [0xB5, 0xB4, 0x9C])
        g = bots.GUNS[K2C]
        mag, reserve = g["mag"], g["max_ammo"] - g["mag"]
        self.assertEqual(struct.unpack_from("<HH", out[0], len(out[0]) - 4), (mag, reserve))
        self.assertEqual(struct.unpack("<IQHHH", out[2][1:]), (ENT, 0x1122334455667788, K2C, mag, reserve))
        self.assertEqual(bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 901)), [])   # gone

    def test_switching_back_to_it_syncs_the_picked_gun_until_the_next_life(self):
        bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 901))
        msg = lf._ammo_of(ENT, 0)
        self.assertEqual(struct.unpack_from("<H", msg, 13)[0], K2C)
        self.assertEqual(bots._picked_entry(ENT), ENTRY)                # a death drops this gun
        bots._PLAYERS[ENT]["spawned_at"] = time.monotonic() + 1      # respawned: back to the loadout
        self.assertIsNone(bots.picked_gun(ENT))


if __name__ == "__main__":
    unittest.main()


class DropFacing(unittest.TestCase):
    """The official drop lay at the victim's place with the pitch and yaw of
    their last state (16,413 drops); ours was always at 0, 0, 0."""

    def test_a_players_drop_keeps_their_pitch_and_yaw(self):
        hook = bots._STATE.get("weapon_entry_hook")
        bots._STATE["weapon_entry_hook"] = lambda ent: ENTRY
        self.addCleanup(bots._STATE.__setitem__, "weapon_entry_hook", hook)
        bots._PLAYERS[ENT] = {"hp": 0.0, "dead": True, "pos": [10, 20, 30], "pitch": 0xFEDE, "yaw": 27900}
        self.addCleanup(bots._PLAYERS.pop, ENT, None)
        msg = bots.weapon_drop(ENT)[0]
        o = 2 + len(ENTRY) + 4
        self.assertEqual(struct.unpack_from("<3h3h", msg, o), (10, 20, 30, -290, 27900, 0))
        self.assertEqual(msg[o + 12:o + 18], bytes.fromhex("ff7f0000ff7f"))

    def test_a_bots_gun_is_laid_on_the_ground(self):
        """Oct 24, a player's report. A player's game throws its own gun down (CE updates); for a
        bot the server sends where it lies."""
        hook, send = bots._STATE.get("weapon_entry_hook"), bots._STATE.get("drop_broadcast")
        sent = []
        bots._STATE["weapon_entry_hook"] = lambda ent: ENTRY
        bots._STATE["drop_broadcast"] = sent.extend
        self.addCleanup(bots._STATE.__setitem__, "weapon_entry_hook", hook)
        self.addCleanup(bots._STATE.__setitem__, "drop_broadcast", send)
        saved_bots, timers = dict(bots._STATE["bots"]), list(bots._STATE["timers"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved_bots)))
        self.addCleanup(bots._STATE["timers"].__setitem__, slice(None), timers)
        bots._STATE["bots"][0x2005] = {"hp": 0, "team": 0, "pos": [100.0, 403.0, -50.0], "yaw": 0x9000}
        msg = bots.weapon_drop(0x2005)[0]
        obj = struct.unpack_from("<I", msg, 2 + len(ENTRY))[0]
        new = bots._STATE["timers"][len(timers):]          # the expiry, then the rest updates
        bots._STATE["timers"][:] = [(0.0, fn) for _t, fn in new[1:]]
        bots.run_timers()
        rests = [m for m in sent if m[:2] == b"\xce\x10"]
        self.assertEqual(len(rests), len(bots.DROP_SETTLE))
        o4, _stamp, _f, x, y, z, r0, r1, r2 = struct.unpack_from("<IBf3h3H", rests[0], 2)
        self.assertEqual((o4, x, y, z), (obj, 100, 405, -50))
        self.assertEqual((r0, r1, r2), (0x9000, 0, 0x4000))
        bots._WEAPON_DROPS.pop(obj, None)


class ShieldPickup(unittest.TestCase):
    """Oct 31, a player: the shield's handgun was invisible after
    picking up someone's shield. Official (16.rep, 35.rep): b5 with 0/0,
    then 9c naming the handgun, gun 210, uid 0, 7 and 21."""

    def setUp(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._WEAPON_DROPS[902] = struct.pack("<HHQ", 209, 0x7C32, 0) + bytes(5)
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}

    def tearDown(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._PLAYERS.pop(ENT, None)

    def test_the_handgun_comes_with_it(self):
        out = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 902))
        self.assertEqual([m[0] for m in out], [0xB5, 0xB5, 0xB4, 0x9C])
        # Nov 11, a player: the handgun's own b5 into
        # slot 12 first, as official (96.rep / 97.rep: b5 <e> 0c d200 e107
        # <uid 0> 00 0700 <reserve>), then the shield's into slot 0
        self.assertEqual(out[0][5], 12)
        self.assertEqual(struct.unpack_from("<HHQB", out[0], 6), (210, 2017, 0, 0))
        self.assertEqual(struct.unpack_from("<HH", out[0], 19), (7, 21))
        self.assertEqual(len(out[0]), 23)
        self.assertEqual(out[1][5], 0)
        self.assertEqual(struct.unpack_from("<HH", out[1], len(out[1]) - 4), (0, 0))
        self.assertEqual(struct.unpack("<IQHHH", out[3][1:]), (ENT, 0, 210, 7, 21))

    def test_without_the_handguns_b5(self):
        bots._STATE["shield_pickup_pistol_b5"] = False
        self.addCleanup(bots._STATE.__setitem__, "shield_pickup_pistol_b5", True)
        out = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 902))
        self.assertEqual([m[0] for m in out], [0xB5, 0xB4, 0x9C])


class ShieldOwnDeagle(unittest.TestCase):
    """Nov 23, a player: the shield's handgun as the picker's own Desert Eagle (skin and all), match_settings
    "shield_pistol_own_deagle" (login_flow's shield_pistol_ref_hook)."""

    def setUp(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._WEAPON_DROPS[902] = struct.pack("<HHQ", 209, 0x7C32, 0) + bytes(5)
        bots._PLAYERS[ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        saved = bots._STATE.get("shield_pistol_ref_hook")
        self.addCleanup(bots._STATE.__setitem__, "shield_pistol_ref_hook", saved)

    def tearDown(self):
        bots._WEAPON_DROPS.clear()
        bots._PICKED.clear()
        bots._PLAYERS.pop(ENT, None)

    def test_own_skinned_deagle(self):
        bots._STATE["shield_pistol_ref_hook"] = lambda e: (185, 20538, 0x1234567)
        out = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 902))
        self.assertEqual(out[0][5], 12)
        self.assertEqual(struct.unpack_from("<HHQB", out[0], 6), (185, 20538, 0x1234567, 0))
        self.assertEqual(struct.unpack_from("<HH", out[0], 19), (7, 21))
        self.assertEqual(struct.unpack("<IQHHH", out[3][1:]), (ENT, 0x1234567, 185, 7, 21))

    def test_off_is_the_shields_own(self):
        bots._STATE["shield_pistol_ref_hook"] = lambda e: None
        out = bots.pickup_weapon(ENT, b"\xb3" + struct.pack("<I", 902))
        self.assertEqual(struct.unpack_from("<HHQB", out[0], 6), (210, 2017, 0, 0))

    def test_login_flow_off_by_default(self):
        from sightline_dev import login_flow as lf
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: {k: v for k, v in saved().items() if k != "shield_pistol_own_deagle"}
        self.assertIsNone(lf._shield_pistol_ref(ENT))
        lf.match_settings = lambda: dict(saved(), shield_pistol_own_deagle=True)
        self.assertEqual(lf._shield_pistol_ref(987654), (185, 2003, 0))     # no such player: the plain one

    def test_loadout_shield_block(self):
        """a shield in the loadout: its slot 12 becomes the Desert Eagle (Nov 23, a player's screenshot)"""
        from sightline_dev import login_flow as lf
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        saved_ref = lf._shield_deagle_ref
        self.addCleanup(setattr, lf, "_shield_deagle_ref", saved_ref)
        lf._shield_deagle_ref = lambda aid: (185, 20538, 0x1234567)
        d = {"weapons": [[(209, 0x7C32, 5), 0, []]] + [None] * 11 + [[(210, 2017, 0), 0, []]]}
        lf.match_settings = lambda: dict(saved(), shield_pistol_own_deagle=True)
        self.assertEqual(lf._shield_deagle_block(d, 1)["weapons"][12], [(185, 20538, 0x1234567), 0, []])
        self.assertEqual(d["weapons"][12], [(210, 2017, 0), 0, []])          # the input left as it was
        rifle = {"weapons": [[(1, 1, 5), 0, []]] + [None] * 12}
        self.assertEqual(lf._shield_deagle_block(rifle, 1), rifle)            # no shield: nothing
        lf.match_settings = lambda: {k: v for k, v in saved().items() if k != "shield_pistol_own_deagle"}
        self.assertEqual(lf._shield_deagle_block(d, 1)["weapons"][12], [(210, 2017, 0), 0, []])
