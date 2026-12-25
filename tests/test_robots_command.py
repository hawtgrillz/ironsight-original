# SPDX-License-Identifier: AGPL-3.0-only
"""!robots (Nov 20: the robot characters Resource Takeover doesn't use): the test server
only, one of each (or one character) into the marked zone, outside the waves."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import takeover  # noqa: E402


class P:
    account_id = 77
    entity = 0x3301
    launch_id = b"LAUNCH01"


class Robots(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "_player_of", "_takeover_spots", "_npc_costume", "_push_tcp",
                     "_takeover_live", "_log_event", "_server_line"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.settings = {"takeover_robots_command": True}
        lf.match_settings = lambda: dict(self.settings)
        lf._player_of = lambda s: P()
        lf._takeover_spots = lambda letter, n: [[float(i), 0.0, 0.0] for i in range(n)]
        self.costumes = []
        lf._npc_costume = lambda ent, npc: (self.costumes.append((ent, npc)), [b"AF%d" % npc["char"]])[1]
        self.pushed, self.logs = [], []
        lf._push_tcp = lambda p, msgs: self.pushed.extend(msgs)
        lf._takeover_live = lambda: [P()]
        lf._log_event = lambda ev, **kw: self.logs.append((ev, kw))
        lf._server_line = lambda text: text
        self.added = []

        def add_npc(prop, modifier, pos, hp, gun, team=3, name=None, hold=False):
            self.added.append((prop, name, team, hp))
            return 0x7000 + len(self.added), [b"PLAIN"]
        p = mock.patch.object(lf.bots, "add_npc", add_npc)
        p.start()
        self.addCleanup(p.stop)
        saved_s = dict(takeover.S)
        self.addCleanup(lambda: (takeover.S.clear(), takeover.S.update(saved_s)))
        takeover.S.update(on=True, marker="b", alive={})
        lf._round_clock[P.launch_id] = 0.0
        self.addCleanup(lf._round_clock.pop, P.launch_id, None)
        lf._finished.discard(P.launch_id)
        lf._robots_last.clear()

    def test_one_of_each_outside_the_waves(self):
        out = lf.robots_lines(None, "/robots")
        self.assertEqual(len(self.added), len(lf.ROBOT_CHARS))
        self.assertEqual({c for _e, c in [(e, n["char"]) for e, n in self.costumes]}, {c for c, _n in lf.ROBOT_CHARS})
        self.assertTrue(all(t == takeover.NPC_TEAM for _p, _n, t, _h in self.added))
        self.assertEqual(takeover.S["alive"], {})                    # not part of a wave
        self.assertEqual(len(self.pushed), len(lf.ROBOT_CHARS))
        self.assertIn("zone B", out[0])
        self.assertEqual(self.logs[-1][1]["zone"], "b")

    def test_one_character_and_the_gap(self):
        lf.robots_lines(None, "/robots 10045")
        self.assertEqual([n["char"] for _e, n in self.costumes], [10045])
        self.assertEqual(self.added[0][1], "npc00033")
        self.assertIn("ago", lf.robots_lines(None, "/robots 10046")[0])

    def test_bad_character_and_off(self):
        self.assertIn("!robots list", lf.robots_lines(None, "/robots 1")[0])
        self.assertEqual(self.added, [])
        self.settings["takeover_robots_command"] = False
        self.assertIn("test server", lf.robots_lines(None, "/robots")[0])

    def test_list_names_every_body_with_its_id(self):
        out = lf.robots_list_lines()
        text = " ".join(out)
        for c, _n in lf._all_robot_chars():
            self.assertIn(str(c), text)
        self.assertIn("Metal Reaper", text)
        self.assertTrue(all(len(line) <= 127 for line in out))
        self.assertEqual(self.added, [])

    def test_all_brings_every_body(self):
        lf.robots_lines(None, "/robots all")
        self.assertEqual(sorted(n["char"] for _e, n in self.costumes), sorted(c for c, _n in lf._all_robot_chars()))
        self.assertEqual(len(self.costumes), len(lf.TAKEOVER_CHARS) + len(lf.ROBOT_CHARS))

    def test_a_takeover_body_by_id(self):
        lf.robots_lines(None, "/robots 10037")
        self.assertEqual([n["char"] for _e, n in self.costumes], [10037])

    def test_they_stand_still_unless_fight(self):
        made = {}

        def add_npc(prop, modifier, pos, hp, gun, team=3, name=None, hold=False):
            ent = 0x7100 + len(made)
            made[ent] = {"hp": hp, "pos": list(pos)}
            lf.bots._STATE["bots"][ent] = made[ent]
            return ent, [b"PLAIN"]
        self.addCleanup(lambda: [lf.bots._STATE["bots"].pop(e, None) for e in list(made)])
        with mock.patch.object(lf.bots, "add_npc", add_npc):
            lf.robots_lines(None, "/robots 10008")
            self.assertTrue(all(b.get("statue") for b in made.values()))
            lf._robots_last.clear()
            n0 = len(made)
            lf.robots_lines(None, "/robots fight 10008")
            self.assertFalse(any(b.get("statue") for e, b in made.items() if e >= 0x7100 + n0))

    def test_waves_off_and_on(self):
        self.assertIn("No more groups", lf.waves_lines(None, "/waves off")[0])
        self.assertTrue(takeover.S.get("waves_off"))
        self.assertIn("again", lf.waves_lines(None, "/waves on")[0])
        self.assertFalse(takeover.S.get("waves_off"))
        self.assertIn("!waves off", lf.waves_lines(None, "/waves")[0])
        self.settings["takeover_robots_command"] = False
        self.assertIn("test server", lf.waves_lines(None, "/waves off")[0])

    def test_a_statue_never_moves(self):
        import time
        bots = lf.bots
        bot = {"record": bytes([0x02]) + bytes(26), "hp": 100.0, "pos": [0.0, 0.0, 0.0], "yaw": 0, "path": [0, 1],
               "block": None, "spawn": [0, 0, 0], "last": time.monotonic() - 1.0, "target": None, "statue": True}
        bots._STATE["bots"][0x2A3C] = bot
        self.addCleanup(bots._STATE["bots"].pop, 0x2A3C, None)
        bots.state_inner(1, b"\x00" * 4)
        self.assertEqual(bot["pos"], [0.0, 0.0, 0.0])
        self.assertFalse(bot["moving"])

    def test_not_takeover(self):
        takeover.S["on"] = False
        self.assertIn("Resource Takeover", lf.robots_lines(None, "/robots")[0])
        self.assertEqual(self.added, [])


if __name__ == "__main__":
    unittest.main()
