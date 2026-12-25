# SPDX-License-Identifier: AGPL-3.0-only
"""Oct 25 reports: the Ballistic Shield had no handgun (a player), the Syringe
healed nothing (a player)."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow as lf, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class Shield(unittest.TestCase):
    def block(self, gun0):
        d = {"weapons": [None] * 13}
        d["weapons"][0] = [(gun0, 2016, 77), 1, [None] * 5]
        return d

    def test_the_shield_brings_its_pistol_in_slot_12(self):
        d = lf._shield_pistol(self.block(209))
        self.assertEqual(d["weapons"][12], [(210, 2017, 0), 0, []])

    def test_other_guns_leave_slot_12_empty(self):
        d = lf._shield_pistol(self.block(100))
        self.assertIsNone(d["weapons"][12])

    @unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
    def test_block_round_trip_and_its_ammo(self):
        saved = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        lf.REPLAY_PATH = str(REPLAY)
        d = lf._recorded_block()
        d = lf._shield_pistol(dict(d, weapons=[None] * 13) | {"weapons": self.block(209)["weapons"]})
        block = lf.build_loadout_block(d)
        back, _end = lf.parse_loadout_block(block, 0)
        self.assertEqual(tuple(back["weapons"][12][0]), (210, 2017, 0))
        p = matchstate.Player(b"s" * 16, 5, "s", 0x4b1, 0, None)
        self.addCleanup(matchstate.MATCH.players.clear)
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players[p.launch_id] = p
        self.addCleanup(setattr, lf, "loadout_block", lf.loadout_block)
        lf.loadout_block = lambda aid: block
        msg = lf._ammo_of(0x4b1, 0)
        self.assertEqual(struct.unpack_from("<IQHHH", msg, 1), (0x4b1, 0, 210, 7, 21))


class Syringe(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        lf.bots._PLAYERS.clear()
        lf.bots._STATE["finished"] = False
        self.sent, self.mine = [], []
        self.addCleanup(setattr, lf, "_broadcast", lf._broadcast)
        lf._broadcast = self.sent.extend
        session = type("S", (), {"push": self.mine.append})()
        self.me = matchstate.Player(b"q" * 16, 7, "q", 0x4c1, 1, session)
        matchstate.MATCH.players[self.me.launch_id] = self.me
        lf.bots.reset_player(0x4c1)
        self.addCleanup(setattr, lf, "loadout_block", lf.loadout_block)
        lf.loadout_block = lambda aid: b""

    def use(self):
        return lf.use_syringe(self.me, b"\x9b\x01\x03" + struct.pack("<H", 235) + bytes(12))

    def test_heals_50_up_to_100_and_counts_down(self):
        lf.bots._PLAYERS[0x4c1]["hp"] = 30.0
        self.assertTrue(self.use())
        self.assertEqual(self.sent[-1], b"\xb9" + struct.pack("<IBf", 0x4c1, 8, 80.0))
        self.assertEqual(struct.unpack_from("<IQHHH", self.mine[-1], 1)[2:], (235, 0, 1))
        self.assertTrue(self.use())
        self.assertEqual(struct.unpack_from("<f", self.sent[-1], 6)[0], 100.0)
        self.assertEqual(struct.unpack_from("<IQHHH", self.mine[-1], 1)[4], 0)
        n = len(self.sent)
        self.use()                                   # none left
        self.assertEqual(len(self.sent), n)
        lf.bots.reset_player(0x4c1)                  # a new life: two again
        lf.bots._PLAYERS[0x4c1]["hp"] = 10.0
        self.use()
        self.assertEqual(struct.unpack_from("<f", self.sent[-1], 6)[0], 60.0)

    def test_the_second_syringe_comes_into_the_hand(self):
        # official: SyncBulletCount 1/0 about 15.5 s after the first use
        import time
        self.addCleanup(setattr, lf, "SYRINGE_REFILL_SECONDS", lf.SYRINGE_REFILL_SECONDS)
        lf.SYRINGE_REFILL_SECONDS = 0.05
        lf.bots._PLAYERS[0x4c1]["hp"] = 30.0
        self.use()
        self.assertEqual(struct.unpack_from("<IQHHH", self.mine[-1], 1)[3:], (0, 1))
        time.sleep(0.3)
        self.assertEqual(struct.unpack_from("<IQHHH", self.mine[-1], 1)[2:], (235, 1, 0))
        self.use()
        self.assertEqual(struct.unpack_from("<IQHHH", self.mine[-1], 1)[3:], (0, 0))
        n = len(self.mine)
        time.sleep(0.3)
        self.assertEqual(len(self.mine), n)              # none left: nothing more

    def test_a_picked_up_syringe_gives_one_more_use(self):
        """Dec 16, a player's report: a loot Syringe
        (item 5018, Cyborg / Battle Royale) picked up after both uses was in hand and refused."""
        self.addCleanup(setattr, lf, "_ammo_state", lf._ammo_state)
        lf._ammo_state = lambda ent: {}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        settings = {}
        lf.match_settings = lambda: settings
        lf.bots._PLAYERS[0x4c1]["hp"] = 10.0
        self.use(); self.use()                       # both of the life's uses
        lf._loot_nade(0x4c1, 5018)                   # one from the ground
        lf.bots._PLAYERS[0x4c1]["hp"] = 10.0
        n = len(self.sent)
        self.use()
        self.assertEqual(len(self.sent), n + 1)      # it healed
        self.assertEqual(struct.unpack_from("<f", self.sent[-1], 6)[0], 60.0)
        n = len(self.sent)
        self.use()                                   # and nothing more without another pickup
        self.assertEqual(len(self.sent), n)
        settings["loot_syringe_refills_use"] = False
        lf._loot_nade(0x4c1, 5018)
        self.use()
        self.assertEqual(len(self.sent), n)          # off: as before

    def test_no_refill_after_a_death(self):
        import time
        self.addCleanup(setattr, lf, "SYRINGE_REFILL_SECONDS", lf.SYRINGE_REFILL_SECONDS)
        lf.SYRINGE_REFILL_SECONDS = 0.05
        self.use()
        n = len(self.mine)
        lf.bots._PLAYERS[0x4c1]["dead"] = True
        time.sleep(0.3)
        self.assertEqual(len(self.mine), n)

    def test_grenades_are_not_syringes(self):
        self.assertFalse(lf.use_syringe(self.me, b"\x9b\x00" + struct.pack("<IH", 0x4c1, 220) + bytes(56)))

    def test_the_dead_dont_heal(self):
        lf.bots._PLAYERS[0x4c1].update(hp=0.0, dead=True)
        self.assertTrue(self.use())
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()


class ShieldPickups(unittest.TestCase):
    """Nov 1 review of 3a4e5eaa: after a shield, another gun picked up kept
    the shield's handgun in slot 12 (kill drops refilled it), and with ammo
    tracking off a picked-up shield's ammo went out as gun 209 0/0."""

    ENT = 0x4D1

    def setUp(self):
        import time
        self.time = time
        lf.bots._PICKED.clear()
        lf.bots._PLAYERS[self.ENT] = {"hp": 100.0, "dead": False, "spawned_at": time.monotonic() - 5}
        self.addCleanup(lf.bots._PICKED.clear)
        self.addCleanup(lf.bots._PLAYERS.pop, self.ENT, None)

    def pick(self, gun, uid, mag, reserve):
        lf.bots._PICKED[self.ENT] = (self.time.monotonic(), gun, uid, (mag, reserve))

    def test_a_gun_picked_up_after_a_shield_takes_its_handgun_away(self):
        st = {0: [lf.SHIELD_GUN, 77, 0, 0, 0, 0]}
        lf._shield_pistol_ammo(st)
        lf.bots._PLAYERS[self.ENT]["ammo"] = st
        self.pick(5, 0x99, 30, 60)                       # a K2C
        lf.ammo_picked_gun(self.ENT)
        self.assertNotIn(lf.SHIELD_PISTOL_SLOT, st)
        self.assertEqual(st[0][:4], [5, 0x99, 30, 60])
        guns = [struct.unpack_from("<IQHHH", m, 1)[2] for m in lf.ammo_refill(self.ENT)]
        self.assertNotIn(lf.SHIELD_PISTOL, guns)

    def test_a_picked_up_shield_brings_it(self):
        st = {0: [5, 0x99, 30, 60, 30, 90]}
        lf.bots._PLAYERS[self.ENT]["ammo"] = st
        self.pick(lf.SHIELD_GUN, 0x55, 0, 0)
        lf.ammo_picked_gun(self.ENT)
        self.assertEqual(st[lf.SHIELD_PISTOL_SLOT][0], lf.SHIELD_PISTOL)

    def test_tracking_off_a_picked_up_shield_shows_its_handgun(self):
        saved = lf._ammo_tracking
        self.addCleanup(setattr, lf, "_ammo_tracking", saved)
        lf._ammo_tracking = lambda: False
        self.pick(lf.SHIELD_GUN, 0x55, 0, 0)
        msg = lf._ammo_of(self.ENT, 0)
        _e, uid, gun, mag, reserve = struct.unpack_from("<IQHHH", msg, 1)
        self.assertEqual((uid, gun), (0, lf.SHIELD_PISTOL))
        self.assertGreater(mag, 0)
