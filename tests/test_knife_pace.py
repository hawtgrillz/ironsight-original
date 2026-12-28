# SPDX-License-Identifier: AGPL-3.0-only
"""A bot with nothing but a knife moves at a knife's pace (Dec 27, two players, Cyborg and Melee on Mart: "Bots don't
run"; bots._knife_pace, match setting "bot_knife_pace", off by default): 520 and 780 cm/s, the first cyborg 442 and 663
(character_info.xml), and it sprints at the enemy it chases."""
from pathlib import Path
import math
import random
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, cyborg  # noqa: E402

NODES = [[i * 300.0, 0.0, 0.0] for i in range(40)]
KEYS = ("knife_pace", "profile", "sight3d", "elevators", "point_hold", "bots", "lock", "live_at", "finished", "paused", "danger_hook", "hold_spots")


class KnifePace(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in KEYS}
        self.had = {k for k in KEYS if k in bots._STATE}
        self.nav = dict(bots._NAV)
        self.melee_only = bots._melee_only
        bots._melee_only = lambda: False
        bots._NAV.update(nodes=[list(n) for n in NODES],
                         edges=[[j for j in (i - 1, i + 1) if 0 <= j < len(NODES)] for i in range(len(NODES))])
        bots._STATE.update(knife_pace=True, sight3d=None, elevators=[], point_hold=False, live_at=0.0, finished=None,
                           paused=False, danger_hook=None, hold_spots=[])
        random.seed(5)

    def tearDown(self):
        bots._melee_only = self.melee_only
        for k in KEYS:
            if k in self.had:
                bots._STATE[k] = self.saved[k]
            else:
                bots._STATE.pop(k, None)
        bots._NAV.clear()
        bots._NAV.update(self.nav)

    def bot(self, **kw):
        return dict({"pos": [0.0, 0.0, 0.0], "path": list(range(1, 40)), "team": 0, "hp": 80.0, "yaw": 0, "last": 100.0}, **kw)

    def run_for(self, bot, seconds, enemy=None, start=100.0):
        """cm/s and gait of every step of `seconds`; with an enemy, as combat_tick leaves it: a target seen just now."""
        out, now = [], start
        while now < start + seconds:
            now += 0.05
            if enemy is not None:
                bot.update(target=7, push=True, last_seen=(list(enemy), now), seen_t=now, aim_yaw=bots._yaw_to(bot["pos"], enemy))
            x = bot["pos"][0]
            bots._advance(bot, now)
            out.append((round((bot["pos"][0] - x) / 0.05), bot.get("gait")))
        return out

    def test_who_has_it(self):
        self.assertIsNone(bots._knife_pace({"gun": 2}))                                        # a gun in hand
        self.assertEqual(bots._knife_pace({"melee_only": True, "gun": 197}), (520.0, 780.0, True))
        self.assertEqual(bots._knife_pace({"melee_only": True, "gun": 199}), (442.0, 663.0, True))
        self.assertEqual(bots._knife_pace({"melee_only": True, "gun": None}), (520.0, 780.0, False))
        self.assertIsNone(bots._knife_pace({"melee_only": True, "npc": True}))                # a mode's NPC: its own pace
        bots._melee_only = lambda: True
        self.assertEqual(bots._knife_pace({"gun": 2}), (520.0, 780.0, False))                  # Melee
        bots._STATE["knife_pace"] = False
        self.assertIsNone(bots._knife_pace({"gun": 2}))
        self.assertEqual(set(bots.CYBORG_PACE), set(cyborg.MELEE.values()))

    def test_off_a_chase_is_a_jog(self):
        bots._STATE["knife_pace"] = False
        steps = self.run_for(self.bot(melee_only=True, gun=197), 5.0, enemy=[9000.0, 0.0, 0.0])
        self.assertEqual({s for s in steps}, {(460, "run")})

    def test_cyborg_sprints_at_its_enemy_without_a_rest(self):
        steps = self.run_for(self.bot(melee_only=True, gun=197), 9.0, enemy=[11000.0, 0.0, 0.0])
        self.assertEqual({s for s in steps}, {(780, "sprint")})
        steps = self.run_for(self.bot(melee_only=True, gun=199), 9.0, enemy=[11000.0, 0.0, 0.0])
        self.assertEqual({s for s in steps}, {(663, "sprint")})

    def test_the_last_bit_without_sprinting(self):
        steps = self.run_for(self.bot(melee_only=True, gun=197), 0.5, enemy=[280.0, 0.0, 0.0])
        self.assertEqual({g for _, g in steps}, {"run"})

    def test_a_soldier_with_a_knife_rests(self):
        bots._melee_only = lambda: True
        steps = self.run_for(self.bot(gun=2), 14.0, enemy=[90000.0, 0.0, 0.0])
        self.assertEqual({g for _, g in steps}, {"run", "sprint"})
        self.assertLessEqual({v for v, g in steps if g == "sprint"}, {780})
        longest = n = 0
        for _, g in steps:
            n = n + 1 if g == "sprint" else 0
            longest = max(longest, n)
        self.assertLessEqual(longest * 0.05, bots.KNIFE_SPRINT_BOUT[1] + 0.1)

    def test_a_gun_bot_is_as_before(self):
        a = self.bot(gun=2)
        random.seed(3)
        on = self.run_for(a, 8.0)
        bots._STATE["knife_pace"] = False
        b = self.bot(gun=2)
        random.seed(3)
        self.assertEqual(on, self.run_for(b, 8.0))
        self.assertLessEqual({v for v, g in on if g == "sprint"}, {716})

    def test_the_state_sent(self):
        import threading
        rec = bytes(27)
        bot = self.bot(melee_only=True, gun=197, record=rec, gait="sprint", moving=True, target=7, push=True,
                       last_seen=([11000.0, 0.0, 0.0], 0.0), aim_yaw=1234)
        bots._STATE.update(bots={7940: bot}, lock=threading.RLock())
        bot["last"] = bots.time.monotonic() - 0.05
        out = bots.state_inner(1, b"\0\0\0\0")
        self.assertEqual(len(out), 1)
        flags, anim = struct.unpack_from("<If", out[0], 8)
        self.assertEqual(flags, bots.SPRINT_FLAGS)
        self.assertAlmostEqual(anim, 0.78, places=3)
        self.assertNotEqual(bot["yaw"], 1234)          # it faces the way it goes


if __name__ == "__main__":
    unittest.main()
