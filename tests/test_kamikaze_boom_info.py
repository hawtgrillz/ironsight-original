# SPDX-License-Identifier: AGPL-3.0-only
import struct
import unittest

from sightline_dev import drones

OBJ = 0x7A5C0001


def _pos12(x, y, z):
    return struct.pack("<3h3h", x, y, z, 0, 0, 0)


def _report(obj, pos):
    return (b"\x8f" + struct.pack("<IB", obj, 3) + bytes(4) + struct.pack("<III", 0x08, 0x44, 6)
            + bytes(10) + struct.pack("<3f", *pos) + bytes(12))


class BoomInfo(unittest.TestCase):
    def setUp(self):
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0}

    def tearDown(self):
        drones._OBJ.pop(OBJ, None)

    def test_still_time_counts_from_the_last_move(self):
        o = drones._OBJ[OBJ]
        for t, x in ((101.0, 0), (101.1, 50), (101.2, 100), (101.3, 101), (101.6, 100)):
            drones._note_moved(o, _pos12(x, 0, 0), t)
            o["last12"] = _pos12(x, 0, 0)
        info = drones.boom_info(_report(OBJ, (100.0, 0.0, 0.0)), now=101.7)
        self.assertEqual(info["drone"], 8)
        self.assertEqual(info["flight_ms"], 1700)
        self.assertEqual(info["still_ms"], 500)          # moved last at 101.2
        self.assertEqual(info["since_update_ms"], 100)
        self.assertEqual(info["dist"], 0.0)

    def test_states_are_kept_with_their_time(self):
        drones.object_state(b"\x99\x01" + struct.pack("<II", OBJ, 5))
        drones.object_state(b"\x99\x01" + struct.pack("<II", OBJ, 7))
        info = drones.boom_info(_report(OBJ, (0.0, 0.0, 0.0)), now=101.0)
        self.assertEqual([s for s, _ms in info["states"]], [5, 7])

    def test_not_a_kamikaze_or_not_an_end(self):
        drones._OBJ[OBJ]["drone"] = 9
        self.assertIsNone(drones.boom_info(_report(OBJ, (0.0, 0.0, 0.0))))
        drones._OBJ[OBJ]["drone"] = 8
        bad = bytearray(_report(OBJ, (0.0, 0.0, 0.0)))
        bad[5] = 0
        self.assertIsNone(drones.boom_info(bytes(bad)))


class Stalled(unittest.TestCase):
    """A Blade that stops in flight goes off (Nov 11)."""
    def setUp(self):
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0,
                            "state_times": [(4, 180)]}

    def tearDown(self):
        drones._OBJ.pop(OBJ, None)

    def fly(self, xs, t=101.0):
        o = drones._OBJ[OBJ]
        for x in xs:
            drones._note_moved(o, _pos12(x, 50, -20), t)
            o["last12"] = _pos12(x, 50, -20)
            t += 0.035
        return t

    def test_goes_off_where_it_stopped(self):
        t = self.fly([0, 100, 200, 300, 300, 300])
        out = drones.stalled(0x501, now=t + 0.05)
        self.assertEqual(len(out), 1)
        owner, gun, obj, pos, msgs = out[0]
        self.assertEqual((owner, gun, obj, pos), (0x501, 9111, OBJ, (300.0, 50.0, -20.0)))
        self.assertEqual(msgs[0][:14], b"\x99\x01" + struct.pack("<III", OBJ, 1, 0))
        self.assertEqual(struct.unpack_from("<3f", msgs[1], 5), (300.0, 50.0, -20.0))
        self.assertNotIn(OBJ, drones._OBJ)
        self.assertEqual(drones.object_activate(_report(OBJ, (1.0, 2.0, 3.0)), 0x501), [])   # its owner's late 8f 03

    def test_still_flying_or_not_yet_launched(self):
        t = self.fly([0, 100, 200, 300])
        self.assertEqual(drones.stalled(0x501, now=t + 1.0), [])
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0,
                            "state_times": [(4, 180)]}
        t = self.fly([0, 0, 0, 0])                   # never moved
        self.assertEqual(drones.stalled(0x501, now=t + 1.0), [])
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0}
        t = self.fly([0, 100, 200, 300, 300, 300])   # no state from its owner yet
        self.assertEqual(drones.stalled(0x501, now=t + 1.0, need_state=True), [])

    def test_into_a_wall_before_its_game_reports_it_flying(self):
        """Nov 12, a player ('lagged blade drone'): launched a metre from a
        wall, their game never sent state 4; it goes off where it stopped."""
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0}
        t = self.fly([0, 60, 100, 100, 100])
        out = drones.stalled(0x501, now=t + 0.05, need_state=False)
        self.assertEqual([(o[2], o[3]) for o in out], [(OBJ, (100.0, 50.0, -20.0))])

    def test_only_the_blade_and_only_its_owner(self):
        t = self.fly([0, 100, 200, 300, 300, 300])
        self.assertEqual(drones.stalled(0x777, now=t + 1.0), [])
        drones._OBJ[OBJ]["drone"] = 17               # a Firefly
        self.assertEqual(drones.stalled(0x501, now=t + 1.0), [])


if __name__ == "__main__":
    unittest.main()
