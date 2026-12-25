# SPDX-License-Identifier: AGPL-3.0-only
"""A player who loads into a round whose bomb is planted sees it (Dec 23): the bomb object, the site's triggers and install_dem_,
which in the game's own script shows the bag, its light and its beep. match_settings "snd_join_planted" (off unless set)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
from test_snd import CHECK_FINISH, CHECK_START, P, names  # noqa: E402

snd, bots = login_flow.snd, login_flow.bots
PLANT = ["destructible_inst_a_sde1", "start_wait_inst_a_lp", "act_trg_inst_a_sat1", "main_inst_a_s"]
LOOP = ["destructible_inst_a_lpde1", "main_inst_a_lp", "end_wait_inst_a_lp", "on_wait_inst_a_lp"]


class JoinPlanted(unittest.TestCase):
    def setUp(self):
        saved_bots, saved_players = dict(bots._STATE.get("bots") or {}), dict(bots._PLAYERS)
        live, paused = bots._STATE.get("live_at"), bots._STATE.get("paused")
        self.addCleanup(lambda: (snd.reset(), bots._STATE.update(bots=saved_bots, live_at=live, paused=paused),
                                 bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        self.on = True
        for p in (mock.patch.object(snd, "_bomb_on_ground", lambda: False),
                  mock.patch.object(snd, "_setting", lambda k, d: self.on if k == "snd_join_planted" else d)):
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["bots"] = {0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._STATE["live_at"] = 0.0
        self.players, self.sent = [P(0x401)], []
        snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.joiner_bomb_msgs(), [])                 # carried
        snd.on_trigger(CHECK_START, now=10.0)
        self.planted = snd.on_trigger(CHECK_FINISH, now=15.0)

    def tick(self, now):
        return snd.tick(self.players, lambda e, pos=None: [], self.sent.extend, now)

    def test_what_the_others_got_at_the_plant(self):
        got = snd.joiner_bomb_msgs()
        self.assertEqual(names(got), PLANT + ["install_dem_a"])
        theirs = [m for m in self.planted if m[:1] == b"\x98"]
        self.assertEqual([m for m in got if m[:1] == b"\x98"], theirs)
        self.assertEqual(got[0][:9], bytes.fromhex("c400494c8814304ea0"))
        self.assertIn(snd.S["planted_body"], got[-1])

    def test_the_beeping_loop_too_once_it_began(self):
        loop = [m for m in self.tick(30.0) if m[:1] == b"\x98"]
        got = snd.joiner_bomb_msgs()
        self.assertEqual(names(got), PLANT + LOOP + ["install_dem_a"])
        self.assertEqual(got[5:9], loop)

    def test_off_or_after_the_round(self):
        self.on = False
        self.assertEqual(snd.joiner_bomb_msgs(), [])
        self.on = True
        self.tick(30.0)
        self.tick(55.1)                                               # it went off
        self.assertEqual(snd.joiner_bomb_msgs(), [])


if __name__ == "__main__":
    unittest.main()
