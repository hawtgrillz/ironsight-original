# SPDX-License-Identifier: AGPL-3.0-only
"""Board d141 (the owner; a player Nov 10): a bot's burst at a player who hasn't moved for a second is on
target more often; a moving player as before."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

T = 0x5A1


class AimStill(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._PLAYERS.get(T) or {})
        bots._PLAYERS[T] = {"team": 1}
        self.addCleanup(self.restore)
        self.aim = bots.DIFFICULTY[None]["aim"]

    def restore(self):
        if self.saved:
            bots._PLAYERS[T] = self.saved
        else:
            bots._PLAYERS.pop(T, None)

    def at(self, pos, now):
        with mock.patch.object(bots.time, "monotonic", lambda: now):
            bots.note_player(T, pos)

    def test_still_after_a_second(self):
        self.at([0, 0, 0], 100.0)
        self.at([5, 0, 5], 100.5)                       # a few cm: aiming, leaning
        self.assertFalse(bots.standing_still(T, 100.6))
        self.assertTrue(bots.standing_still(T, 101.1))
        self.assertEqual(bots._burst_on_target_chance(self.aim, "player", T, 101.1), bots.AIM_STILL)
        self.at([300, 0, 0], 101.2)                     # moves on
        self.assertFalse(bots.standing_still(T, 101.5))
        self.assertEqual(bots._burst_on_target_chance(self.aim, "player", T, 101.5), self.aim[0])

    def test_only_players_and_the_setting_turns_it_off(self):
        self.at([0, 0, 0], 100.0)
        self.assertEqual(bots._burst_on_target_chance(self.aim, "drone", T, 105.0), self.aim[0])
        with mock.patch.dict(bots._STATE, {"aim_still": 0.0}):
            self.assertEqual(bots._burst_on_target_chance(self.aim, "player", T, 105.0), self.aim[0])

    def test_setting_read(self):
        had, saved = "aim_still" in bots._STATE, bots._STATE.get("aim_still")
        self.addCleanup(lambda: bots._STATE.__setitem__("aim_still", saved) if had
                        else bots._STATE.pop("aim_still", None))
        bots.set_extras({"bots_aim_still": 0.5})
        self.assertEqual(bots._STATE["aim_still"], 0.5)
        bots.set_extras({})
        self.assertEqual(bots._STATE["aim_still"], bots.AIM_STILL)


if __name__ == "__main__":
    unittest.main()
