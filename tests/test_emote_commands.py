# SPDX-License-Identifier: AGPL-3.0-only
"""Chat emote commands, free for everyone (Nov 14, the owner): !otl, !lol,
!sit ... from the 2019 build's act_command_info.xml, played as the F5-F7
keys play an emote (a0, social radio 14, the emote item), for everyone in
the match; in a worker's match the main process tells the worker."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf, workers  # noqa: E402

LAUNCH = b"E" * 16


class S:
    launch_id = LAUNCH
    account_id = 48


class P:
    launch_id = LAUNCH
    account_id = 48
    entity = 0x3301


def say(text):
    return b"\x2b\x00" + lf._chat_wstr(text) + lf._chat_wstr("")


class Router:
    def __init__(self, assigned):
        self.assigned = assigned
        self.told = []

    def tell(self, launch, kind, header=None, payload=b""):
        self.told.append((launch, kind, dict(header or {})))
        return True


class EmoteCommands(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "_broadcast", "_player_of", "_router", "relay_chat"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.sent = []
        lf._broadcast = self.sent.extend
        lf.relay_chat = lambda s, p, h=None: ["relayed"]
        self.player = P()
        lf._player_of = lambda s: self.player
        lf._router = lambda: None
        self.addCleanup(lf._emote_cmd_last.clear)
        lf._emote_cmd_last.clear()
        saved_clock, saved_fin = dict(lf._round_clock), set(lf._finished)
        self.addCleanup(lambda: (lf._round_clock.clear(), lf._round_clock.update(saved_clock)))
        self.addCleanup(lambda: (lf._finished.clear(), lf._finished.update(saved_fin)))
        lf._round_clock[LAUNCH] = 0.0
        lf._finished.discard(LAUNCH)
        saved_p = bots._PLAYERS.get(P.entity)
        self.addCleanup(lambda: bots._PLAYERS.__setitem__(P.entity, saved_p) if saved_p is not None
                        else bots._PLAYERS.pop(P.entity, None))
        bots._PLAYERS[P.entity] = {"pos": [0, 0, 0], "dead": False}

    def test_otl_plays_for_everyone(self):
        self.assertEqual(lf.chat_command(S(), say("!otl")), [])
        self.assertEqual(self.sent, [b"\xa0\x00\x00" + struct.pack("<III", 14, P.entity, 10501)])
        # not twice within the gap
        lf.chat_command(S(), say("!lol"))
        self.assertEqual(len(self.sent), 1)
        lf._emote_cmd_last.clear()
        lf.chat_command(S(), say("!CurtainCall"))
        self.assertEqual(struct.unpack_from("<I", self.sent[-1], 11)[0], 10510)

    def test_every_listed_command_has_an_emote(self):
        for name in lf.EMOTE_COMMAND_LIST:
            self.assertIn(name, lf.EMOTE_COMMANDS)
            self.assertTrue(10501 <= lf.EMOTE_COMMANDS[name] <= 10553)
            self.assertNotIn(lf.EMOTE_COMMANDS[name], (10511, 10512, 10513))     # no icon: nobody's
        out = lf.chat_command(S(), say("!emotes"))
        self.assertEqual(len(out), 1)
        self.assertIn("!otl !handshake".encode("utf-16le"), out[0])

    def test_dead_or_not_in_a_match(self):
        bots._PLAYERS[P.entity]["dead"] = True
        out = lf.chat_command(S(), say("!sit"))
        self.assertEqual(len(out), 1)
        self.assertEqual(self.sent, [])
        self.player = None
        lf._emote_cmd_last.clear()
        out = lf.chat_command(S(), say("!sit"))
        self.assertEqual(len(out), 1)
        self.assertEqual(self.sent, [])

    def test_a_worker_match_is_told(self):
        self.player = None
        r = Router({LAUNCH: 1})
        lf._router = lambda: r
        self.assertEqual(lf.chat_command(S(), say("!roger")), [])
        self.assertEqual(r.told, [(LAUNCH, workers.K_CALL, {"call": "emote", "item": 10544})])
        # the worker plays it
        saved = lf.matchstate.MATCH.by_launch
        self.addCleanup(setattr, lf.matchstate.MATCH, "by_launch", saved)
        lf.matchstate.MATCH.by_launch = lambda launch: P() if launch == LAUNCH else None
        lf.worker_message(workers.K_CALL, {"l": LAUNCH.hex(), "call": "emote", "item": 10544}, b"")
        self.assertEqual(self.sent, [b"\xa0\x00\x00" + struct.pack("<III", 14, P.entity, 10544)])

    def test_off_and_plain_chat(self):
        self.settings["emote_commands"] = False
        out = lf.chat_command(S(), say("!otl"))
        self.assertEqual(len(out), 1)
        self.assertEqual(self.sent, [])
        self.assertEqual(lf.chat_command(S(), say("otl")), ["relayed"])          # no "!": just chat


if __name__ == "__main__":
    unittest.main()
