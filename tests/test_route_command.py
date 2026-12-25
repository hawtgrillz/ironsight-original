# SPDX-License-Identifier: AGPL-3.0-only
"""!route (Dec 11: show the bots the ways to go on every map): on the test server, !route start records where the
player walks, !route stop <words> logs it (route_track) for tools/nav_from_routes.py; jumps split it in pieces."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    account_id = 77
    entity = 0x3301
    launch_id = b"ROUTE001"


class Match:
    def __init__(self):
        self.p = P()

    def by_launch(self, launch):
        return self.p if launch == P.launch_id else None


class Route(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "_player_of", "_log_event", "_server_line", "_push_tcp", "current_map"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.addCleanup(setattr, lf.matchstate, "MATCH", lf.matchstate.MATCH)
        self.saved_players = dict(lf.bots._PLAYERS)
        self.addCleanup(self.restore)
        self.settings = {"debug_commands": True}
        lf.match_settings = lambda: dict(self.settings)
        lf._player_of = lambda s: P()
        self.logs, self.pushed = [], []
        lf._log_event = lambda ev, **kw: self.logs.append((ev, kw))
        lf._server_line = lambda text: text
        lf._push_tcp = lambda p, msgs: self.pushed.extend(msgs)
        lf.current_map = lambda: "station"
        lf.matchstate.MATCH = Match()
        lf._round_clock[P.launch_id] = 0.0
        lf._ROUTES.clear()

    def restore(self):
        lf._round_clock.pop(P.launch_id, None)
        lf._ROUTES.clear()
        lf.bots._PLAYERS.clear()
        lf.bots._PLAYERS.update(self.saved_players)

    def walk(self, *pts):
        for pt in pts:
            lf.bots._PLAYERS[P.entity] = {"pos": list(pt)}
            lf._route_tick()

    def test_start_walk_stop(self):
        out = lf.route_lines(None, "/route start")
        self.assertIn("Recording", out[0])
        self.walk((0, 0, 0), (50, 0, 0), (200, 0, 0), (400, 0, 0), (3000, 0, 0), (3200, 0, 0))
        out = lf.route_lines(None, "/route stop east stairs to the roof")
        self.assertIn("Saved route 'east stairs to the roof'", out[0])
        ev, kw = self.logs[-1]
        self.assertEqual(ev, "route_track")
        self.assertEqual(kw["words"], "east stairs to the roof")
        self.assertEqual(kw["segs"], [[[0, 0, 0], [200, 0, 0], [400, 0, 0]], [[3000, 0, 0], [3200, 0, 0]]])
        self.assertEqual(kw["account"], 77)
        self.assertEqual(lf._ROUTES, {})

    def test_cancel_and_no_recording(self):
        self.assertIn("No route", lf.route_lines(None, "/route stop x")[0])
        lf.route_lines(None, "/route start")
        self.walk((0, 0, 0), (300, 0, 0))
        self.assertIn("dropped", lf.route_lines(None, "/route cancel")[0])
        self.assertEqual(self.logs, [])

    def test_only_on_bug_hunters(self):
        self.settings = {}
        self.assertIn("test server", lf.route_lines(None, "/route start")[0])
        self.assertEqual(lf._ROUTES, {})

    def test_usage(self):
        self.assertIn("!route start", lf.route_lines(None, "/route")[0])

    def test_stops_by_itself(self):
        lf.route_lines(None, "/route start")
        self.walk(*[(i * 200, 0, 0) for i in range(lf.ROUTE_MAX_PTS + 5)])
        self.assertEqual(lf._ROUTES, {})
        self.assertEqual(self.logs[-1][1]["points"], lf.ROUTE_MAX_PTS)
        self.assertTrue(any("stopped by itself" in m for m in self.pushed))


if __name__ == "__main__":
    unittest.main()
