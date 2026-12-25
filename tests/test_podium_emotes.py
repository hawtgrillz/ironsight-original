# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' emotes on the podium (a player's idea): the bots among the top three
of the winning side emote once, a few seconds after FinishGame, with the
official emotes (BroadCastMessage a0 00 00 <radio> <entity> <emote>)."""

from pathlib import Path
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots


class PodiumEmotes(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._STATE.get("bots", {}))
        bots._STATE["bots"].clear()
        # bots 1-3 on team 0 (scores 50, 30, 10), bot 4 on team 1, an NPC
        for ent, pid, team in ((0x2101, 9001, 0), (0x2102, 9002, 0), (0x2103, 9003, 0), (0x2104, 9004, 1)):
            bots._STATE["bots"][ent] = {"id": struct.pack("<I", pid), "team": team, "hp": 100.0}
        bots._STATE["bots"][0x2105] = {"id": struct.pack("<I", 9005), "team": 0, "hp": 100.0, "npc": True}
        matchstate.MATCH.players.clear()
        self.p = matchstate.Player(b"P" * 16, 7, "p", 0x2501, 0)
        self.p.team = 0
        matchstate.MATCH.players[self.p.launch_id] = self.p
        bots._PLAYERS[0x2501] = {"team": 0}
        self.rank = {9001: (50, 5), 9002: (30, 3), 9003: (10, 1), 9004: (99, 9), 9005: (999, 9), 7: (40, 4)}
        self.timers = []
        self.scores = {0: 75, 1: 40}
        bots._STATE["live_at"] = 123.0
        bots._STATE.pop("podium_emotes_for", None)

        class T:
            def __init__(s, wait, fn):
                self.timers.append((wait, fn))
                s.daemon = False

            def start(s):
                pass
        self.patches = [mock.patch.object(login_flow, "_ffa_rank", lambda pid: self.rank.get(pid, (0, 0))),
                        mock.patch.object(login_flow, "_team_scores", lambda mode: dict(self.scores)),
                        mock.patch.object(login_flow.threading, "Timer", T)]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved)
        bots._PLAYERS.pop(0x2501, None)
        matchstate.MATCH.players.clear()

    def test_the_winning_side_s_podium_bots(self):
        # team 0 won: its top three are bot 9001 (50), the player (40), bot 9002 (30)
        self.assertEqual(login_flow._podium_bots(1), [0x2101, 0x2102])
        self.scores = {0: 40, 1: 75}
        self.assertEqual(login_flow._podium_bots(1), [0x2104])
        self.scores = {0: 40, 1: 40}
        self.assertEqual(login_flow._podium_bots(1), [])                 # a draw: nobody
        ffa = next(iter(login_flow.FFA_MODES))
        self.assertEqual(login_flow._podium_bots(ffa), [0x2104, 0x2101])   # the top three of everyone

    def test_once_a_match_with_official_emotes(self):
        real = login_flow.match_settings
        with mock.patch.object(login_flow, "PODIUM_EMOTE_CHANCE", 1.0), \
                mock.patch.object(login_flow, "match_settings", lambda: dict(real(), bot_podium_emotes=True)):
            got = login_flow._podium_emotes_later(1, random.Random(4))
            self.assertEqual(login_flow._podium_emotes_later(1, random.Random(4)), [])   # the next player's 51
        self.assertEqual(len(got), 2)
        emotes = {e for e, _w in login_flow.PODIUM_EMOTES}
        for wait, msg in got:
            self.assertTrue(login_flow.PODIUM_EMOTE_S[0] <= wait <= login_flow.PODIUM_EMOTE_S[1])
            self.assertEqual(msg[:3], b"\xa0\x00\x00")
            radio, ent, emote = struct.unpack_from("<III", msg, 3)
            self.assertIn(radio, (14, 15, 16))
            self.assertIn(ent, (0x2101, 0x2102))
            self.assertIn(emote, emotes)
        self.assertEqual(len(self.timers), 2)
        sent = []
        with mock.patch.object(login_flow, "_broadcast", sent.extend):
            self.timers[0][1]()
        self.assertEqual(sent, [got[0][1]])

    def test_setting_off(self):
        with mock.patch.object(login_flow, "match_settings", lambda: {"bot_podium_emotes": False}):
            self.assertEqual(login_flow._podium_emotes_later(1), [])


if __name__ == "__main__":
    unittest.main()
