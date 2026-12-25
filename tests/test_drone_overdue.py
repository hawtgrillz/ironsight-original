# SPDX-License-Identifier: AGPL-3.0-only
"""A drone whose end never came is ended by the server (Oct 31: an indestructible LAWS)."""
import struct
import time
import unittest

from sightline_dev import drones


class Overdue(unittest.TestCase):
    def setUp(self):
        self.saved = dict(drones._OBJ)
        drones._OBJ.clear()
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(self.saved)))
        del drones.OVERDUE_LOG[:]

    def add(self, obj, drone, age):
        drones._OBJ[obj] = {"drone": drone, "owner": 0x501, "called": True,
                            "called_at": time.monotonic() - age, "hp": 300.0}

    def test_laws_past_its_time_ends_with_its_blast(self):
        self.add(0x47a8, 15, 60 + drones.OVERDUE_SECONDS + 1)
        out = drones.duration_ends()
        self.assertEqual([m[:2] for m in out], [b"\x99\x01", b"\x8f\xa8"])
        self.assertNotIn(0x47a8, drones._OBJ)
        self.assertEqual(drones.OVERDUE_LOG[-1][:2], (0x47a8, 15))

    def test_a_spy_drone_gets_b8(self):
        self.add(0x5000, 1, 40 + drones.OVERDUE_SECONDS + 1)
        out = drones.duration_ends()
        self.assertEqual(out, [b"\xb8" + struct.pack("<IBf", 0x5000, 3, 300.0)])

    def test_not_before_time_nor_endless_nor_destroyed(self):
        self.add(1, 15, 60 + drones.OVERDUE_SECONDS - 2)
        self.add(2, 96, 10000)                  # 20 minutes: left alone
        self.add(3, 15, 1000)
        drones._OBJ[3]["destroyed"] = True
        self.assertEqual(drones.duration_ends(), [])


class MatchEnd(Overdue):
    """Nov 2, a player: no Victory text on the end overlay after calling the
    Metal Reaper: the driver gets their soldier back just before 3b 0e.
    Nov 5: every other drone stays as it is, as on the official
    server (776 drones up at official match ends, none ended by the end)."""

    def test_the_driver_comes_back_and_other_drones_stay(self):
        self.add(0x7f6, 14, 20)                  # a Metal Reaper, 20 s in, driven
        drones._OBJ[0x7f6]["controlled"] = True
        self.add(0x87f, 3, 5)                    # a UAV
        self.add(0x880, 1, 5)                    # a Spy drone
        self.add(0x881, 33, 5)                   # a walker nobody drives
        self.add(0x900, 15, 5)
        drones._OBJ[0x900]["destroyed"] = True   # already gone: nothing more
        out = drones.end_all()
        self.assertEqual([m[:1] for m in out], [b"\x99", b"\x8f", b"\x9e"])
        self.assertEqual(out[2], b"\x9e" + struct.pack("<II", 0x7f6, 0x501))
        self.assertNotIn(0x7f6, drones._OBJ)
        for obj in (0x87f, 0x880, 0x881):
            self.assertIn(obj, drones._OBJ)
            self.assertFalse(drones._OBJ[obj].get("destroyed"))
        self.assertEqual(drones.end_all(), [])   # the next player's end: nothing left


if __name__ == "__main__":
    unittest.main()
