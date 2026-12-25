# SPDX-License-Identifier: AGPL-3.0-only
"""Team Battle Royale's drone box drops (Dec 18): picking one up puts its drone in the picker's slot,
charged and ready (ChangeDroneSlot fc, then DronePoint c9). Before, the pickup only took the drop away."""
import os
import struct
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones, login_flow as lf  # noqa: E402

ENT = 0x7E01


class DronePickup(unittest.TestCase):
    def setUp(self):
        self.settings = {"tbr_royale": True, "tbr_drone_drops": True}
        self.mode = lf.TBR_MODE
        self.sent, self.own = [], []
        self.me = SimpleNamespace(account_id=71, entity=ENT, launch_id=b"T" * 16)
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_knock_match_mode", lambda: self.mode),
                  mock.patch.object(lf, "_entity_of", lambda s: ENT),
                  mock.patch.object(lf, "_player_of", lambda s: self.me),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.own.extend(msgs)),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None),
                  mock.patch.object(lf, "_player_score", lambda e: 0)):
            p.start()
            self.addCleanup(p.stop)
        drones.join(ENT, [None, None, None])
        self.addCleanup(drones._P.pop, ENT, None)

    def lay(self, item):
        msg = bots.place_item(item, (0, 0, 0))
        obj = struct.unpack_from("<I", msg, 2 + 2 + 2 + 8)[0]
        self.addCleanup(bots._DROPS.pop, obj, None)
        self.addCleanup(bots._DROP_ITEMS.pop, obj, None)
        return obj

    def take(self, item):
        obj = self.lay(item)
        return obj, lf.pickup(SimpleNamespace(), b"\xb3" + struct.pack("<I", obj))

    def test_the_drone_goes_in_its_slot_ready(self):
        obj, _ = self.take(5501)                                   # Spy Drone: drone 1, itemslot 11 -> slot 0
        self.assertIn(b"\xb4" + struct.pack("<II", ENT, obj), self.sent)   # the drop goes, for everyone
        fc = [m for m in self.own if m[:1] == b"\xfc"]
        self.assertEqual(fc, [b"\xfc" + struct.pack("<HIHB", 1, 0, 1000, 1)])
        self.assertEqual(self.own[-1][:1], b"\xc9")                # the points after it
        self.assertNotIn(b"\xfc", {m[:1] for m in self.sent})      # fc is the picker's alone
        self.assertEqual(drones.ready(ENT), [1, 0, 0])
        _all, owner = drones.reserve(ENT, 0)                       # and it can be called
        self.assertTrue(owner)

    def test_a_top_tier_drone(self):
        self.take(5574)                                            # Metal Reaper: drone 14, itemslot 13 -> slot 2
        self.assertEqual(self.own[0], b"\xfc" + struct.pack("<HIHB", 14, 2, 4400, 1))
        self.assertEqual(drones.ready(ENT), [0, 0, 1])

    def test_used_then_another_box(self):
        self.take(5503)
        drones._P[ENT]["used"][0] = True                           # called
        self.assertEqual(drones.points(ENT)[0], 0)
        self.own.clear()
        self.take(5501)
        self.assertEqual(drones.ready(ENT), [1, 0, 0])
        self.assertEqual(self.own[0][:3], b"\xfc\x01\x00")

    def test_off_or_another_mode_gives_nothing(self):
        self.settings["tbr_drone_pickup_gives"] = False
        obj, _ = self.take(5501)
        self.assertIn(b"\xb4" + struct.pack("<II", ENT, obj), self.sent)   # still taken away
        self.assertEqual(self.own, [])
        self.assertEqual(drones._P[ENT]["slots"], [None, None, None])
        self.settings.pop("tbr_drone_pickup_gives")
        self.mode = 1
        self.take(5501)
        self.assertEqual(self.own, [])

    def test_every_box_drone_is_mapped(self):
        self.assertEqual({i for i, _w in lf.TBR_DROPS if i}, set(lf.TBR_DRONE_ITEMS))
        for item, (drone, slot) in lf.TBR_DRONE_ITEMS.items():
            self.assertIn(drone, drones.DRONES)
            self.assertIn(slot, (0, 1, 2))

    def test_a_real_tbr_player_has_no_drone_state(self):
        # 49 is one of NO_DRONE_MODES: the join runs drones.leave, so in a real match the picker had no
        # drone state and the box gave nothing
        drones._P.pop(ENT, None)
        self.take(5501)
        self.assertEqual(self.own[0], b"\xfc" + struct.pack("<HIHB", 1, 0, 1000, 1))
        self.assertEqual(drones.ready(ENT), [1, 0, 0])
        _all, owner = drones.reserve(ENT, 0)
        self.assertTrue(owner)

    def test_the_join_in_tbr_leaves_no_drone_state(self):
        self.assertIn(lf.TBR_MODE, lf.NO_DRONE_MODES)

    def test_a_new_loadout_drops_the_given_drone(self):
        self.take(5501)
        drones.refresh(ENT, [(3, 0, 0), None, None])
        self.assertNotIn("granted", drones._P[ENT])


if __name__ == "__main__":
    unittest.main()
