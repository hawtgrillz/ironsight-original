# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 18; Menus: Pistol Match wins moved the Secure Point achievements). The official server counted a
special mode under its own challenge word: its three Shotgun Match TDM (70) recordings count shotgun_mode_join_count
and shotgun_mode_win_count, never a tdm one. Progression setting "own_mode_words" (0 on main, 1 in the original copy):
Pistol Match 64 pistol_battle, Rocketman 62 rocket_battle, Crossbow Battle 65 crossbow_battle, Team Sniper 61
sniper_team, Sniper Solo 71 sniper_solo, Shotgun Match TDM 70 shotgun."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import progress  # noqa: E402

ORIGINAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sightline_dev", "original_settings.json")


def challenge(action: str) -> dict:
    return {"index": 1, "action": action, "count": 1}


class OwnModeWords(unittest.TestCase):
    def on(self, value=1):
        real = progress.settings

        def fake(ms=None):
            s = real(ms)
            if ms is None:
                s["own_mode_words"] = value
            return s
        p = mock.patch.object(progress, "settings", fake)
        p.start()
        self.addCleanup(p.stop)

    def win(self, action, mode):
        return progress._matches(challenge(action), "match", {"mode": mode, "map": 1028, "won": True})

    def test_off_as_before(self):
        self.on(0)
        self.assertEqual(self.win("dom_mode_win_count", 64), 1)
        self.assertEqual(self.win("tdm_mode_win_count", 70), 1)
        self.assertEqual(self.win("pistol_battle_mode_win_count", 64), 0)

    def test_on_pistol_match_is_its_own(self):
        self.on(1)
        self.assertEqual(self.win("dom_mode_win_count", 64), 0)          # not a Secure Point win
        self.assertEqual(self.win("pistol_battle_mode_win_count", 64), 1)
        self.assertEqual(self.win("dom_mode_win_count", 14), 1)          # Secure Point itself as before
        self.assertEqual(self.win("dom_mode_win_count", 58), 1)

    def test_on_the_other_special_modes(self):
        self.on(1)
        for mode, word in ((70, "shotgun"), (62, "rocket_battle"), (65, "crossbow_battle"), (61, "sniper_team"),
                           (71, "sniper_solo")):
            with self.subTest(mode=mode):
                self.assertEqual(self.win(f"{word}_mode_win_count", mode), 1)
                self.assertEqual(progress._matches(challenge(f"{word}_mode_join_count"), "match",
                                                   {"mode": mode, "map": 1028, "won": False}), 1)
                self.assertEqual(self.win(f"{progress.MODE_KEYS[mode]}_mode_win_count", mode), 0)

    def test_pistol_tdm_and_ctf_have_no_word_of_their_own(self):
        self.on(1)
        self.assertEqual(self.win("tdm_mode_win_count", 67), 1)
        self.assertEqual(self.win("ctf_mode_win_count", 68), 1)

    def test_a_challenge_with_a_mode_word(self):
        self.on(1)
        m = {"index": 1, "action": "kill", "count": 1, "mode": "pistol_battle"}
        self.assertTrue(progress._mode_ok(m, 64))
        self.assertFalse(progress._mode_ok({"mode": "dom"}, 64))

    def test_the_original_copy_has_it_on_main_default_off(self):
        self.assertEqual(progress.DEFAULTS["own_mode_words"], 0)
        with open(ORIGINAL, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["progression"]["own_mode_words"], 1)
        with open(ORIGINAL, encoding="utf-8") as fh:
            self.assertEqual(progress.settings(json.load(fh))["own_mode_words"], 1)


if __name__ == "__main__":
    unittest.main()
