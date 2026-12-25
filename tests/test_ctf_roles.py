# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag bots with a job (Nov 26, Gas Station): an enemy carrier stopped just outside its
goal box (Gas Station's NAF goal had no bot path point inside it), nobody chased a player carrying their flag, and
bots stood round a flag without stepping on it. ctf._bot_roles (chasers, a toucher) and ctf._goal_node."""
import json
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, ctf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401  (its loop ends a flag match with nobody in it)
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

GAS = 1028


class Base(unittest.TestCase):
    def setUp(self):
        saved_s = dict(ctf.S)
        saved_bots = dict(bots._STATE["bots"])
        saved_nav = dict(bots._NAV)
        saved_players = dict(bots._PLAYERS)
        had_grid = "sight3d" in bots._STATE
        grid = bots._STATE.get("sight3d")

        def restore():
            ctf.S.clear()
            ctf.S.update(saved_s)
            bots._STATE["bots"].clear()
            bots._STATE["bots"].update(saved_bots)
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            bots._PLAYERS.clear()
            bots._PLAYERS.update(saved_players)
            if had_grid:
                bots._STATE["sight3d"] = grid
            else:
                bots._STATE.pop("sight3d", None)
        self.addCleanup(restore)
        bots._STATE["bots"].clear()
        bots._PLAYERS.clear()
        bots._STATE["sight3d"] = None
        ctf.S.clear()
        ctf.S.update(phase="live", map=GAS, score={0: 0, 1: 0}, flags={0: {}, 1: {}})
        for team in (0, 1):
            ctf.S["flags"][team].update(state="home", carrier=None, pos=ctf._home(team), obj=100 + team)
        p = mock.patch.object(lf, "match_settings", lambda: {"ctf_bot_roles": True})
        p.start()
        self.addCleanup(p.stop)

    def bot(self, ent, team, pos):
        bots._STATE["bots"][ent] = {"team": team, "hp": 100, "pos": list(pos), "path": [1, 2]}
        return bots._STATE["bots"][ent]


class Roles(Base):
    def test_nearest_three_chase_a_player_carrying_their_flag(self):
        carrier_pos = [0.0, 0.0, 0.0]
        bots._PLAYERS[9] = {"pos": carrier_pos, "team": 1}
        ctf.S["flags"][0].update(state="carried", carrier=9)
        for i, d in enumerate((500, 900, 1500, 3000, 8000)):
            self.bot(100 + i, 0, (d, 0.0, 0.0))
        ctf._bot_roles()
        chasing = sorted(e for e, k in ctf.S["roles"].items() if k == "chase")
        self.assertEqual(chasing, [100, 101, 102])
        self.assertEqual(bots._STATE["bots"][100]["focus"], carrier_pos)
        self.assertEqual(bots._STATE["bots"][100]["path"], [])           # a new route now
        self.assertNotIn("focus", bots._STATE["bots"][104])

    def test_the_nearest_steps_onto_the_enemy_flag(self):
        flag = ctf._home(1)
        a = self.bot(200, 0, (flag[0] + 400, flag[1], flag[2]))
        self.bot(201, 0, (flag[0] + 900, flag[1], flag[2]))
        ctf._bot_roles()
        self.assertEqual(ctf.S["roles"], {200: "touch"})
        self.assertEqual(a["focus_radius"], ctf.TOUCH_RADIUS)
        self.assertEqual(a["focus"], list(flag))

    def test_roles_end_when_the_job_does(self):
        bots._PLAYERS[9] = {"pos": [0.0, 0.0, 0.0], "team": 1}
        ctf.S["flags"][0].update(state="carried", carrier=9)
        b = self.bot(100, 0, (500.0, 0.0, 0.0))
        ctf._bot_roles()
        self.assertIn("focus", b)
        ctf.S["flags"][0].update(state="home", carrier=None)
        ctf._bot_roles()
        self.assertNotIn("focus", b)
        self.assertNotIn(100, ctf.S["roles"])

    def test_off(self):
        bots._PLAYERS[9] = {"pos": [0.0, 0.0, 0.0], "team": 1}
        ctf.S["flags"][0].update(state="carried", carrier=9)
        self.bot(100, 0, (500.0, 0.0, 0.0))
        with mock.patch.object(lf, "match_settings", lambda: {"ctf_bot_roles": False}):
            ctf._bot_roles()
        self.assertEqual(ctf.S["roles"], {})


class GoalPoint(Base):
    def load(self):
        nav = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "map_nav.json")))
        bots.set_nav(json.loads(json.dumps(nav["gas_station"])))

    def test_a_map_loaded_again_gets_its_point_again(self):
        """The point was remembered by the list's id(), which a later map's list can get again: then no point (Dec 23)."""
        for _ in range(6):
            self.load()
            n = len(bots._NAV["nodes"])
            self.assertEqual(ctf._goal_node(0), n)
            bots._NAV["nodes"] = bots._NAV["edges"] = None

    def test_gas_station_naf_goal_gets_a_point_inside(self):
        self.load()
        n0 = len(bots._NAV["nodes"])
        self.assertFalse(any(ctf._in_box(ctf.GOAL[0], n) for n in bots._NAV["nodes"]))
        node = ctf._goal_node(0)
        self.assertEqual(node, n0)
        self.assertTrue(ctf._in_box(ctf.GOAL[0], bots._NAV["nodes"][node]))
        self.assertTrue(bots._NAV["edges"][node])
        for i in bots._NAV["edges"][node]:
            self.assertIn(node, bots._NAV["edges"][i])
        self.assertEqual(ctf._goal_node(0), node)                        # once a map load
        self.assertEqual(len(bots._NAV["nodes"]), n0 + 1)

    def test_a_carrier_bot_heads_for_it(self):
        self.load()
        ctf.S["focus_set"] = set()
        b = self.bot(300, 0, (0.0, 0.0, 0.0))                           # NAF bot with EDEN's flag
        ctf.S["flags"][1].update(state="carried", carrier=300)
        ctf._carrier_focus()
        node = ctf.S["goal_nodes"][0][1]
        self.assertEqual(b["focus"], bots._NAV["nodes"][node])
        self.assertEqual(b["focus_radius"], ctf.TOUCH_RADIUS)
        self.assertTrue(ctf._in_box(ctf.GOAL[0], b["focus"]))


if __name__ == "__main__":
    unittest.main()
