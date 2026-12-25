# SPDX-License-Identifier: AGPL-3.0-only
"""The Striker (drone 6, launchtype "strike", callquantity 3): three planes,
each to the point picked for it on the tablet map. Official call:
75.rep at 310994 ms (entity 0x628, player id
0x2bcd03, reserved object 0x63b; official plane objects 0x647, 0x64b, 0x64d).
Oct 25, a player: one plane, bombing the middle of the map."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import drones  # noqa: E402

ENT, PID = 0x628, 0x2BCD03
A2 = bytes.fromhex(
    "a23b060000c5c645c50a8e814306485bc568b85ebfc020b5c00000000039f8c93d7dc578bcf1b87e3f"
    "030020cbc300000000ff4f574501c073440000000000fc804500a8acc400000000ff1b4ac5")
OFFICIAL_A1 = [bytes.fromhex(h) for h in (
    "a1060047060000c5c645c50a8e814306485bc568b85ebfc020b5c00000000039f8c93d7dc578bcf1b87e3f"
    "0020cbc300000000ff4f57450000000003cd2b00",
    "a106004b060000c5c645c50a8e814306485bc568b85ebfc020b5c00000000039f8c93d7dc578bcf1b87e3f"
    "01c073440000000000fc80450000000003cd2b00",
    "a106004d060000c5c645c50a8e814306485bc568b85ebfc020b5c00000000039f8c93d7dc578bcf1b87e3f"
    "00a8acc400000000ff1b4ac50000000003cd2b00")]
OFFICIAL_D1 = [bytes.fromhex(h) for h in (
    "d1470600007713ce401000000044000000ffff00004804000000020000000000eee7c60078fe45ff4f5745000000000000b4c200000000",
    "d14b0600001715ce401000000044000000ffff000048040000000200000000001ae4c600e0004600fc8045000000000000b4c200000000",
    "d14d060000c716ce401000000044000000ffff0000480400000002000000000016e7c600580246ff1b4ac5000000000000b4c200000000")]
OFFICIAL_B1 = [bytes.fromhex(h) for h in (
    "b10306009f15f44b010d0000000047060000098ccf1f740d0000ffbf00009e8c0d7e5bff28060000"
    "000000006afe0000740d02000000ffffffff000000000000",
    "b10306009f15f44b010d000000004b060000f38d38201f100000ffbf00009e8c0d7e5bff28060000"
    "00000000cf0300001f1002000000ffffffff000000000000",
    "b10306009f15f44b010d000000004d060000758c96205ff30000ffbf00009e8c0d7e5bff28060000"
    "000000009bfa00005ff302000000ffffffff000000000000")]


def _obj(msg: bytes, obj: int, at: int) -> bytes:
    return msg[:at] + struct.pack("<I", obj) + msg[at + 4:]


class Striker(unittest.TestCase):
    def setUp(self):
        drones.reset()
        drones.SPEED[0] = 1.0
        drones.join(ENT, [None, None, (6, 0x159F, 0x0D014BF4)], now=0.0)
        _all, mine = drones.reserve(ENT, 2, 0, now=2000.0)
        self.obj = struct.unpack_from("<I", mine[0], 6)[0]
        to_all, self.mine = drones.call(ENT, _obj(A2, self.obj, 1), 0, now=2000.0, player_id=PID)
        self.first = [m for m in to_all if m[:1] == b"\xa1"]

    def tearDown(self):
        drones.reset()

    def planes(self):
        later = []
        for t in (2000.1, 2000.39, 2000.4, 2000.79, 2000.8, 2001.0):
            later += [(t, m) for m in drones.due_announcements(now=t) if m[:1] == b"\xa1"]
        return later

    def test_three_planes_400_ms_apart_each_to_its_point(self):
        self.assertEqual(len(self.first), 1)
        later = self.planes()
        self.assertEqual([t for t, _m in later], [2000.4, 2000.8])
        a1s = self.first + [m for _t, m in later]
        objs = [struct.unpack_from("<I", m, 3)[0] for m in a1s]
        self.assertEqual(objs[0], self.obj)                   # the first on the reserved object
        self.assertEqual(len(set(objs)), 3)
        for mine, official, obj in zip(a1s, OFFICIAL_A1, objs):
            self.assertEqual(len(mine), 63)
            self.assertEqual(mine, _obj(official, obj, 3))    # byte for byte, but the object id
        self.assertEqual(self.planes(), [])                    # once

    def test_each_plane_announced_with_its_target(self):
        later = self.planes()
        objs = [self.obj] + [struct.unpack_from("<I", m, 3)[0] for _t, m in later]
        for i, obj in enumerate(objs):
            d1 = _obj(OFFICIAL_D1[i], obj, 1)
            if i == 0:
                self.assertTrue(drones.activated(ENT, d1))     # the slot's release, plane 1 only
            else:
                self.assertEqual(drones.activated(ENT, d1), [])
            b1 = drones.announce_active(ENT, d1)
            want = _obj(OFFICIAL_B1[i], obj, 14)
            self.assertEqual(len(b1), 1)
            self.assertEqual(b1[0][:24], want[:24])           # drone, item, uid, object, position
            # yaw -90.0: ours -16384, official -16385 (0.005 degrees)
            self.assertLessEqual(abs(struct.unpack_from("<h", b1[0], 26)[0] - (-16385)), 1)
            self.assertEqual(b1[0][28:], want[28:])           # direction, owner, target, tail

    def test_planes_are_the_owners_drones(self):
        later = self.planes()
        for _t, m in later:
            obj = struct.unpack_from("<I", m, 3)[0]
            self.assertTrue(drones.is_drone_object(obj))
            self.assertEqual(drones.owner_of(obj), ENT)
            self.assertTrue(drones.may_fire(drones.drone_of(obj), 9110))
            # its bomb (C 96 9110) is announced like plane 1's
            c96 = b"\x96" + struct.pack("<IH", obj, 9110) + bytes(52) + struct.pack("<I", 1500)
            fired = drones.shell(c96, lambda: 0x9999, ENT)
            self.assertIsNotNone(fired)
            self.assertEqual(fired[4][-6:], struct.pack("<I", obj) + b"\x00\x00")

    def test_a_plane_object_cannot_be_called(self):
        later = self.planes()
        obj = struct.unpack_from("<I", later[0][1], 3)[0]
        self.assertEqual(drones.call(ENT, _obj(A2, obj, 1), 0, now=2002.0, player_id=PID), ([], []))

    def test_orca_gets_its_call_position(self):
        """87.rep: Orca carrier (23), 42-byte a2: one a1 whose target is the
        a2's position, f32 0 where other drones have their HP."""
        drones.join(0x77B, [None, None, (23, 0xFFFF, 0x0D9C36C5)], now=0.0)
        _all, mine = drones.reserve(0x77B, 2, 0, now=5000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        a2 = bytes.fromhex("a2b40900002d0a0e45300b1844da0b924500000000785d28c300000000cc834e3e0000000067bd7abf00")
        to_all, _mine = drones.call(0x77B, _obj(a2, obj, 1), 0, now=5000.0, player_id=0x60D7D)
        a1 = next(m for m in to_all if m[:1] == b"\xa1")
        official = bytes.fromhex("a11700b40900002d0a0e45300b1844da0b924500000000785d28c300000000cc834e3e00000000"
                                 "67bd7abf2d0a0e45300b1844da0b9245000000007d0d0600")
        self.assertEqual(a1, _obj(official, obj, 3))
        self.assertEqual([m for m in drones.due_announcements(now=5001.0) if m[:3] == b"\xa1\x17\x00"], [])


if __name__ == "__main__":
    unittest.main()
