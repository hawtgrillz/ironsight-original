# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player's report. drones.piloting and
match_settings "drone_no_pickups"."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import drones, login_flow as lf  # noqa: E402


class Piloting(unittest.TestCase):
    def setUp(self):
        saved = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved)))
        drones._OBJ.clear()

    def test_a_metal_reaper_up_is_piloting(self):
        drones._OBJ[0x9001] = {"owner": 0x501, "called": True, "drone": 14}
        self.assertTrue(drones.piloting(0x501))
        self.assertFalse(drones.piloting(0x502))

    def test_a_uav_or_a_destroyed_drone_is_not(self):
        drones._OBJ[0x9002] = {"owner": 0x501, "called": True, "drone": 3}              # UAV recon: circling
        drones._OBJ[0x9003] = {"owner": 0x501, "called": True, "drone": 20, "destroyed": True}
        self.assertFalse(drones.piloting(0x501))


class Pickup(unittest.TestCase):
    def run_pickup(self, setting, piloting):
        payload = b"\xb3" + struct.pack("<I", 0x4444)
        settings = lf.match_settings
        with mock.patch.object(lf, "_entity_of", lambda s: 0x501), \
                mock.patch.object(lf, "_player_of", lambda s: None), \
                mock.patch.object(lf, "thrown_pickup", lambda *a: []), \
                mock.patch.object(lf, "_cyborg_pickup_refused", lambda *a: False), \
                mock.patch.object(lf, "_takeover_pickup", lambda *a: []), \
                mock.patch.object(lf, "_giftbox_pickup", lambda *a: []), \
                mock.patch.object(lf, "_magazine_refused", lambda *a: False), \
                mock.patch.object(lf, "_broadcast", lambda m: None), \
                mock.patch.object(lf, "match_settings", lambda: dict(settings(), drone_no_pickups=setting)), \
                mock.patch.object(lf.drones, "piloting", lambda e: piloting), \
                mock.patch.object(lf.bots, "pickup_drop", lambda *a: []) as _d, \
                mock.patch.object(lf.bots, "pickup_weapon", return_value=[]) as w:
            lf.pickup(object(), payload)
            return w.called

    def test_refused_while_piloting(self):
        self.assertFalse(self.run_pickup(True, True))

    def test_on_foot_it_goes_on(self):
        self.assertTrue(self.run_pickup(True, False))

    def test_setting_off(self):
        self.assertTrue(self.run_pickup(False, True))


if __name__ == "__main__":
    unittest.main()
