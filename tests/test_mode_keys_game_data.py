# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 17, the 100% list: "Pistol Match wins don't count as Secure Point wins (MODE_KEYS)"). Which challenge
mode word each of the game's modes counts as, checked against the game's own data: gamemode_info.xml base_game_mode
of the final game's modes (the copy before make_client_patches: no Melee 25, no cut modes, no 72, 45 without a base).
Pistol Match (64) is base scp, as Secure Point (14) and Secure Point Rank (58), and challenge_info.xml's own Pistol
Match event (9041-9043) is "권총 점령 모드", the pistol "점령" mode, the word the operation pass uses for Secure Point
(30017 "특정 모드 승리 (점령)" = dom_mode_win_count)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import progress  # noqa: E402

# the final game's gamemode_info.xml: mode -> base_game_mode ("" = none)
GAME_BASE = {1: "tdm", 2: "tdm", 3: "frn", 5: "snd", 9: "", 14: "scp", 17: "", 18: "", 23: "take", 29: "", 32: "",
             35: "", 45: "", 48: "", 49: "brm", 50: "", 53: "ctf", 54: "cyb", 55: "gg", 56: "tdm", 57: "tdm",
             58: "scp", 59: "snd", 60: "snd", 61: "tdm", 62: "tdm", 64: "scp", 65: "tdm", 66: "", 67: "tdm",
             68: "ctf", 69: "", 70: "", 71: "", 101: "", 255: ""}
# base mode -> the challenges' mode word (challenge_info.xml *_mode_win_count / *_mode_join_count)
WORD = {"tdm": "tdm", "snd": "snd", "scp": "dom", "ctf": "ctf", "frn": "fline", "take": "take", "cyb": "cyb",
        "gg": "gdm", "brm": "tbr"}
# the server's own picks where the base mode doesn't decide (each has its own word, or no base at all)
OWN = {2: "ffa", 56: "gdm", 45: "br", 50: "duel", 70: "tdm", 71: "ffa", 29: "epr", 32: "des"}
# no word: the Tutorial and Gun Range (played on the PC), the bot modes (xp_gp_only_modes), Snowball (ctb), Pistol
# Match Random (66: the match is the drawn 64 or 67), Custom Game; Clan Match (35) and Ranked Match (48) have no
# base mode (clan_match_join / rank_match_* count them)
NONE = {9, 17, 18, 35, 48, 66, 69, 101, 255}


class ModeKeysGameData(unittest.TestCase):
    def test_every_game_mode_has_its_word(self):
        for mode, base in sorted(GAME_BASE.items()):
            with self.subTest(mode=mode):
                want = OWN.get(mode) or WORD.get(base)
                if mode in NONE:
                    self.assertIsNone(progress.MODE_KEYS.get(mode))
                else:
                    self.assertEqual(progress.MODE_KEYS.get(mode), want)

    def test_every_word_a_challenge_uses_has_a_mode(self):
        words = set(progress.MODE_KEYS.values()) | set(getattr(progress, "OWN_MODE_KEYS", {}).values())
        for c in progress.data()["challenges"]:
            a = c.get("action") or ""
            for tail in ("_mode_win_count", "_mode_join_count"):
                if a.endswith(tail) and not a.startswith("special_"):
                    self.assertIn(a[:-len(tail)], words, a)

    def test_pistol_match_win_counts_as_secure_point(self):
        dom = next(c for c in progress.data()["challenges"] if c["action"] == "dom_mode_win_count")
        tdm = next(c for c in progress.data()["challenges"] if c["action"] == "tdm_mode_win_count")
        self.assertEqual(progress._matches(dom, "match", {"mode": 64, "map": 1028, "won": True}), 1)
        self.assertEqual(progress._matches(dom, "match", {"mode": 64, "map": 1028, "won": False}), 0)
        self.assertEqual(progress._matches(tdm, "match", {"mode": 64, "map": 1028, "won": True}), 0)
        # Pistol Match TDM and CTF are their own bases' wins
        self.assertEqual(progress._matches(tdm, "match", {"mode": 67, "map": 1028, "won": True}), 1)
        self.assertEqual(progress._matches(dom, "match", {"mode": 67, "map": 1028, "won": True}), 0)

    def test_a_pistol_match_win_moves_the_secure_point_challenge(self):
        st = {}
        moved = progress.record(st, "match", {"mode": 64, "map": 1028, "won": True})
        ids = {m[1] for m in moved if m[0] == "challenge"}
        dom = {c["index"] for c in progress.data()["challenges"] if c["action"] == "dom_mode_win_count"}
        active = set(progress.active_challenges(st)) & dom
        self.assertTrue(active, "no Secure Point win challenge open on a new account")
        self.assertTrue(active <= ids)


if __name__ == "__main__":
    unittest.main()
