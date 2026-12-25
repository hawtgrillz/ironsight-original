# SPDX-License-Identifier: AGPL-3.0-only
"""A player joining a match under way can't be hit while their game loads
(Oct 25: a player was announced to the others at once, standing on their
start point, and was shot dead 10 s into a 16 s load; they then sat on the
spectator view). Protected until the first movement update, then the usual
spawn protection."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402


class S:
    account_id = 94
    launch_id = b"j" * 8


class JoinProtection(unittest.TestCase):
    def setUp(self):
        self.saved = lf.match_settings
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        matchstate.MATCH.players.clear()
        lf.bots._PLAYERS.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(lf.bots._PLAYERS.clear)
        self.player, _ = matchstate.MATCH.join(S.launch_id, S.account_id, "j", None)
        self.ent = self.player.entity
        lf.bots.reset_player(self.ent)

    def tearDown(self):
        lf.match_settings = self.saved

    def hit(self, damage=40.0):
        with lf.bots._STATE["lock"]:
            return lf.damage_real_player(self.player, 0x2001, 0, 1, damage, lambda hp: b"\xbf")

    def test_a_joiner_cant_be_hit_while_loading(self):
        msgs = lf.join_protection(self.ent)
        self.assertEqual(msgs, [b"\xba" + struct.pack("<II", self.ent, 60000)])
        self.assertEqual(self.hit(), [])
        self.assertEqual(lf.bots._PLAYERS[self.ent]["hp"], lf.bots.PLAYER_HP)

    def test_bots_dont_target_a_loading_player(self):
        lf.join_protection(self.ent)
        lf.bots._PLAYERS[self.ent].update(pos=[0.0, 0.0, 0.0], t=time.monotonic(), team=0)
        self.assertTrue(lf.bots._protected(lf.bots._PLAYERS[self.ent]))

    def test_the_first_movement_ends_it_with_the_usual_spawn_protection(self):
        lf.join_protection(self.ent)
        msgs = lf.joined_and_moving(self.ent)
        self.assertEqual(msgs, [lf.bots.no_damage(self.ent)])
        self.assertFalse(lf.bots._PLAYERS[self.ent]["joining"])
        left = lf.bots._PLAYERS[self.ent]["protected_until"] - time.monotonic()
        self.assertAlmostEqual(left, lf.bots.SPAWN_PROTECT_SECONDS, delta=0.5)
        self.assertEqual(lf.joined_and_moving(self.ent), [])         # only once

    def test_after_the_spawn_protection_hits_count(self):
        lf.join_protection(self.ent)
        lf.joined_and_moving(self.ent)
        lf.bots._PLAYERS[self.ent]["protected_until"] = 0.0
        self.assertNotEqual(self.hit(), [])

    def test_it_can_be_switched_off(self):
        self.settings["join_protection"] = False
        self.assertEqual(lf.join_protection(self.ent), [])
        self.assertNotEqual(self.hit(), [])


if __name__ == "__main__":
    unittest.main()
