# SPDX-License-Identifier: AGPL-3.0-only
"""the test server's !path and !mark (Nov 11)."""
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402

ME = 0x4BD


class DebugCommands(unittest.TestCase):
    def setUp(self):
        self.me = SimpleNamespace(entity=ME, launch_id=b"debug-cmd-01", account_id=9412)
        self.events = []
        self.settings = {"debug_commands": True}
        nav = {"nodes": [[0, 0, 0], [1000, 0, 0]], "edges": [[1], [0]]}
        for p in (mock.patch.object(lf, "match_settings", lambda: self.settings),
                  mock.patch.object(lf, "_player_of", lambda s: self.me),
                  mock.patch.dict(lf._round_clock, {self.me.launch_id: 1.0}),
                  mock.patch.dict(lf._match_mode, {self.me.launch_id: 1}),
                  mock.patch.dict(bots._PLAYERS, {ME: {"pos": [120.0, 0.0, 40.0], "team": 1, "t": time.monotonic()}}),
                  mock.patch.dict(bots._STATE, {"map_name": "titan", "heat": {bots.nav_cell((120, 0, 40)): 17}}),
                  mock.patch.object(bots, "_NAV", nav),
                  mock.patch.object(lf, "_log_event", lambda ev, **f: self.events.append((ev, f)))):
            p.start()
            self.addCleanup(p.stop)

    def text(self, lines):
        return "".join(m.decode("latin-1", "ignore") for m in lines).replace("\x00", "")

    def test_path(self):
        lines = lf.path_mark_lines(None, "/path bots never come up here")
        ev, f = self.events[-1]
        self.assertEqual(ev, "path_mark")
        self.assertEqual((f["map"], f["pos"], f["nav"], f["heat"], f["note"]),
                         ("titan", [120, 0, 40], 126, 17, "bots never come up here"))
        self.assertIn("17 times", self.text(lines))

    def test_mark(self):
        lines = lf.test_mark_lines(None, "/mark 12 the master started with one not ready")
        ev, f = self.events[-1]
        self.assertEqual((ev, f["item"], f["note"], f["map"]), ("test_mark", 12, "the master started with one not ready", "titan"))
        self.assertIn("#12", self.text(lines))
        self.events.clear()
        lf.test_mark_lines(None, "/mark twelve")
        self.assertEqual(self.events, [])                       # needs the number

    def test_off_elsewhere(self):
        self.settings = {}
        lf.path_mark_lines(None, "/path")
        lf.test_mark_lines(None, "/mark 3")
        self.assertEqual(self.events, [])

    def test_cam(self):
        self.settings = {"debug_commands": True, "cam_command": True}
        timers = []
        with mock.patch.object(lf, "chat_admin", lambda s, h=None: True), \
                mock.patch.dict(bots._STATE, {"timers": timers}):
            self.assertIn("120 0 40 on titan", self.text(lf.cam_lines(None, "/cam")))
            lines = lf.cam_lines(None, "/cam 100 900 -2000 90 -45")
            self.assertIn("Moving you to 100 900 -2000, facing 90 / -45", self.text(lines))
            ev, f = self.events[-1]
            self.assertEqual((ev, f["to"], f["yaw"], f["pitch"]), ("cam", [100, 900, -2000], 90.0, -45.0))
            self.assertEqual(len(timers), 1)
            seen = []
            player = SimpleNamespace(entity=ME, account_id=9412)
            with mock.patch.object(lf.matchstate.MATCH, "players", {1: player}), \
                    mock.patch.object(bots, "current_entity", lambda e: e), \
                    mock.patch.object(bots, "reset_player", lambda e: bots._PLAYERS[e].pop("dead", None)), \
                    mock.patch.object(lf, "player_team", lambda p: 1), \
                    mock.patch.object(lf, "_broadcast", lambda m: None), \
                    mock.patch.object(bots, "no_damage", lambda e: b""), \
                    mock.patch.object(lf, "_respawn_everywhere",
                                      lambda e, pos=None: seen.append((e, pos, dict(lf._CAM_FACE)))):
                timers[0][1]()
            self.assertEqual(seen, [(ME, [100.0, 900.0, -2000.0], {9412: (-45.0, 90.0)})])
            self.assertNotIn(9412, lf._CAM_FACE)                  # used up
            timers.clear()
            self.assertIn("!cam X Y Z", self.text(lf.cam_lines(None, "/cam 1 2")))
            self.assertIn("!cam X Y Z", self.text(lf.cam_lines(None, "/cam a b c")))
            self.assertIn("!cam X Y Z", self.text(lf.cam_lines(None, "/cam 1 2 nan")))
            self.assertEqual(timers, [])
            lf.cam_lines(None, "/cam turn 180")
            self.assertEqual(self.events[-1][1]["to"], [120, 0, 40])
            self.assertEqual(self.events[-1][1]["pitch"], 0.0)
        with mock.patch.object(lf, "chat_admin", lambda s, h=None: False), \
                mock.patch.dict(bots._STATE, {"timers": timers}):
            self.assertIn("Only the admins", self.text(lf.cam_lines(None, "/cam 1 2 3")))
        self.settings = {"debug_commands": True}
        with mock.patch.object(lf, "chat_admin", lambda s, h=None: True):
            self.assertIn("test server", self.text(lf.cam_lines(None, "/cam 1 2 3")))


if __name__ == "__main__":
    unittest.main()
