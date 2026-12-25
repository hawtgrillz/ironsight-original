# SPDX-License-Identifier: AGPL-3.0-only
"""The Gorgon blinds the enemy bots it can see (Nov 11)."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

OWNER = 0x4B9


class GorgonBlind(BotCase):
    def setUp(self):
        super().setUp()
        bots._PLAYERS[OWNER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        self.enemy = make_bot(0x2801, 0, (0, 0, 2000))
        self.far = make_bot(0x2802, 0, (0, 0, 7000))
        self.mate = make_bot(0x2803, 1, (0, 0, 1000))
        bots._STATE["bots"] = {0x2801: self.enemy, 0x2802: self.far, 0x2803: self.mate}
        self.settings = {}
        self.sight = True
        for p in (mock.patch.object(lf, "match_settings", lambda: self.settings),
                  mock.patch.object(lf.drones, "blast_candidates",
                                    lambda: [(0x9100, OWNER, lf.GORGON_DRONE, (0.0, 0.0, 0.0))]),
                  mock.patch.object(bots, "line_of_sight", lambda a, b, *r: self.sight),
                  mock.patch.dict(lf._gorgon_last, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_an_enemy_bot_in_its_sight_is_blinded(self):
        now = time.monotonic()
        self.assertEqual(lf._gorgon_tick(now), 1)
        self.assertGreater(self.enemy["stunned_until"], now + 0.5)
        self.assertNotIn("stunned_until", self.far)            # 70 m: out of its range
        self.assertNotIn("stunned_until", self.mate)           # its owner's side
        self.assertEqual(lf._gorgon_tick(now + 0.1), 0)        # pulses, not every packet

    def test_a_blinded_bot_walks_on(self):
        """Nov 12, a player: bots froze for good in a Gorgon's light."""
        now = time.monotonic()
        self.enemy.pop("hold_until", None)
        lf._gorgon_tick(now)
        self.assertGreater(self.enemy["stunned_until"], now)    # can't aim or fire
        self.assertLessEqual(self.enemy.get("hold_until", 0.0), now)   # but isn't held in place
        self.settings = {"gorgon_holds_bots": True}
        lf._gorgon_last.clear()
        lf._gorgon_tick(now + 1.0)
        self.assertGreater(self.enemy["hold_until"], now + 1.5)

    def test_only_the_one_its_beam_is_on_and_only_while_it_is(self):
        """Nov 12, a player: a report"""
        near = make_bot(0x2804, 0, (0, 0, 1500))
        bots._STATE["bots"][0x2804] = near
        now = time.monotonic()
        self.assertEqual(lf._gorgon_tick(now), 1)
        self.assertGreater(near["stunned_until"], now)          # the nearest enemy: the beam's
        self.assertNotIn("stunned_until", self.enemy)           # 20 m, in sight, not lit
        self.assertLessEqual(near["stunned_until"], now + 0.7)  # sight back just after the beam moves off
        near["hp"] = 0                                          # it goes down: the beam moves on
        lf._gorgon_tick(now + 0.6)
        self.assertGreater(self.enemy["stunned_until"], now + 0.6)
        self.settings = {"gorgon_one_target": False}           # every enemy bot in sight, as before
        near["hp"] = 100
        lf._gorgon_tick(now + 1.2)
        self.assertGreater(near["stunned_until"], now + 1.2)
        self.assertGreater(self.enemy["stunned_until"], now + 1.2)

    def test_not_behind_a_wall_or_with_the_setting_off(self):
        self.sight = False
        self.assertEqual(lf._gorgon_tick(time.monotonic()), 0)
        self.sight = True
        self.settings = {"gorgon_blinds_bots": False}
        lf._gorgon_last.clear()
        self.assertEqual(lf._gorgon_tick(time.monotonic()), 0)
        self.assertNotIn("stunned_until", self.enemy)



class BeamTurn(GorgonBlind):
    """Nov 25, a player (TDM Airport): a bot ran up beside their Gorgon and past it to them and never fired: a report"""

    def setUp(self):
        super().setUp()
        had = "gorgon_beams" in bots._STATE
        old = bots._STATE.get("gorgon_beams")
        self.addCleanup(lambda: bots._STATE.__setitem__("gorgon_beams", old) if had else bots._STATE.pop("gorgon_beams", None))
        bots._STATE.pop("gorgon_beams", None)
        self.settings = {"gorgon_beam_turn": True}

    # GorgonBlind's own cases are about the jumping beam (setting off)
    test_an_enemy_bot_in_its_sight_is_blinded = test_a_blinded_bot_walks_on = None
    test_only_the_one_its_beam_is_on_and_only_while_it_is = test_not_behind_a_wall_or_with_the_setting_off = None

    def test_comes_up_on_its_target(self):
        now = time.monotonic()
        self.assertEqual(lf._gorgon_tick(now), 1)
        self.assertGreater(self.enemy["stunned_until"], now)
        self.assertAlmostEqual(bots._STATE["gorgon_beams"][0x9100], 0.0)

    def test_behind_it_a_bot_is_out_of_the_light_until_the_head_comes_round(self):
        now = time.monotonic()
        lf._gorgon_tick(now)                                 # on the bot 20 m in front
        self.enemy["stunned_until"] = 0.0
        self.enemy["pos"] = [0.0, 0.0, -1000.0]              # it runs round behind the Gorgon
        lf._gorgon_tick(now + 0.5)                           # the head turns 45 degrees of 180
        self.assertLessEqual(self.enemy.get("stunned_until", 0.0), now)
        for k in range(1, 4):
            lf._gorgon_tick(now + 0.5 + 0.5 * k)
        self.assertGreater(self.enemy["stunned_until"], now + 2.0)   # 2 s later it's lit again

    def test_beside_the_beam_another_bot_is_not_blinded(self):
        side = make_bot(0x2805, 0, (1500, 0, 1500))           # 45 degrees off the beam, nearer than nothing else
        bots._STATE["bots"][0x2805] = side
        lf._gorgon_tick(time.monotonic())
        self.assertNotIn("stunned_until", side)


if __name__ == "__main__":
    unittest.main()
