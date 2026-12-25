# SPDX-License-Identifier: AGPL-3.0-only
"""The server picks a flag up for a real player standing on it whose game never asks (Nov 24: a
bot-dropped flag 20 cm over the floor, the player on it 4.7 s, no GetFieldObject b3). Match setting
"ctf_server_pickup": ctf._player_assists, after ctf.ASSIST_HOLD seconds within ctf.ASSIST_RANGE."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

ctf = login_flow.ctf
bots = login_flow.bots
try:
    from test_ctf import hold_ctf_pump
except ImportError:
    from tests.test_ctf import hold_ctf_pump

NAF, EDEN = 0x401, 0x411


class Assist(unittest.TestCase):
    def setUp(self):
        hold_ctf_pump(self)
        bots._PLAYERS.clear()
        self.addCleanup(bots._PLAYERS.clear)
        bots._STATE["object"] = 1000
        ctf.start_match(1006)
        self.addCleanup(ctf.reset)
        self.events = []
        saved = ctf.EVENT_HOOK
        self.addCleanup(setattr, ctf, "EVENT_HOOK", saved)
        ctf.EVENT_HOOK = lambda **kw: self.events.append(kw)
        bots._PLAYERS[NAF] = {"team": 0, "dead": False, "pos": [5000, 0, 5000]}
        bots._PLAYERS[EDEN] = {"team": 1, "dead": False, "pos": [5000, 0, 5000]}
        p = mock.patch.object(login_flow, "match_settings", lambda: {"ctf_server_pickup": True})
        p.start(); self.addCleanup(p.stop)

    def run_for(self, seconds, step=0.1, t0=100.0):
        out, t = [], t0
        while t <= t0 + seconds + 1e-9:
            out += ctf._player_assists(t); t += step
        return out

    def test_enemy_flag_at_home_taken_after_hold(self):
        home = list(ctf.S["flags"][1]["pos"])
        bots._PLAYERS[NAF]["pos"] = [home[0] + 20, home[1] - 25, home[2]]     # on the stand, a bit lower
        self.assertEqual(self.run_for(0.3), [])
        self.assertEqual(ctf.S["flags"][1]["state"], "home")
        self.assertTrue(self.run_for(0.3, t0=100.4))
        self.assertEqual((ctf.S["flags"][1]["state"], ctf.S["flags"][1]["carrier"]), ("carried", NAF))
        self.assertEqual([e["outcome"] for e in self.events], ["assist", "take"])

    def test_own_flag_at_home_left_alone(self):
        home = list(ctf.S["flags"][0]["pos"])
        bots._PLAYERS[NAF]["pos"] = home
        self.assertEqual(self.run_for(1.0), [])
        self.assertEqual(ctf.S["flags"][0]["state"], "home")

    def test_dropped_flag_returned_by_own_team(self):
        ctf.S["flags"][0].update(state="dropped", pos=[1000.0, 262.0, 2000.0], carrier=None)
        ctf.S.setdefault("dropped_at", {})[0] = -1e9
        bots._PLAYERS[NAF]["pos"] = [1007, 241, 2000]                         # the flag 21 cm over their feet
        self.assertEqual(self.run_for(2.0), [])                              # the game's own return bar first
        self.assertEqual(ctf.S["flags"][0]["state"], "dropped")
        self.assertTrue(self.run_for(0.6, t0=102.0))
        self.assertEqual(ctf.S["flags"][0]["state"], "home")
        self.assertEqual([e["outcome"] for e in self.events], ["assist", "return"])

    def test_passing_by_or_too_far_does_nothing(self):
        home = list(ctf.S["flags"][1]["pos"])
        bots._PLAYERS[NAF]["pos"] = [home[0] + 200, home[1], home[2]]         # 2 m off
        self.assertEqual(self.run_for(1.0), [])
        bots._PLAYERS[NAF]["pos"] = [home[0], home[1], home[2]]
        self.assertEqual(self.run_for(0.2, t0=105.0), [])                     # 0.2 s on it: a pass
        bots._PLAYERS[NAF]["pos"] = [5000, 0, 5000]
        self.assertEqual(self.run_for(1.0, t0=105.4), [])
        self.assertEqual(ctf.S["flags"][1]["state"], "home")

    def test_enemy_flag_at_home_within_a_metre_and_a_half(self):
        # Dec 12, a player: on the stand about a metre from the pole, never given the flag
        home = list(ctf.S["flags"][1]["pos"])
        bots._PLAYERS[NAF]["pos"] = [home[0] + 110, home[1], home[2] + 60]
        self.assertTrue(self.run_for(0.6))
        self.assertEqual(ctf.S["flags"][1]["state"], "carried")

    def test_dropped_enemy_flag_still_quick(self):
        ctf.S["flags"][1].update(state="dropped", pos=[1000.0, 262.0, 2000.0], carrier=None)
        ctf.S.setdefault("dropped_at", {})[1] = -1e9
        bots._PLAYERS[NAF]["pos"] = [1007, 241, 2000]
        self.assertTrue(self.run_for(0.6))
        self.assertEqual(ctf.S["flags"][1]["state"], "carried")

    def test_dead_or_off(self):
        home = list(ctf.S["flags"][1]["pos"])
        bots._PLAYERS[NAF].update(pos=home, dead=True)
        self.assertEqual(self.run_for(1.0), [])
        bots._PLAYERS[NAF]["dead"] = False
        with mock.patch.object(login_flow, "match_settings", lambda: {}):
            self.assertEqual(self.run_for(1.0, t0=110.0), [])
        self.assertEqual(ctf.S["flags"][1]["state"], "home")


if __name__ == "__main__":
    unittest.main()
