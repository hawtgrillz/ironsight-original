# SPDX-License-Identifier: AGPL-3.0-only
"""Perks: every perk the server has a part in, against skill_info.xml's numbers, and the Assassin
perk's reach in the sniper modes' server-resolved melee (match setting "perk_assassin_reach")."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class ServerSidePerks(unittest.TestCase):
    """skill_info.xml (index: effect target value) -> the server's numbers. The rest are the players' games' own:
    quick_aim 10, quick_reload 15, stability 30, marathone 40, fast_weapon 60, fast_walk 82, cloud_walk 84,
    fast_hand 85, sound_amplifier 89, detect_device 91, cold_blooded 93 (the game, from each life's c3 perks)."""

    def test_numbers_match_the_file(self):
        self.assertEqual(lf.PERK_HP_RATES, {70: 0.8})                      # fast_sprint: DefaultHP x0.8
        self.assertEqual(lf.BLAST_PROOF_PERK, 81)
        self.assertEqual(lf.BLAST_PROOF_RATE, 0.67)                         # blast_proof: explode_damage x0.67
        self.assertEqual(lf.QUICK_RECOVERY_PERK, 90)
        self.assertEqual(lf.QUICK_RECOVERY_RATES, (0.8, 0.8))               # RecoverHpPrepareTime, RecoverHpTime
        self.assertEqual(drones.DRONE_PERKS[86], {"callpoint": 0.9, "duration": 1.1, "hp": 1.1})
        self.assertEqual(drones.DRONE_PERKS[88], {"duration": 1.5, "hp": 1.2})
        self.assertEqual(lf.ASSIST_EXPERT_PERK, 87)                         # change_assist_point x2
        self.assertEqual(lf.GEAR_POUCH_PERK, 50)
        self.assertEqual(lf.AMMO_SUPPLY_PERK, 92)
        self.assertEqual(lf.HACKER_PERK, 95)
        self.assertEqual((lf.ASSASSIN_PERK, lf.ASSASSIN_REACH_RATE), (80, 1.35))   # max_range x1.35 (melee)

    def test_assist_expert_doubles(self):
        with mock.patch.object(lf, "_has_perk", lambda ent, perk: perk == 87):
            self.assertEqual(lf.assist_rate(5), 2.0)
        with mock.patch.object(lf, "_has_perk", lambda ent, perk: False):
            self.assertEqual(lf.assist_rate(5), 1.0)


class P:
    launch_id, account_id, entity = b"A" * 16, 77, 0x4F1


class AssassinReach(unittest.TestCase):
    ME, BOT = 0x4F1, 0x2011

    def setUp(self):
        self.settings = {"sniper_melee_hits": True}
        self.perks = []
        for target, value in (("match_settings", lambda: dict(self.settings)),
                              ("_perks_of", lambda aid: list(self.perks))):
            p = mock.patch.object(lf, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(bots._PLAYERS, {self.ME: {"team": 1, "dead": False, "hp": 100.0, "pos": [0, 0, 0],
                                                      "yaw": 0}}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        saved = bots._STATE.get("bots")
        self.addCleanup(bots._STATE.__setitem__, "bots", saved)
        # an enemy 280 cm straight ahead: past the knife's 234 (KNIFE_REACH x KNIFE_LUNGE), inside 1.35 x that
        bots._STATE["bots"] = {self.BOT: {"hp": 100.0, "team": 0, "pos": [0, 0, 280], "block": None,
                                          "id": struct.pack("<I", 0x7711)}}

    def reached(self):
        return lf.sniper_melee_target(self.ME, 1, False, lf._assassin_reach_rate(P())) is not None

    def test_off_by_default(self):
        self.perks = [80]
        self.assertFalse(self.reached())

    def test_assassin_reaches_further(self):
        self.settings["perk_assassin_reach"] = True
        self.assertFalse(self.reached())              # no Assassin this life
        self.perks = [15, 82, 80]
        self.assertTrue(self.reached())
        bots._STATE["bots"][self.BOT]["pos"] = [0, 0, 330]
        self.assertFalse(self.reached())              # past 1.35 x the reach

    def test_a_breakable_too(self):
        self.settings["perk_assassin_reach"] = True
        self.perks = [80]
        key = "11" * 8
        box = [key, -50.0, 50.0, 0.0, 300.0, 180.0, 220.0]        # a window 180-220 cm ahead
        with mock.patch.object(lf, "_glass_boxes", lambda m: [box]), \
                mock.patch.object(lf, "_knife_static_key", lambda at: None), \
                mock.patch.dict(lf._STATIC, {}, clear=True):
            self.assertIsNone(lf.sniper_melee_object(self.ME, (0, 0, 0), 0, 0, 1.0, 197))       # Claw Knife 150
            got = lf.sniper_melee_object(self.ME, (0, 0, 0), 0, 0, 1.0, 197, lf._assassin_reach_rate(P()))
            self.assertIsNotNone(got)
            self.assertAlmostEqual(got[0], 180.0, places=3)


if __name__ == "__main__":
    unittest.main()
