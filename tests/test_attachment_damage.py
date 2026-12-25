# SPDX-License-Identifier: AGPL-3.0-only
"""Attachments that change a bullet's damage (Nov 9): the official server
applied the Silencer's, Precision Barrel's, Modified Rifling's and the
Magnum Bullet's damage rates; ours left them out."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow as lf, matchstate  # noqa: E402

bots = lf.bots
AK12 = 1             # damage 33 -> 21 from 20 m to 30 m, head x1.6
REPLAY = Path(_REPLAY_17)


class Rates(unittest.TestCase):
    def test_no_attachment_keeps_the_gun_info_damage(self):
        self.assertIsNone(bots.attach_mods([]))
        self.assertIsNone(bots.attach_mods([22, 102, 103]))      # laser, AP, Soft-Point
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 2100.0), bots.gun_damage(AK12, 2, 2100.0, mods=None))

    def test_silencer_shortens_the_full_damage_range(self):
        mods = bots.attach_mods([15])
        self.assertEqual(mods, (0.9, 1.0, 0.0))
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 1900.0), 33.0)
        # full damage now ends at 18 m: at 19 m it is 1/12 of the way to 21
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 1900.0, mods=mods), 33.0 - 12.0 * (100.0 / 1200.0))
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 1700.0, mods=mods), 33.0)
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 3500.0, mods=mods), 21.0)

    def test_precision_barrel_and_rifling(self):
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 3300.0), 21.0)
        self.assertGreater(bots.gun_damage(AK12, 2, 3300.0, mods=bots.attach_mods([30])), 21.0)
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 2300.0, mods=bots.attach_mods([31])), 33.0)
        self.assertLess(bots.gun_damage(AK12, 2, 2300.0), 33.0)

    def test_magnum_adds_to_the_head_only(self):
        mods = bots.attach_mods([106])
        self.assertAlmostEqual(bots.gun_damage(AK12, 0, 500.0, mods=mods), 33.0 * 1.8)
        self.assertAlmostEqual(bots.gun_damage(AK12, 2, 500.0, mods=mods), 33.0)
        self.assertAlmostEqual(bots.gun_damage(AK12, 0, 500.0), 33.0 * 1.6)

    def test_rates_combine(self):
        lo, hi, head = bots.attach_mods([15, 106, 30])
        self.assertAlmostEqual(lo, 0.99)
        self.assertAlmostEqual(hi, 1.32)
        self.assertAlmostEqual(head, 0.2)

    def test_melee_is_left_alone(self):
        knife = next(w for w, g in bots.GUNS.items() if g.get("type") == "melee" and w)
        self.assertEqual(bots.gun_damage(knife, 2, 50.0, mods=(0.5, 0.5, 1.0)), bots.gun_damage(knife, 2, 50.0))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class ShooterMods(unittest.TestCase):
    def setUp(self):
        lf.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        saved = bots._PLAYERS.copy()
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))
        lf._MODS_CACHE.clear()

    def _player_with(self, gun_base, gun_item, parts):
        d, _end = lf.parse_loadout_block(lf.loadout_block(1), 0)
        d = dict(d)
        weapons = list(d["weapons"])
        weapons[0] = [(gun_base, gun_item, 0), 1, [(p, 0, 0) for p in parts] + [None] * (5 - len(parts))]
        d["weapons"] = weapons
        block = lf.build_loadout_block(d)

        class P:
            account_id, entity, launch_id = 1, 0x3001, b"S" * 16
        p = P()
        matchstate.MATCH.players[p.launch_id] = p
        bots._PLAYERS[p.entity] = {"life_block": block}
        return p

    def test_the_hook_reads_this_lifes_gun(self):
        p = self._player_with(AK12, 101, [15, 106])
        self.assertIs(bots._STATE.get("attach_mods_hook"), lf._damage_mods)
        lo, hi, head = bots.shooter_mods(p.entity, AK12)
        self.assertAlmostEqual(lo, 0.99)
        self.assertAlmostEqual(head, 0.2)
        self.assertIsNone(bots.shooter_mods(p.entity, 9))       # a gun it doesn't hold
        self.assertIsNone(bots.shooter_mods(0x7777, AK12))      # nobody

    def test_match_setting_turns_it_off(self):
        p = self._player_with(AK12, 101, [31])
        orig = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", orig)
        lf.match_settings = lambda: dict(orig(), attachment_damage=False)
        self.assertIsNone(bots.shooter_mods(p.entity, AK12))


if __name__ == "__main__":
    unittest.main()
