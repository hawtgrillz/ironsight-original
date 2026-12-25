# SPDX-License-Identifier: AGPL-3.0-only
"""the owner's Nov 1 board decisions: trade shots within ping (off again Nov 6), bots carry
skinned guns, spring mines no longer hackable."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
SHOOTER = 0x7A1


def gun_hit(weapon=5):
    return b"\x90" + struct.pack("<IIH", 0x7A2, SHOOTER, weapon) + bytes(60)


class TradeShots(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        saved = lf.match_settings
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)
        self.now = time.monotonic()
        bots._PLAYERS[SHOOTER] = {"dead": True, "dead_at": self.now, "ping": 150.0}
        self.addCleanup(bots._PLAYERS.pop, SHOOTER, None)

    def dropped(self, after_ms):
        return lf.shot_after_death(SHOOTER, gun_hit(), now=self.now + after_ms / 1000.0)

    def test_the_original_rule_by_default(self):
        """Nov 6 (the owner): no bullet
        trades, as on the official servers."""
        self.assertTrue(self.dropped(10))
        self.assertTrue(self.dropped(100))

    def test_within_the_shooters_ping_it_counts(self):
        self.settings["trade_window_ms"] = 200
        self.assertFalse(self.dropped(100))
        self.assertFalse(self.dropped(150))
        self.assertTrue(self.dropped(160))

    def test_capped_at_200_ms(self):
        self.settings["trade_window_ms"] = 200
        bots._PLAYERS[SHOOTER]["ping"] = 400.0
        self.assertFalse(self.dropped(190))
        self.assertTrue(self.dropped(210))

    def test_off_and_alive(self):
        self.settings["trade_window_ms"] = 0
        self.assertTrue(self.dropped(10))
        bots._PLAYERS[SHOOTER]["dead"] = False
        self.assertFalse(self.dropped(10))

    def test_no_ping_known_no_window(self):
        self.settings["trade_window_ms"] = 200
        bots._PLAYERS[SHOOTER]["ping"] = 0
        self.assertTrue(self.dropped(10))


class SkinnedBotGuns(unittest.TestCase):
    def test_no_default_look_unless_the_gun_has_no_skin(self):
        base = {int(k): int(v["base"]) for k, v in lf.progress.data()["weapons"].items()}
        pool = lf._class_pool()
        self.assertTrue(pool)
        guns_all = {r["gun"] for r in lf._load_json_cached(lf.BOT_CLASSES_PATH, {})["classes"]
                    if r.get("gun") in bots.GUNS and bots.gun_kind(r["gun"]) in lf.CLASS_KINDS[None]}
        self.assertEqual({r["gun"] for r in pool}, guns_all)           # every gun still in
        skinned = {r["gun"] for r in pool if base.get(r["gun"]) != r["item"]}
        self.assertEqual([r for r in pool if base.get(r["gun"]) == r["item"] and r["gun"] in skinned], [])

    def test_switch(self):
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: {"bot_skinned_guns": False}
        base = {int(k): int(v["base"]) for k, v in lf.progress.data()["weapons"].items()}
        self.assertTrue(any(base.get(r["gun"]) == r["item"] for r in lf._class_pool()))


class SpringMines(unittest.TestCase):
    def test_only_claymores_can_be_hacked(self):
        self.assertEqual(bots.HACKABLE_MINES, (bots.CLAYMORE,))
        obj = 0x5E5E
        bots._GRENADES[obj] = {"placed": True, "weapon": bots.S_MINE, "thrower": 0x111, "tripped": None}
        self.addCleanup(bots._GRENADES.pop, obj, None)
        self.assertFalse(bots.hack_mine(obj, 0x222))


class ShootableDecoys(unittest.TestCase):
    """A player: an enemy's bullet takes a decoy out."""

    THROWER, ENEMY, MATE, OBJ = 0x7B1, 0x7B2, 0x7B3, 0x6E01

    def setUp(self):
        self.sent = []
        bots._DECOYS[self.OBJ] = (self.THROWER, time.monotonic())
        self.addCleanup(bots._DECOYS.pop, self.OBJ, None)
        self.enemies = lambda a, b: {a, b} == {self.THROWER, self.ENEMY}

    def shot(self, shooter, obj=None):
        p = b"\x97" + struct.pack("<IIH", shooter, obj or self.OBJ, 16) + bytes(40)
        return bots.shoot_decoy(p, shooter, self.enemies, self.sent.extend)

    def test_an_enemy_shot_removes_it(self):
        self.assertTrue(self.shot(self.ENEMY))
        self.assertEqual(self.sent, [b"\xb8" + struct.pack("<IBf", self.OBJ, 0, 10.0)])
        self.assertNotIn(self.OBJ, bots._DECOYS)

    def test_own_and_teammates_shots_dont(self):
        self.assertTrue(self.shot(self.THROWER))
        self.assertTrue(self.shot(self.MATE))
        self.assertEqual(self.sent, [])
        self.assertIn(self.OBJ, bots._DECOYS)

    def test_not_a_decoy(self):
        self.assertFalse(self.shot(self.ENEMY, obj=0x6E02))

    def test_an_enemy_flytrap_laser_removes_it(self):
        """A player, Nov 2: the Flytrap aims at decoys. Its owner's game
        reports the laser hit with the Flytrap as the shooter."""
        drones = lf.drones
        trap = 0x6E10
        drones._OBJ[trap] = {"drone": drones.FLYTRAP, "owner": self.ENEMY, "called": True}
        self.addCleanup(drones._OBJ.pop, trap, None)
        hit = []
        p = b"\x97" + struct.pack("<IIH", trap, self.OBJ, bots.FLYTRAP_LASER) + bytes(40)
        self.assertTrue(bots.shoot_decoy(p, self.MATE, self.enemies, self.sent.extend, drone_hit=hit.append))
        self.assertEqual(self.sent, [])                 # reported by someone it isn't theirs
        self.assertTrue(bots.shoot_decoy(p, self.ENEMY, self.enemies, self.sent.extend, drone_hit=hit.append))
        self.assertEqual(self.sent, [b"\xb8" + struct.pack("<IBf", self.OBJ, 0, 10.0)])
        self.assertEqual(hit, [trap])
