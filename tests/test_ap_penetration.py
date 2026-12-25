# SPDX-License-Identifier: AGPL-3.0-only
"""Armor-Piercing bullets keep more of a gun's damage through walls (Dec 1, the owner; attach_info 102 AP: PenetrationPower +20)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

AK12 = 1


class AP(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(self.saved)))
        bots._STATE["wallbang_damage"] = True
        bots._STATE["wallbang_hook"] = lambda hit: True
        bots.set_kill_hit(b"x")

    def test_bonus(self):
        base = bots.wallbang_factor(AK12)
        self.assertAlmostEqual(base, float(bots.GUNS[AK12]["penetration"]) / 100)
        self.assertAlmostEqual(bots.wallbang_factor(AK12, 20.0), min(1.0, base + 0.2))

    def test_attachments(self):
        self.assertEqual(bots.attach_penetration([102, 3]), 20.0)
        self.assertEqual(bots.attach_penetration([103]), 0.0)

    def test_hook(self):
        bots._STATE["attach_pen_hook"] = lambda e, g: 20.0
        self.assertEqual(bots.shooter_penetration(5, AK12), 20.0)
        bots._STATE["attach_pen_hook"] = lambda e, g: (_ for _ in ()).throw(RuntimeError())
        self.assertEqual(bots.shooter_penetration(5, AK12), 0.0)


if __name__ == "__main__":
    unittest.main()
