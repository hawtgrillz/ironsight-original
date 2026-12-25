# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player's report. With "snd_bomb_fetch" the
nearest living attacking bot goes for a bomb lying on the ground on every route (its focus) and takes it within
snd.FETCH_RADIUS; the others keep to BOT_PICKUP_RADIUS."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402,F401
from sightline_dev import snd, bots  # noqa: E402
from tests.test_snd import P  # noqa: E402
from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401  (the round thread off)


class Fetch(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("bots", "live_at", "snd_bomb_fetch", "snd_roles", "objectives")}
        saved_players = dict(bots._PLAYERS)

        def restore():
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
            bots._PLAYERS.clear()
            bots._PLAYERS.update(saved_players)
        self.addCleanup(restore)
        self.addCleanup(snd.reset)
        bots._STATE["bots"] = {0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._PLAYERS[0x403] = {"hp": 100, "team": 1, "dead": False}
        bots._STATE["live_at"] = 0.0
        bots._STATE["snd_roles"] = True
        snd.start_match([P(0x401), P(0x403)], now=0.0)
        self.assertIsNone(snd.S["carrier"])
        self.pos = list(snd.S["bomb_drop_pos"])
        att = snd.attack_team()
        # two attacking bots, 10 m and 30 m from the bomb
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": att, "block": None,
                                       "pos": [self.pos[0] + 1000.0, self.pos[1], self.pos[2]]}
        bots._STATE["bots"][0x2004] = {"hp": 100, "team": att, "block": None,
                                       "pos": [self.pos[0] - 3000.0, self.pos[1], self.pos[2]]}
        snd.S["bots_wait_until"] = 0.0          # the players' head start is over

    def test_off_nobody_is_sent(self):
        bots._STATE["snd_bomb_fetch"] = False
        snd._roles()
        self.assertIsNone(bots._STATE["bots"][0x2003].get("focus"))
        self.assertIsNone(bots._STATE["bots"][0x2004].get("focus"))

    def test_the_nearest_attacking_bot_goes_for_it(self):
        bots._STATE["snd_bomb_fetch"] = True
        snd._roles()
        self.assertEqual(bots._STATE["bots"][0x2003].get("focus"), self.pos)
        self.assertIsNone(bots._STATE["bots"][0x2004].get("focus"))

    def test_the_fetcher_takes_it_about_as_close_as_a_player(self):
        bots._STATE["snd_bomb_fetch"] = True
        snd._roles()
        self.assertEqual(bots._STATE["bots"][0x2003].get("focus_radius"), snd.FETCH_GOAL_RADIUS)
        # A player: it took it 1-1.5 m further than a player can; 2 m away and still walking: not yet
        bots._STATE["bots"][0x2004]["pos"] = [self.pos[0] - 180.0, self.pos[1], self.pos[2]]
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 200.0, self.pos[1], self.pos[2]]
        bots._STATE["bots"][0x2003]["path"] = [1, 2]
        snd._bot_plant(time.monotonic())
        self.assertIsNone(snd.S["carrier"])
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 100.0, self.pos[1], self.pos[2]]
        snd._bot_plant(time.monotonic())
        self.assertEqual(snd.S["carrier"], 0x2003)

    def test_at_its_route_s_end_a_little_further_is_fine(self):
        bots._STATE["snd_bomb_fetch"] = True
        snd._roles()
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 220.0, self.pos[1], self.pos[2]]
        bots._STATE["bots"][0x2003]["path"] = []          # the node nearest the bomb: as close as it gets
        snd._bot_plant(time.monotonic())
        self.assertEqual(snd.S["carrier"], 0x2003)

    def test_off_the_old_reach(self):
        bots._STATE["snd_bomb_fetch"] = False
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 190.0, self.pos[1], self.pos[2]]
        snd._bot_plant(time.monotonic())
        self.assertEqual(snd.S["carrier"], 0x2003)

    def test_a_dead_fetcher_is_replaced(self):
        bots._STATE["snd_bomb_fetch"] = True
        snd._roles()
        bots._STATE["bots"][0x2003]["hp"] = 0
        snd._roles()
        self.assertEqual(bots._STATE["bots"][0x2004].get("focus"), self.pos)

    def test_not_during_the_players_head_start(self):
        bots._STATE["snd_bomb_fetch"] = True
        snd.S["bots_wait_until"] = time.monotonic() + 5.0
        snd._roles()
        self.assertIsNone(bots._STATE["bots"][0x2003].get("focus"))

    def test_head_start_a_bot_stepping_on_it_takes_it(self):
        # Nov 28, a player's report
        self.addCleanup(bots._STATE.__setitem__, "snd_step_pickup", bots._STATE.get("snd_step_pickup", True))
        bots._STATE["snd_step_pickup"] = True
        snd.S["bots_wait_until"] = time.monotonic() + 5.0
        bots._STATE["bots"][0x2003]["pos"] = list(self.pos)
        snd._bot_plant(time.monotonic())
        self.assertIsNone(snd.S["carrier"])                # started the round on it: not taken
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 190.0, self.pos[1], self.pos[2]]
        snd._bot_plant(time.monotonic())
        self.assertIsNone(snd.S["carrier"])                # near, not on it: left for the players
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 60.0, self.pos[1], self.pos[2]]
        snd._bot_plant(time.monotonic())
        self.assertEqual(snd.S["carrier"], 0x2003)

    def test_head_start_step_pickup_off(self):
        self.addCleanup(bots._STATE.__setitem__, "snd_step_pickup", bots._STATE.get("snd_step_pickup", True))
        bots._STATE["snd_step_pickup"] = False
        snd.S["bots_wait_until"] = time.monotonic() + 5.0
        bots._STATE["bots"][0x2003]["pos"] = [self.pos[0] + 30.0, self.pos[1], self.pos[2]]
        snd._bot_plant(time.monotonic())
        self.assertIsNone(snd.S["carrier"])


if __name__ == "__main__":
    unittest.main()
