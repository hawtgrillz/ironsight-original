# SPDX-License-Identifier: AGPL-3.0-only
"""The "tcp_rule_miss" log line (tcp_rule_miss_log, default off) and the "!endbarrel" test
helper (test_end_barrel, default off, admins only). No network: nothing here opens or patches sockets."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots


class S:
    def __init__(self, lid=b"R" * 16, aid=51):
        self.launch_id, self.account_id = lid, aid


class RuleMiss(unittest.TestCase):
    def setUp(self):
        self.logged = []
        self.settings = {"tcp_rule_miss_log": True}
        self.p = [mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(login_flow, "_log_event", lambda ev, **kw: self.logged.append((ev, kw))),
                  mock.patch.object(login_flow, "_player_of", lambda s: None)]
        for x in self.p:
            x.start()
        login_flow._RULE_MISS.clear()

    def tearDown(self):
        for x in self.p:
            x.stop()
        login_flow._RULE_MISS.clear()

    def test_once_per_key_per_hour_with_count(self):
        s = S()
        for i in range(5):
            login_flow._note_rule_miss(s, b"\x6c\x99hello", now=100.0 + i)
        login_flow._note_rule_miss(s, b"\x6c\x98", now=101.0)                 # another key: its own line
        login_flow._note_rule_miss(s, b"\x6c\x99", now=100.0 + 3601)          # an hour on: the count since
        ev = [kw for e, kw in self.logged if e == "tcp_rule_miss"]
        self.assertEqual([(k["op"], k["seen"]) for k in ev], [("6c99", 1), ("6c98", 1), ("6c99", 5)])
        self.assertEqual(ev[0]["n"], 7)
        self.assertNotIn("hello", repr(ev))                                   # never the payload itself

    def test_off_by_default(self):
        self.settings.pop("tcp_rule_miss_log")
        login_flow._note_rule_miss(S(), b"\x6c\x99", now=100.0)
        self.assertEqual(self.logged, [])


class EndBarrel(unittest.TestCase):
    def setUp(self):
        self.lines, self.logged, self.kills = [], [], []
        self.settings = {"test_end_barrel": True, "admins": [51]}
        self.me = matchstate.Player(b"Q" * 16, 51, "adm", 0x2801, 0)
        self.p = [mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(login_flow, "_log_event", lambda ev, **kw: self.logged.append((ev, kw))),
                  mock.patch.object(login_flow, "_server_line", lambda t: t),
                  mock.patch.object(login_flow, "_player_of", lambda s: self.me),
                  mock.patch.object(login_flow, "match_mode", lambda s: 2),
                  mock.patch.object(login_flow, "match_goal", lambda m: 30),
                  mock.patch.object(bots, "debug_kill_nearest",
                                    lambda e, b, weapon=1: self.kills.append((e, weapon)) or True)]
        for x in self.p:
            x.start()
        self.key = bots._stat_key(self.me.entity)
        self.saved = bots._STATS.pop(self.key, None)

    def tearDown(self):
        for x in self.p:
            x.stop()
        bots._STATS.pop(self.key, None)
        if self.saved is not None:
            bots._STATS[self.key] = self.saved

    def test_ends_with_a_barrel_kill(self):
        out = login_flow.end_barrel_lines(S(aid=51))
        self.assertEqual(out, [])
        self.assertEqual(self.kills, [(self.me.entity, 0xFFFF)])
        self.assertEqual(bots._STATS[self.key]["kills"], 29)                  # the kill makes it 30: the goal
        self.assertTrue(any(e == "test_end_barrel" for e, _ in self.logged))

    def test_refusals(self):
        self.settings["test_end_barrel"] = False
        self.assertIn("off", login_flow.end_barrel_lines(S(aid=51))[0])
        self.settings["test_end_barrel"] = True
        self.assertIn("admins", login_flow.end_barrel_lines(S(aid=99))[0])   # not an admin
        with mock.patch.object(login_flow, "match_mode", lambda s: 1):       # Team Deathmatch
            self.assertIn("Free For All", login_flow.end_barrel_lines(S(aid=51))[0])
        self.assertEqual(self.kills, [])

    def test_chat_word(self):
        with mock.patch.object(login_flow, "end_barrel_lines", lambda s, h=None: ["called"]):
            said = "!endbarrel".encode("utf-16le")
            out = login_flow.chat_command(S(aid=51), b"\x2b\x00" + bytes([len(said)]) + said)
        self.assertEqual(out, ["called"])


if __name__ == "__main__":
    unittest.main()
