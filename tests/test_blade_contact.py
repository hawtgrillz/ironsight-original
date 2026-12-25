# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 9, a player: a Blade that reaches an enemy in the server's newest view goes off there
(match_settings "blade_contact_boom" = radius)."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import drones, login_flow  # noqa: E402

OBJ = 0x7A01


def _pos12(x, y, z):
    return struct.pack("<3h3h", x, y, z, 0, 0, 0)


class Contact(unittest.TestCase):
    def setUp(self):
        drones._OBJ[OBJ] = {"drone": 8, "owner": 0x501, "called": True, "called_at": 100.0, "flown": True,
                            "last12": _pos12(300, 150, -20)}

    def tearDown(self):
        drones._OBJ.pop(OBJ, None)

    def test_goes_off_on_an_enemy(self):
        out = drones.contact(0x501, [(0x900, (1000.0, 0.0, 0.0)), (0x901, (380.0, 60.0, -20.0))], 120.0)
        self.assertEqual(len(out), 1)
        owner, gun, obj, pos, msgs = out[0]
        self.assertEqual((owner, gun, obj, pos), (0x501, 9111, OBJ, (300.0, 150.0, -20.0)))
        self.assertEqual(msgs[0][:2], b"\x99\x01")
        self.assertNotIn(OBJ, drones._OBJ)

    def test_not_near_or_above_or_not_flying(self):
        self.assertEqual(drones.contact(0x501, [(0x901, (500.0, 60.0, -20.0))], 120.0), [])
        self.assertEqual(drones.contact(0x501, [(0x901, (300.0, -200.0, -20.0))], 120.0), [])   # far below
        self.assertEqual(drones.contact(0x777, [(0x901, (300.0, 60.0, -20.0))], 120.0), [])     # not its owner
        drones._OBJ[OBJ]["flown"] = False
        self.assertEqual(drones.contact(0x501, [(0x901, (300.0, 60.0, -20.0))], 120.0), [])
        drones._OBJ[OBJ]["flown"] = True
        drones._OBJ[OBJ]["drone"] = 17
        self.assertEqual(drones.contact(0x501, [(0x901, (300.0, 60.0, -20.0))], 120.0), [])
        self.assertIn(OBJ, drones._OBJ)


class Targets(unittest.TestCase):
    def test_living_enemies_only(self):
        players = {0x501: {"team": 0, "pos": [0, 0, 0]}, 0x502: {"team": 0, "pos": [1, 0, 0]},
                   0x503: {"team": 1, "pos": [2, 0, 0]}, 0x504: {"team": 1, "pos": [3, 0, 0], "dead": True}}
        bots_ = {0x900: {"team": 1, "hp": 100, "pos": [4, 0, 0]}, 0x901: {"team": 1, "hp": 0, "pos": [5, 0, 0]},
                 0x902: {"team": 0, "hp": 100, "pos": [6, 0, 0]}}
        with mock.patch.object(login_flow.bots, "_PLAYERS", players), \
                mock.patch.dict(login_flow.bots._STATE, {"bots": bots_, "ffa": False}):
            self.assertEqual(sorted(e for e, _p in login_flow._blade_targets(0x501)), [0x503, 0x900])
        with mock.patch.object(login_flow.bots, "_PLAYERS", players), \
                mock.patch.dict(login_flow.bots._STATE, {"bots": bots_, "ffa": True}):
            self.assertEqual(sorted(e for e, _p in login_flow._blade_targets(0x501)), [0x502, 0x503, 0x900, 0x902])


if __name__ == "__main__":
    unittest.main()
