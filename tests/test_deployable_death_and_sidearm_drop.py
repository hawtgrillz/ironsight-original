# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player (the test server, Rust TDM):
  - dying with a deployable drone (LaWS, ...) in hand before placing it: no pickups after. Nothing of ours refuses
    them (pickup's drone gate is for the driven drones only); with "deployable_ends_at_death" the carried drone ends
    at the death (b8 <drone> 03), not at the respawn;
  - a dropped secondary (a skinned SPAS-12) shows the default look: the server's drop carries the sidearm's own item
    (its skin), exactly as a primary's; pinned here."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots, drones = lf.bots, lf.drones
ME = 0x4F7
LAWS = 15


class CarriedDeployable(unittest.TestCase):
    def setUp(self):
        self.settings = {"deployable_refund_at_respawn": True}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        saved_obj, saved_p = dict(drones._OBJ), dict(drones._P)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved_obj)))
        self.addCleanup(lambda: (drones._P.clear(), drones._P.update(saved_p)))
        self.addCleanup(bots._PLAYERS.pop, ME, None)
        bots._PLAYERS[ME] = {"team": 1, "dead": True, "hp": 0.0, "pos": [0, 0, 0]}
        drones._OBJ[0x6F01] = {"owner": ME, "slot": 0, "drone": LAWS, "called": True}
        drones._P[ME] = {"used": [True, False, False], "drops": {}}

    def test_not_a_driven_drone(self):
        self.assertFalse(drones.piloting(ME))          # pickup()'s only drone gate stays open

    def test_ends_at_the_death(self):
        self.settings["deployable_ends_at_death"] = True
        out = lf._deployable_at_death(ME, 0x2001)
        self.assertEqual(out, [b"\xb8" + struct.pack("<IBf", 0x6F01, 3, 0.0)])
        self.assertNotIn(0x6F01, drones._OBJ)
        self.assertFalse(drones._P[ME]["used"][0])     # refunded, as at the respawn
        self.assertEqual(drones.unplaced_left_behind(ME), [])      # nothing left for the respawn

    def test_through_the_kill(self):
        self.settings["deployable_ends_at_death"] = True
        msgs = bots._death_hooks(ME, 0x2001)
        self.assertIn(b"\xb8" + struct.pack("<IBf", 0x6F01, 3, 0.0), msgs)

    def test_off_as_before(self):
        self.assertEqual(lf._deployable_at_death(ME, 0x2001), [])
        self.assertIn(0x6F01, drones._OBJ)                          # the respawn ends it, as before
        self.assertEqual(len(drones.unplaced_left_behind(ME)), 1)

    def test_a_bots_death_is_not_touched(self):
        self.settings["deployable_ends_at_death"] = True
        self.assertEqual(lf._deployable_at_death(0x2001, ME), [])


class P:
    def __init__(self, ent):
        self.entity, self.account_id, self.launch_id = ent, 77, 9477


class SidearmDrop(unittest.TestCase):
    def entry(self, held):
        ak = [(18, 30129, 1111), 1, [None] * 5]                 # a skinned AK-47 (official item)
        spas = [(191, 41234, 2222), 1, [None] * 5]              # the SPAS-12 in the sidearm slot, its skin item
        d = {"weapons": [ak, spas] + [None] * 11}
        with mock.patch.object(lf, "match_settings", lambda: {"drop_held_secondary": True}), \
                mock.patch.object(lf, "life_loadout_block", lambda p: b"x"), \
                mock.patch.object(lf, "parse_loadout_block", lambda b, o: (d, 0)), \
                mock.patch.object(lf, "_held_slot", lambda e: held), \
                mock.patch.object(lf.matchstate.MATCH, "players", {9477: P(ME)}), \
                mock.patch.dict(bots._STATE, {"role_mode": None}):
            return lf._weapon_entry_of(ME)

    def test_the_secondary_keeps_its_skin_item(self):
        e = self.entry(1)
        self.assertEqual(struct.unpack_from("<HHQ", e, 0), (191, 41234, 0))   # its own item, uid 0 as every drop
        self.assertEqual(e[12], 1)                                              # with its parts, as a primary's

    def test_the_same_as_a_primary(self):
        e = self.entry(0)
        self.assertEqual(struct.unpack_from("<HHQ", e, 0), (18, 30129, 0))


if __name__ == "__main__":
    unittest.main()
