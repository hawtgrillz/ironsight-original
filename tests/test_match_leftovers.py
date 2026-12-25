# SPDX-License-Identifier: AGPL-3.0-only
"""What one match left behind for the next, and the Bomber's icon on the victim's screen (Dec 24)."""
import struct
import unittest
from unittest import mock

from sightline_dev import bots
from sightline_dev import login_flow as lf


class PickedGuns(unittest.TestCase):
    def test_a_new_bot_doesnt_have_the_last_matchs_gun(self):
        """A bot of a match's start has the same id every time: what it picked up in a Battle Royale fell in Pistol Match."""
        af = bytearray(60)
        af[1:5] = struct.pack("<I", 900)
        ctx = {"by_ent": {712: (bytes(af), 10)}, "c3": [], "states": {}, "block_end": lambda a, o: 50}
        stale = (0.0, 157, 0, (0, 0), struct.pack("<HH", 157, 0xFFFF) + bytes(9))
        with mock.patch.dict(bots._STATE, {"bots": {}, "picked_slot": {712: 1, 5: 1}}), \
                mock.patch.dict(bots._PICKED, {712: stale, 5: stale}, clear=True), \
                mock.patch.dict(bots._PICKED_SIDE, {712: stale}, clear=True), \
                mock.patch.dict(bots._DAMAGE, {712: {5: 1.0}}, clear=True), \
                mock.patch.object(bots, "_rename", lambda a, o, n: (a, o)), \
                mock.patch.object(bots, "vs_blank", lambda a, e: a), mock.patch.object(bots, "with_level", lambda a, e: a):
            self.assertIsNotNone(bots._picked_entry(712))
            self.assertIsNotNone(bots._make_bot(ctx, 712, 0, 712, None, None))
            self.assertIsNone(bots._picked_entry(712))
            self.assertEqual((dict(bots._PICKED_SIDE), dict(bots._DAMAGE), bots._STATE["picked_slot"]), ({}, {}, {5: 1}))
            self.assertIn(5, bots._PICKED)                   # nobody else's


class BomberIcon(unittest.TestCase):
    def attack_weapon(self, kill_weapon):
        me = mock.Mock(entity=77, account_id=5, team=1, launch_id=b"x")
        seen = []

        def hurt(p, by, team, weapon, damage, attack_of, **kw):
            seen.append((weapon, struct.unpack_from("<H", attack_of(0.0), 18)[0]))
            return []
        with mock.patch.object(lf.matchstate.MATCH, "players", {5: me}), \
                mock.patch.dict(bots._PLAYERS, {77: {"pos": [0.0, 0.0, 0.0], "hp": 50.0}}, clear=True), \
                mock.patch.object(lf, "player_team", lambda p: 1), mock.patch.object(lf, "_perks_of", lambda a: []), \
                mock.patch.object(lf, "_shield_takes_blast", lambda *a: False), \
                mock.patch.object(lf, "match_settings", lambda: {"log_blast_hits": False}), \
                mock.patch.object(bots, "blast_hit", lambda *a, **k: (90.0, 100.0, (0.0, 90.0, 0.0))), \
                mock.patch.dict(bots._STATE, {"bots": {8193: {"team": 3}}}), \
                mock.patch.object(lf, "damage_real_player", hurt):
            lf.grenade_hits_players(8193, bots.BOMBER_GUN, 1, (0.0, 0.0, 0.0), kill_weapon=kill_weapon)
        return seen

    def test_the_victims_screen_gets_the_fire_icon_too(self):
        self.assertEqual(self.attack_weapon(bots.BOMBER_KILL_ICON), [(0xFFFF, 0xFFFF)])

    def test_the_bombers_own_number_without_the_setting(self):
        self.assertEqual(self.attack_weapon(None), [(203, 203)])

    def test_a_barrel_shot_with_a_gun_keeps_its_blast(self):
        self.assertEqual(self.attack_weapon(12), [(12, 203)])


if __name__ == "__main__":
    unittest.main()
