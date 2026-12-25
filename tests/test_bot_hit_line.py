# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's hit needs a clear line to the part it lands on (Nov 9: in
the bot_kill lines, 2 of 73 kills went through a ledge or a wall to a
part the bot's line never reached: legs below a ledge on Outpost, a head
behind cover on Broadcast)."""
import os
import random
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "map_sight")
VICTIM = 0x4E9             # not the 0x4B1 / 0x4E7 other tests use


class Only140:
    """A wall with one gap at 135-142 cm: the bots' head check (140 cm)
    sees through it; a bullet to the head (155) or the neck (145) can't."""
    def clear(self, a, b, sa=0.0, sb=0.0):
        return 135.0 <= b[1] <= 142.0


class HitLine(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("sight3d", "hit_line_check", "kill_hook"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["kill_hook"] = None
        timers = list(bots._STATE.get("timers") or [])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))
        self.addCleanup(bots._DAMAGE.pop, VICTIM, None)
        self.addCleanup(bots._LAST_HIT.pop, VICTIM, None)
        score = dict(bots._STATE.get("score") or {})
        self.addCleanup(lambda: bots._STATE.__setitem__("score", score))

    def fight(self):
        b = make_bot(0x2003, 0, (0, 0, 0), yaw=0)
        b["next_shot"] = 0
        bots._STATE["bots"] = {0x2003: b}
        bots._PLAYERS[VICTIM] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 1}
        with mock.patch.object(random, "random", lambda: 0.0):
            for _ in range(4):
                bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
                b["next_shot"] = 0
                b["expose_memo"] = {}
                b["sight_memo"] = {}
                if bots._PLAYERS[VICTIM].get("dead"):
                    break
        return bots._PLAYERS[VICTIM]

    def test_no_hit_through_the_wall_to_the_head(self):
        bots._STATE["sight3d"] = Only140()
        bots._STATE["hit_line_check"] = True
        p = self.fight()
        self.assertFalse(p.get("dead"))
        self.assertEqual(p["hp"], 1)
        self.assertGreaterEqual(p.get("hit_blocked", 0), 1)

    def test_as_before_when_switched_off(self):
        bots._STATE["sight3d"] = Only140()
        bots._STATE["hit_line_check"] = False
        self.assertTrue(self.fight().get("dead"))

    def test_the_line_itself(self):
        bots._STATE["hit_line_check"] = True
        bots._STATE["sight3d"] = None
        self.assertTrue(bots._hit_line_clear((0, 0, 0), (0, 0, 1000), 155))     # no grid: as before
        bots._STATE["sight3d"] = Only140()
        self.assertFalse(bots._hit_line_clear((0, 0, 0), (0, 0, 1000), 155))
        self.assertTrue(bots._hit_line_clear((0, 0, 0), (0, 0, 1000), 140))


@unittest.skipUnless(os.path.exists(os.path.join(ROOT, "outpost.bin")) and os.path.exists(os.path.join(ROOT, "broadcast.bin")),
                     "no sight grids")
class TheTwoKills(unittest.TestCase):
    """The two kills (bot feet = eyes - 150; victim feet = aim spot - the
    part's aim height): each line is blocked, the bots' other lines not."""
    def setUp(self):
        self.addCleanup(bots._STATE.__setitem__, "sight3d", bots._STATE.get("sight3d"))
        self.addCleanup(bots._STATE.__setitem__, "hit_line_check", bots._STATE.get("hit_line_check"))
        bots._STATE["hit_line_check"] = True

    def test_outpost_legs_below_a_ledge(self):
        bots.set_sight("outpost")
        bot, victim = (-2441, -6, 2464), (-2044, 262, 2277)
        self.assertFalse(bots._hit_line_clear(bot, victim, bots.PART_AIM_HEIGHT[5]))
        self.assertTrue(bots._hit_line_clear(bot, victim, bots.PART_AIM_HEIGHT[2]))

    def test_broadcast_head_behind_cover(self):
        bots.set_sight("broadcast")
        bot, victim = (2619, 341, 310), (3854, 324, 1414)
        self.assertFalse(bots._hit_line_clear(bot, victim, bots.PART_AIM_HEIGHT[0]))


if __name__ == "__main__":
    unittest.main()
