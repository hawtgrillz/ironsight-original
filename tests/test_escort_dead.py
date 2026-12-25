# SPDX-License-Identifier: AGPL-3.0-only
"""A shot-down Escort Drone stays down (Nov 23). Its owner's game goes on stepping it; with
"escort_dead_no_state" those steps go to no one once it's destroyed."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import drones  # noqa: E402


class DeadEscort(unittest.TestCase):
    def setUp(self):
        saved = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved)))
        self.obj = 0x7E51
        drones._OBJ[self.obj] = {"owner": 0x401, "drone": 13, "called": True, "hp": 400.0}

    def step(self, state, quiet=True):
        return drones.object_state(b"\x99\x01" + struct.pack("<II", self.obj, state), 0x401, dead_escorts_quiet=quiet)

    def test_alive_steps_echo(self):
        self.assertEqual(len(self.step(5)), 1)
        self.assertEqual(self.step(5), [])            # asked again: dropped as before
        self.assertEqual(len(self.step(6)), 1)

    def test_destroyed_steps_go_nowhere(self):
        self.assertEqual(len(self.step(5)), 1)
        drones._OBJ[self.obj]["destroyed"] = True
        drones._OBJ[self.obj]["hp"] = 0.0
        self.assertEqual(self.step(6), [])
        self.assertEqual(self.step(3), [])

    def test_off_by_default(self):
        drones._OBJ[self.obj]["destroyed"] = True
        self.assertEqual(len(self.step(6, quiet=False)), 1)


if __name__ == "__main__":
    unittest.main()
