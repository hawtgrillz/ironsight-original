# SPDX-License-Identifier: AGPL-3.0-only
"""Drone guns on drones ((1)): the official S 97 HP drops."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots


class DroneGuns(unittest.TestCase):
    def test_microgun_full_damage_on_drones(self):
        # official: 25 a hit on drones (218 hits), 5 on a Storm Shield (19)
        for dist in (500.0, 1000.0, 2000.0):
            self.assertEqual(login_flow._drone_hit_damage(9101, dist), 25.0)
            self.assertAlmostEqual(login_flow._drone_hit_damage(9101, dist, drone=19), 5.0)

    def test_microgun_on_people_unchanged(self):
        self.assertAlmostEqual(bots.gun_damage(9101, 2, 1000), 21.25)          # 15% less past 2.5 m

    def test_hydra(self):
        self.assertEqual(login_flow._drone_hit_damage(9119, 1000.0), 15.0)    # official 15 (88 hits)


if __name__ == "__main__":
    unittest.main()
