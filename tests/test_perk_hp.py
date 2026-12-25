# SPDX-License-Identifier: AGPL-3.0-only
"""The Sprint perk's health cost (skill_info.xml fast_sprint: DefaultHP x0.8),
behind "perk_hp_rates" (Nov 8, a player / d111)."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
ENT = 0x0A0B0C01


class PerkHp(unittest.TestCase):
    def setUp(self):
        self.saved_hook = bots._STATE.get("max_hp_hook")
        bots._PLAYERS.pop(ENT, None)
        self.addCleanup(bots._PLAYERS.pop, ENT, None)

    def tearDown(self):
        bots._STATE["max_hp_hook"] = self.saved_hook

    def test_default_full_health(self):
        bots._STATE["max_hp_hook"] = lambda e: None
        bots.reset_player(ENT)
        self.assertEqual(bots._PLAYERS[ENT]["hp"], bots.PLAYER_HP)

    def test_a_perk_lowers_full_health_and_regen_stops_there(self):
        bots._STATE["max_hp_hook"] = lambda e: 80.0
        bots.reset_player(ENT)
        p = bots._PLAYERS[ENT]
        self.assertEqual((p["hp"], p["max_hp"]), (80.0, 80.0))
        p["hp"] = 79.0
        bots._LAST_HIT.pop(ENT, None)
        saved = (bots._STATE.get("regen_at"), bots._STATE.get("no_regen"), bots._STATE.get("finished"))
        bots._STATE.update(regen_at=0.0, no_regen=False, finished=False)
        try:
            out = bots.regen_tick(now=time.monotonic() + 10_000)
        finally:
            bots._STATE["regen_at"], bots._STATE["no_regen"], bots._STATE["finished"] = saved
        self.assertEqual(p["hp"], 80.0)
        self.assertTrue(any(m[:1] == b"\xb9" for m in out))

    def test_switched_off_by_default(self):
        saved = lf.match_settings
        lf.match_settings = lambda: {}
        try:
            self.assertIsNone(lf._perk_max_hp(ENT))
        finally:
            lf.match_settings = saved

    def test_the_rate_table(self):
        self.assertEqual(lf.PERK_HP_RATES, {70: 0.8})


if __name__ == "__main__":
    unittest.main()
