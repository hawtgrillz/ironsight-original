# SPDX-License-Identifier: AGPL-3.0-only
"""The server's gun tables hold the values of the game's own files (gun_info.xml, attach_info.xml), also for the three guns the
game has but never released, and the Ballistic Shield's pistol is not a Desert Eagle."""
import json
import os
import unittest

from sightline_dev import bots

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sightline_dev")


def load(name):
    with open(os.path.join(HERE, name + ".json"), encoding="utf-8") as fh:
        return json.load(fh)


class GunValues(unittest.TestCase):
    def test_the_shields_pistol(self):
        g = load("gun_damage")["guns"]["210"]
        self.assertEqual([g[k] for k in ("name", "damage", "damage_sub", "range_min", "range_max", "mag", "max_ammo")],
                         ["Shield_Pistol", 40, 25, 600, 1000, 7, 28])
        self.assertEqual(load("gun_fire")["guns"]["210"], [4, 1, 120, 120, 1])
        self.assertEqual(bots.gun_damage(210, 2, 0.0, factor=False), 40)
        self.assertFalse(bots._STATE.get("shield_pistol_deagle"))

    def test_the_unreleased_guns(self):
        damage, ammo, fire = (load(n)["guns"] for n in ("gun_damage", "gun_ammo", "gun_fire"))
        for gun, far, rate in (("13", 2500, 92), ("17", 2300, 86), ("19", 2300, 86)):
            with self.subTest(gun=damage[gun]["name"]):
                self.assertEqual([damage[gun][k] for k in ("damage", "damage_sub", "range_max", "mag", "max_ammo")], [28, 17, far, 30, 120])
                self.assertEqual(ammo[gun][:2], [30, 120])
                self.assertEqual(fire[gun], [0, 0, rate, rate, 1])

    def test_what_fits(self):
        slots = load("attach_slots")
        self.assertEqual(slots["gun_types"]["206"], 13)
        self.assertNotIn(19, slots["deny"]["19"] + slots["deny"]["22"] + slots["deny"]["36"])

    def test_an_extended_magazine_adds_no_reserve(self):
        with open(os.path.join(HERE, "original_settings.json"), encoding="utf-8") as fh:
            self.assertIs(json.load(fh)["ext_mag_whole_reserve"], False)


if __name__ == "__main__":
    unittest.main()
