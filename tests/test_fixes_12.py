# SPDX-License-Identifier: AGPL-3.0-only
"""A player's Dec 17 EMP refinements: "cyborg_emp_damage_like" per EMP gun.
EMP Launcher like Rocket Battle's launcher (249), each EMP MSGL round a sixth of it, the EMP Grenade like the Frag
Grenade (220). The single gun id form still works."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import cyborg  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
EMP_LAUNCHER, EMP_MSGL, EMP_GRENADE, ROCKET_BATTLE, FRAG = 198, 205, 237, 249, 220
BUG_HUNTERS = {"198": 249, "205": {"like": 249, "split": 6}, "237": 220}
CYBORG, HUMAN = ("pid", 1), ("pid", 2)


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        for target, name, value in ((lf, "match_settings", lambda: self.settings),
                                    (cyborg, "active", lambda: True),
                                    (cyborg, "is_cyborg", lambda k: k == CYBORG)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def hit(self, gun, dist, own=None, scale=1.0, key=CYBORG):
        own = bots.explosive_damage(gun, dist) if own is None else own
        return lf._cyborg_emp_like(key, gun, dist, own, scale)


class PerWeapon(Base):
    def setUp(self):
        super().setUp()
        self.settings["cyborg_emp_damage_like"] = dict(BUG_HUNTERS)

    def test_the_game_data(self):
        self.assertEqual(bots.GUNS[FRAG]["name"], "FRAG_GRENADE")
        self.assertEqual(bots.explosive_damage(FRAG, 100.0), 150.0)
        self.assertEqual(bots.explosive_damage(ROCKET_BATTLE, 100.0), 200.0)

    def test_emp_launcher_like_rocket_battle(self):
        self.assertEqual(self.hit(EMP_LAUNCHER, 100.0), 200.0)
        self.assertAlmostEqual(self.hit(EMP_LAUNCHER, 250.0), 116.5)
        self.assertEqual(self.hit(EMP_LAUNCHER, 350.0), 33.0)
        self.assertEqual(self.hit(EMP_LAUNCHER, 600.0), 8.0)                    # beyond 4 m: its own 8

    def test_msgl_a_sixth_per_round(self):
        for dist in (50.0, 200.0, 250.0, 300.0, 399.0):
            want = bots.explosive_damage(ROCKET_BATTLE, dist) / 6.0
            self.assertAlmostEqual(self.hit(EMP_MSGL, dist), max(want, bots.explosive_damage(EMP_MSGL, dist)))
            self.assertAlmostEqual(6 * self.hit(EMP_MSGL, dist), bots.explosive_damage(ROCKET_BATTLE, dist))  # a drum
        self.assertAlmostEqual(self.hit(EMP_MSGL, 100.0), 200.0 / 6.0)
        self.assertEqual(self.hit(EMP_MSGL, 450.0), bots.explosive_damage(EMP_MSGL, 450.0))   # beyond 4 m: its own

    def test_grenade_like_a_frag(self):
        for dist in (100.0, 250.0, 375.0, 500.0, 700.0):
            self.assertAlmostEqual(self.hit(EMP_GRENADE, dist), bots.explosive_damage(FRAG, dist))
        self.assertEqual(self.hit(EMP_GRENADE, 100.0), 150.0)
        self.assertEqual(self.hit(EMP_GRENADE, 800.0, own=0.0), 0.0)            # out of both blasts

    def test_blast_protection_and_humans(self):
        self.assertEqual(self.hit(EMP_GRENADE, 100.0, own=8.0, scale=0.5), 75.0)
        self.assertEqual(self.hit(EMP_GRENADE, 100.0, own=8.0, key=HUMAN), 8.0)
        self.assertEqual(self.hit(FRAG, 100.0, own=150.0), 150.0)                # a frag itself: not an EMP gun

    def test_a_gun_left_out_keeps_its_own(self):
        self.settings["cyborg_emp_damage_like"] = {"198": 249}
        self.assertEqual(self.hit(EMP_GRENADE, 100.0, own=8.0), 8.0)
        self.assertEqual(self.hit(EMP_MSGL, 100.0, own=3.0), 3.0)

    def test_int_keys_too(self):
        self.settings["cyborg_emp_damage_like"] = {237: 220}
        self.assertEqual(self.hit(EMP_GRENADE, 100.0, own=8.0), 150.0)

    def test_junk_rules(self):
        for junk in ({"237": True}, {"237": "x"}, {"237": 1}, {"237": 9999}, {"205": {"like": 249, "split": 0}},
                     {"205": {"like": 249, "split": "six"}}, {"205": {"like": 249, "split": True}},
                     {"205": {"split": 6}}, {"205": {"like": 249, "split": 1000}}):
            self.settings["cyborg_emp_damage_like"] = junk
            for gun, own in ((EMP_GRENADE, 8.0), (EMP_MSGL, 3.0)):
                self.assertEqual(self.hit(gun, 100.0, own=own), own, junk)

    def test_not_in_cyborg(self):
        with mock.patch.object(cyborg, "active", lambda: False):
            self.assertEqual(self.hit(EMP_GRENADE, 100.0, own=8.0), 8.0)


class SingleIdStillWorks(Base):
    def test_one_gun_for_all(self):
        self.settings["cyborg_emp_damage_like"] = 249
        for gun in (EMP_LAUNCHER, EMP_MSGL, EMP_GRENADE):
            self.assertEqual(self.hit(gun, 100.0, own=1.0), 200.0)

    def test_unset(self):
        self.assertEqual(self.hit(EMP_LAUNCHER, 100.0, own=8.0), 8.0)
        self.assertIs(bots._STATE.get("blast_damage_hook"), lf._cyborg_emp_like)


class CyborgBotInTheBlast(Base):
    def test_msgl_round_and_grenade_on_a_cyborg_bot(self):
        self.settings["cyborg_emp_damage_like"] = dict(BUG_HUNTERS)
        saved = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"].clear()
        hooks = {k: bots._STATE.get(k) for k in ("grenade_player_hook", "drone_blast_hook")}
        for k in hooks:
            bots._STATE[k] = None
        self.addCleanup(lambda: bots._STATE.update(hooks))
        with mock.patch.object(bots, "line_of_sight", lambda *a, **k: True), \
                mock.patch.object(bots, "_stat_key", lambda e: CYBORG if e == 0x7005 else ("bot", e)), \
                mock.patch.object(bots, "current_entity", lambda e: e):
            for gun, left in ((EMP_MSGL, 500.0 - 200.0 / 6.0), (EMP_GRENADE, 500.0 - 150.0)):
                bots._STATE["bots"][0x7005] = {"hp": 500.0, "pos": [0.0, 0.0, 0.0], "team": 2}
                bots._hurt_around(1, (100.0, 0.0, 0.0), {"weapon": gun, "thrower": 0x3001}, [], lambda m: None)
                self.assertAlmostEqual(bots._STATE["bots"][0x7005]["hp"], left)


if __name__ == "__main__":
    unittest.main()
