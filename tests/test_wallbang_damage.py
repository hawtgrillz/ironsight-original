# SPDX-License-Identifier: AGPL-3.0-only
"""A report: a bullet through the map
keeps the gun's gun_info.xml penetrationpower in % (bots.wallbang_factor; match setting wallbang_damage)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class WallbangDamage(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("wallbang_damage", "wallbang_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        self.addCleanup(bots.set_kill_hit, None)

    def through(self, yes):
        bots._STATE["wallbang_hook"] = lambda hit: yes
        bots.set_kill_hit(b"\x90" * 70)

    def test_through_a_wall(self):
        bots._STATE["wallbang_damage"] = True
        self.through(True)
        self.assertEqual(bots.GUNS[1]["penetration"], 40)                 # AK-12
        self.assertAlmostEqual(bots.wallbang_factor(1), 0.40)

    def test_open_line_or_off(self):
        bots._STATE["wallbang_damage"] = True
        self.through(False)
        self.assertEqual(bots.wallbang_factor(1), 1.0)
        bots._STATE["wallbang_damage"] = False
        self.through(True)
        self.assertEqual(bots.wallbang_factor(1), 1.0)

    def test_not_bullets(self):
        bots._STATE["wallbang_damage"] = True
        self.through(True)
        knife = next(i for i, g in bots.GUNS.items() if g.get("type") == "melee")
        self.assertEqual(bots.wallbang_factor(knife), 1.0)

    def test_every_bullet_gun_has_it(self):
        guns = [g for g in bots.GUNS.values() if str(g.get("type") or "").startswith("bullet")]
        self.assertTrue(guns and all(0 <= g.get("penetration", -1) <= 100 for g in guns))

    def test_settings(self):
        saved = dict(bots._STATE)
        try:
            bots.set_extras({"wallbang_damage": True})
            self.assertTrue(bots._STATE["wallbang_damage"])
            bots.set_extras({})
            self.assertFalse(bots._STATE["wallbang_damage"])
        finally:
            for k in list(bots._STATE):
                if k not in saved:
                    bots._STATE.pop(k)
            bots._STATE.update(saved)


if __name__ == "__main__":
    unittest.main()
