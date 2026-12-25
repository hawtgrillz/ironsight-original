# SPDX-License-Identifier: AGPL-3.0-only
"""Fall damage (Nov 14): the game's own rule (gamemode_common.lua
fall_damage_min_height 700, fall_damage_max_height 900 cm), as the official
server applied it in the recordings where it did: 100 x (h - 700) / 200 HP
from the airborne run's highest point to the landing, ChangeHP b9 alone, of
kind 1 with the height (the game's hurt sound). Behind "fall_damage" (off by
default)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate as ms  # noqa: E402

AIR, GROUND = 0x1100, 0x8600
ENT = 0x7B3


class Falls(unittest.TestCase):
    def setUp(self):
        self.sent = []
        saved = (lf._broadcast, lf.match_settings, lf._log_event)
        self.addCleanup(lambda: (setattr(lf, "_broadcast", saved[0]), setattr(lf, "match_settings", saved[1]),
                                 setattr(lf, "_log_event", saved[2])))
        lf._broadcast = self.sent.extend
        lf._log_event = lambda *a, **k: None
        lf.match_settings = lambda: {"fall_damage": True}
        self.p = ms.Player(b"F" * 16, 9, "f", ENT, 0)
        lf.bots._PLAYERS[ENT] = {"hp": 100.0, "team": 1, "dead": False, "pos": [0, 0, 0]}
        self.addCleanup(lf.bots._PLAYERS.pop, ENT, None)
        lf._fall_run.pop(ENT, None)
        self.addCleanup(lf._fall_run.pop, ENT, None)
        lf._fall_ground.pop(ENT, None)
        self.addCleanup(lf._fall_ground.pop, ENT, None)

    def fall(self, top, bottom, t=100.0, x=0, steps=20):
        for i in range(steps + 1):
            y = top - (top - bottom) * i / steps
            lf.fall_damage(self.p, (x, round(y), 0), AIR, t + 0.035 * i)
        return lf.fall_damage(self.p, (x, bottom, 0), GROUND, t + 0.035 * (steps + 1))

    def test_station_bridge_to_the_rails(self):
        # official 60.rep: 724 -> -93 (817 cm), b9 100 -> 41.5
        out = self.fall(724, -93)
        self.assertEqual(out, [b"\xb9" + struct.pack("<IBff", ENT, 1, 41.5, 817.0)])   # the fall's own kind
        self.assertAlmostEqual(lf.bots._PLAYERS[ENT]["hp"], 41.5, places=3)
        # as before (fall_hp_kind off): the hazards' Attack, then a plain HP change
        lf.match_settings = lambda: {"fall_damage": True, "fall_hp_kind": False}
        lf.bots._PLAYERS[ENT]["hp"] = 100.0
        out = self.fall(724, -93, t=200.0)
        self.assertEqual([m[0] for m in out], [0xBF, 0xB9])
        self.assertEqual(out[1][5], 0)
        lf.match_settings = lambda: {"fall_damage": True, "fall_hp_kind": False, "fall_hurt_sound": False}
        lf.bots._PLAYERS[ENT]["hp"] = 100.0
        self.assertEqual([m[0] for m in self.fall(724, -93, t=300.0)], [0xB9])

    def test_under_7m_nothing(self):
        self.assertEqual(self.fall(600, 0), [])
        self.assertEqual(lf.bots._PLAYERS[ENT]["hp"], 100.0)

    def test_9m_or_more_kills_as_the_world(self):
        sent = []
        saved = lf._push_tcp
        self.addCleanup(setattr, lf, "_push_tcp", saved)
        lf._push_tcp = lambda p, msgs: sent.extend(msgs)
        out = self.fall(1000, 0)
        self.assertTrue(lf.bots._PLAYERS[ENT]["dead"])
        # official 89.rep: b9 kind 1 at 0 HP with the height, then the
        # victim's own death, kind 0x15, flags 0x40; no Attack
        self.assertIn(b"\xb9" + struct.pack("<IBff", ENT, 1, 0.0, 1000.0), out)
        self.assertFalse([m for m in out + sent if m[:1] == b"\xbf"])
        kill = [m for m in out if m[0] == 0xAE]
        self.assertEqual(len(kill), 1)
        killer, victim, weapon, point, flags, kind = struct.unpack_from("<IIHHIH", kill[0], 2)
        self.assertEqual((killer, victim, weapon, point, flags, kind), (ENT, ENT, 0xFFFF, 0, 0x40, 0x15))

    def test_9m_or_more_as_before_with_the_setting_off(self):
        lf.match_settings = lambda: {"fall_damage": True, "fall_hp_kind": False}
        saved = lf._push_tcp
        self.addCleanup(setattr, lf, "_push_tcp", saved)
        lf._push_tcp = lambda p, msgs: None
        out = self.fall(1000, 0)
        kill = [m for m in out if m[0] == 0xAE]
        killer, victim, weapon = struct.unpack_from("<IIH", kill[0], 2)
        self.assertEqual((killer, victim, weapon), (0, ENT, 0xFFFF))

    def test_off_by_default(self):
        lf.match_settings = lambda: {}
        self.assertEqual(self.fall(724, -93), [])
        self.assertEqual(lf.bots._PLAYERS[ENT]["hp"], 100.0)

    def test_a_respawn_or_reset_is_no_fall(self):
        for i in range(5):
            lf.fall_damage(self.p, (0, 900 - 10 * i, 0), AIR, 100.0 + 0.035 * i)
        # the next state is far away on the ground (a round's reset)
        self.assertEqual(lf.fall_damage(self.p, (3000, 0, 0), GROUND, 100.2), [])
        # a long gap in the airborne run: not one fall
        for i in range(5):
            lf.fall_damage(self.p, (0, 900 - 10 * i, 0), AIR, 200.0 + 0.035 * i)
        self.assertEqual(lf.fall_damage(self.p, (0, 0, 0), GROUND, 205.0), [])
        self.assertEqual(lf.bots._PLAYERS[ENT]["hp"], 100.0)

    def jump_off(self, ground, apex, bottom, t=100.0):
        """Standing at `ground`, a jump up to `apex`, then down to `bottom`."""
        lf.fall_damage(self.p, (0, ground, 0), GROUND, t)
        ys = [ground + (apex - ground) * i / 6 for i in range(1, 7)] + \
             [apex - (apex - bottom) * i / 20 for i in range(1, 21)]
        for i, y in enumerate(ys):
            lf.fall_damage(self.p, (0, round(y), 0), AIR, t + 0.035 * (i + 1))
        return lf.fall_damage(self.p, (0, bottom, 0), GROUND, t + 0.035 * (len(ys) + 1))

    def test_a_jump_off_the_bridge_counts_from_the_bridge(self):
        # Nov 15, a player: 974 cm from the top of their jump,
        # died; the bridge itself is 8.2 m over the rails
        out = self.jump_off(724, 881, -93)
        self.assertEqual([m[0] for m in out], [0xB9])
        self.assertAlmostEqual(lf.bots._PLAYERS[ENT]["hp"], 41.5, places=3)

    def test_a_jump_off_counts_from_the_top_with_the_setting_off(self):
        lf.match_settings = lambda: {"fall_damage": True, "fall_from_takeoff": False}
        self.jump_off(724, 881, -93)
        self.assertTrue(lf.bots._PLAYERS[ENT]["dead"])

    def test_walking_off_the_edge_is_as_before(self):
        lf.fall_damage(self.p, (0, 724, 0), GROUND, 99.9)
        self.fall(724, -93)
        self.assertAlmostEqual(lf.bots._PLAYERS[ENT]["hp"], 41.5, places=3)

    def test_spawn_protection_and_the_dead(self):
        lf.bots._PLAYERS[ENT]["dead"] = True
        self.assertEqual(self.fall(724, -93), [])


if __name__ == "__main__":
    unittest.main()
