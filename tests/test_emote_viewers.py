# SPDX-License-Identifier: AGPL-3.0-only
"""Emotes a viewer's game doesn't play (Nov 20: podium emotes
"work 50/50"; a player): the receiving
game plays an F5-F7 emote only while its own loadout fills that key's slot.
Each emote is logged (emote_seen); with emote_radio_remap a viewer lacking the
key gets it on a key their loadout fills."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class V:
    def __init__(self, account_id, launch):
        self.account_id = account_id
        self.launch_id = launch
        self.entity = 0x3300 + account_id


class Match:
    def __init__(self, players):
        self.players = {p.launch_id: p for p in players}


EMOTES = {
    1: [(0, 10501), (0, 10502), (0, 10531), None],     # all three keys
    2: [(0, 10501), (0, 10502), None, None],           # F7 empty
    3: [None, (0, 0xFFFF), None, None],                # none
}


class Viewers(unittest.TestCase):
    def setUp(self):
        for name in ("loadout_block", "parse_loadout_block", "match_settings", "_push_tcp", "_match_msgs_for",
                     "_log_event", "_broadcast"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        lf.loadout_block = lambda aid: aid
        lf.parse_loadout_block = lambda block, off: ({"emotes": EMOTES[block]}, 0)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.sent, self.logs, self.bcast = [], [], []
        lf._push_tcp = lambda p, msgs: self.sent.append((p.account_id, list(msgs)))
        lf._match_msgs_for = lambda launch, msgs: msgs
        lf._log_event = lambda ev, **kw: self.logs.append((ev, kw))
        lf._broadcast = self.bcast.extend
        lf._EMOTE_LOGS.clear()
        self.viewers = [V(1, b"L1"), V(2, b"L2"), V(3, b"L3")]
        p = mock.patch.object(lf.matchstate, "MATCH", Match(self.viewers))
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def a0(radio, emote=10531):
        return b"\xa0\x00\x00" + struct.pack("<III", radio, 0x3301, emote)

    def test_logged_and_left_to_the_broadcast_without_the_trial(self):
        self.assertFalse(lf._emote_out(self.a0(16), self.viewers[0], "key"))
        self.assertEqual(self.sent, [])
        ev, kw = self.logs[-1]
        self.assertEqual(ev, "emote_seen")
        self.assertEqual((kw["radio"], kw["viewers"], kw["lacking"], kw["empty"], kw["moved"]), (16, 3, 2, 1, 0))
        self.assertIs(kw["over"], False)

    def test_remap_puts_it_on_a_key_the_viewer_fills(self):
        self.settings["emote_radio_remap"] = True
        self.assertTrue(lf._emote_out(self.a0(16), self.viewers[0], "key"))
        radios = {aid: struct.unpack_from("<I", msgs[0], 3)[0] for aid, msgs in self.sent}
        self.assertEqual(radios, {1: 16, 2: 14, 3: 16})       # 3 has none: unchanged
        emotes = {struct.unpack_from("<I", msgs[0], 11)[0] for _aid, msgs in self.sent}
        self.assertEqual(emotes, {10531})
        self.assertEqual(self.logs[-1][1]["moved"], 1)

    def test_other_radio_messages_are_not_emotes(self):
        self.settings["emote_radio_remap"] = True
        self.assertFalse(lf._emote_out(self.a0(9, 0), self.viewers[0]))
        self.assertFalse(lf._emote_out(self.a0(14, 0), self.viewers[0]))
        self.assertEqual(self.logs, [])

    def test_send_falls_back_to_the_broadcast(self):
        lf._emote_send(self.a0(14), None, "bot")
        self.assertEqual(len(self.bcast), 1)
        self.assertIsNone(self.logs[-1][1]["over"])

    def test_the_log_is_capped_a_match(self):
        for _ in range(lf.EMOTE_LOG_MAX + 5):
            lf._emote_out(self.a0(14), self.viewers[0])
        self.assertEqual(len(self.logs), lf.EMOTE_LOG_MAX)


if __name__ == "__main__":
    unittest.main()
