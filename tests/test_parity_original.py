# SPDX-License-Identifier: AGPL-3.0-only
"""The 100% list's last code rows (Dec 21): each switch the original copy turns on is one the server's own
code reads as on."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import bots, login_flow as lf, progress  # noqa: E402

DSR1 = 112


def original():
    return json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))


class OriginalCopy(unittest.TestCase):
    def setUp(self):
        self.d = original()
        p = mock.patch.object(lf, "match_settings", lambda: self.d)
        p.start()
        self.addCleanup(p.stop)

    def test_ranked_and_clan_seasons(self):
        self.assertEqual(lf._ranked_min_real(48), 5)
        self.assertTrue(lf._solo_queue(b"\x41\x00\x01\x30"))                 # Ranked Match alone: the leader queues alone
        self.assertFalse(lf._solo_queue(b"\x41\x00\x01\x01"))                # Team Deathmatch: the party goes
        goods = progress.data()["goods"]
        for tier in lf.RANK_TIER_ORDER:
            got = lf._season_set_goods(tier, 1)
            self.assertEqual(len(got), 3)
            self.assertTrue(all(str(g) in goods for g in got), tier)

    def test_the_ranked_and_clan_cards_are_open(self):
        """The Original launcher carries the map lists the game's own gamemode_info.xml lacks (without them picking the
        card ends the game)."""
        self.assertEqual(lf._season_keys_closed(), set())
        self.assertIn(48, self.d["quick_raw_modes"])                         # Ranked is in Quick Play
        self.assertTrue(lf.clan_queue_on())                                  # and so is Clan Match

    def test_the_modes_own_rules(self):
        self.assertIs(lf._brs_self_revive(), True)
        self.assertIn(lf.BR_MODE, lf._knock_modes())
        self.assertIs(lf._detect_rewards_mode(), True)
        self.assertEqual(lf._knock_start_hp(80.0), (80.0, lf.KNOCK_BLEED * 0.8))        # still 25 s to bleed out
        self.assertTrue(lf._tbr_on(lf.TBR_MODE) and self.d["tbr_drone_drops"])
        self.assertEqual((lf._loot_mags(), set(lf._loot_full_boxes())), ((7014, 7016, 7017), {7014, 7017}))

    def test_the_sniper_modes_hand_out_the_roles_knife(self):
        own = [[lf._gun_ref(DSR1), 1, [None] * 5], None, None, None, [(199, 1, 0), 0, []]] + [None] * 8
        self.assertEqual(lf._force_mode_weapon({"weapons": own}, 61)["weapons"][4][0][0], lf.SNIPER_KNIFE)

    def test_the_bots_fixes_reach_the_bots(self):
        keep = {k: bots._STATE.get(k) for k in ("on_leg_start", "knife_last_leg", "unstrand_pockets", "melee_beeline_far",
                                                "elevator_out_stopped", "audit_lift_cars", "drop_floor_snap")}
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        bots.set_extras(self.d)
        self.assertEqual({k: bots._STATE.get(k) for k in keep}, dict.fromkeys(keep, True) | {"melee_beeline_far": False})


if __name__ == "__main__":
    unittest.main()
