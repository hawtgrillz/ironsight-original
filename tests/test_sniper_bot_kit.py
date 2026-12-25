# SPDX-License-Identifier: AGPL-3.0-only
"""Bots in Team Sniper carry the sniper role's kit (Dec 16). A player's block there is the role's; a bot's kept its recorded frag, flash and second gun.
"sniper_bot_role_blocks" (off by default)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
import test_bot_classes as _classes  # noqa: E402  (its match harness, borrowed: not its tests)

bots = lf.bots


@unittest.skipUnless(os.path.exists(_classes.REPLAY), "needs the recorded replay")
class SniperKit(unittest.TestCase):
    tearDown = _classes.InAMatch.tearDown
    join = _classes.InAMatch.join

    def setUp(self):
        saved = dict(lf.ctf.S)                 # a match opening resets Capture the Flag's state: put it back after
        self.addCleanup(lambda: (lf.ctf.S.clear(), lf.ctf.S.update(saved)))
        _classes.InAMatch.setUp(self)

    def kits(self):
        out = {}
        for ent, b in bots._STATE["bots"].items():
            d, _e = lf.parse_loadout_block(b["block"], 0)
            af_d, _e2 = lf.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(d["weapons"], af_d["weapons"])                 # AddPlayer and respawns agree
            out[ent] = [w[0][0] if w and w[0] else None for w in d["weapons"][:5]]
        return out

    def test_off_by_default_the_recorded_grenades_stay(self):
        self.join(61)
        self.assertTrue(any(k[2] == 220 for k in self.kits().values()))        # a frag in slot 2 (as before)

    def test_the_role_kit(self):
        self.settings["sniper_bot_role_blocks"] = True
        self.join(61)
        kits = self.kits()
        self.assertGreaterEqual(len(kits), 4)
        for ent, k in kits.items():
            self.assertIn(k[0], lf.SNIPER_BOLT_GUNS)                           # its class rifle kept
            self.assertEqual(bots._STATE["bots"][ent]["gun"], k[0])
            self.assertEqual(k[1:4], [lf.SNIPER_PLACEHOLDER_GUN, lf.SNIPER_CLAYMORE, None])
            self.assertTrue(all(g in bots.NOT_A_GUN_DROPS for g in k[2:] if g))
        # a respawn that draws another class keeps the kit
        with mock.patch("random.random", return_value=0.0):
            for ent, b in list(bots._STATE["bots"].items()):
                r = lf._bot_class_life(ent, b["block"])
                if r is not None:
                    d, _e = lf.parse_loadout_block(r[0], 0)
                    self.assertEqual(d["weapons"][2][0][0], lf.SNIPER_CLAYMORE)
                    self.assertIn(d["weapons"][0][0][0], lf.SNIPER_BOLT_GUNS)

    def test_other_modes_untouched(self):
        self.settings["sniper_bot_role_blocks"] = True
        self.join(1)
        self.assertTrue(any(k[2] == 220 for k in self.kits().values()))


if __name__ == "__main__":
    unittest.main()
