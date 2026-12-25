# SPDX-License-Identifier: AGPL-3.0-only
"""Returning one's own flag undisturbed (Dec 16: a report when returning their own
flag after a bot carrier died). Their team's bots kept coming onto the flag they stood on (the team objective and the
"touch" role); and a bot's dropped flag had its last resting CE at 1.5 s, when their bar was half full.
"ctf_bots_keep_off" and "ctf_flag_settle_official"."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, ctf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
import test_ctf_roles as tcr  # noqa: E402  (its CTF harness, borrowed: not its tests)

ME = 0x501


class KeepOff(unittest.TestCase):
    setUp = tcr.Base.setUp
    bot = tcr.Base.bot

    def settings(self, **kw):
        s = {"ctf_bot_roles": True, **kw}
        p = mock.patch.object(lf, "match_settings", lambda: dict(s))
        p.start()
        self.addCleanup(p.stop)

    def drop_own(self, at=(1000.0, 0.0, 1000.0)):
        ctf.S["flags"][0].update(state="dropped", carrier=None, pos=list(at), obj=300)
        return list(at)

    def me_on(self, pos, team=0):
        bots._PLAYERS[ME] = {"team": team, "pos": [pos[0] + 30.0, pos[1], pos[2]], "dead": False}

    def test_no_bot_is_sent_onto_a_flag_a_player_returns(self):
        self.settings()
        flag = self.drop_own()
        near = self.bot(200, 0, (flag[0] + 120, flag[1], flag[2]))
        self.bot(201, 0, (flag[0] + 2000, flag[1], flag[2]))
        ctf._bot_objectives()
        self.assertEqual(ctf.S["roles"].get(200), "touch")              # nobody on it yet: the nearest goes
        self.assertEqual(bots._STATE["objectives"][0]["pos"], flag)
        self.me_on(flag)
        near["path"] = [1, 2, 3]
        ctf._bot_objectives()
        self.assertNotEqual(ctf.S["roles"].get(200), "touch")
        self.assertNotIn("focus", near)
        self.assertNotEqual(bots._STATE["objectives"][0]["pos"], flag)  # the team's next job: the enemy's flag
        self.assertEqual(bots._STATE["objectives"][0]["pos"], ctf._home(1))
        self.assertEqual(near["path"], [])                              # its route onto the flag dropped
        far = bots._STATE["bots"][201]
        self.assertEqual(far["path"], [1, 2])                           # one far away keeps going
        near["path"] = [7]
        ctf._bot_objectives()
        self.assertEqual(near["path"], [7])                             # once per touch, not every tick
        del bots._PLAYERS[ME]                                           # they stepped off (or returned it)
        ctf._bot_objectives()
        self.assertEqual(bots._STATE["objectives"][0]["pos"], flag)     # back to it

    def test_an_enemy_player_on_it_doesnt_count(self):
        self.settings()
        flag = self.drop_own()
        self.bot(200, 0, (flag[0] + 120, flag[1], flag[2]))
        self.me_on(flag, team=1)
        ctf._bot_objectives()
        self.assertEqual(bots._STATE["objectives"][0]["pos"], flag)
        self.assertEqual(ctf.S["roles"].get(200), "touch")

    def test_switched_off_as_before(self):
        self.settings(ctf_bots_keep_off=False)
        flag = self.drop_own()
        self.bot(200, 0, (flag[0] + 120, flag[1], flag[2]))
        self.me_on(flag)
        ctf._bot_objectives()
        self.assertEqual(bots._STATE["objectives"][0]["pos"], flag)
        self.assertEqual(ctf.S["roles"].get(200), "touch")


class Settle(unittest.TestCase):
    def setUp(self):
        self.saved = (bots._STATE.get("drop_broadcast"), list(bots._STATE.get("timers", [])), bots._STATE.get("sight3d"))
        bots._STATE["drop_broadcast"] = lambda msgs: None
        bots._STATE["timers"] = []
        bots._STATE["sight3d"] = None
        saved_bots = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved_bots)))
        bots._STATE["bots"][0x2001] = {"team": 1, "hp": 0, "pos": [0.0, 0.0, 0.0], "yaw": 0}

    def tearDown(self):
        bots._STATE["drop_broadcast"], bots._STATE["timers"], bots._STATE["sight3d"] = self.saved

    def delays(self, settings):
        bots._STATE["timers"] = []
        with mock.patch.object(lf, "match_settings", lambda: settings):
            now = time.monotonic()
            ctf._bot_drop_settles({"obj": 5, "state": "dropped", "pos": [0.0, 0.0, 0.0]}, 0x2001)
        return [t - now for t, _fn in bots._STATE["timers"]]

    def close(self, got, want):
        self.assertEqual(len(got), len(want))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, delta=0.05)

    def test_done_by_the_official_six_tenths(self):
        self.close(self.delays({}), ctf.FLAG_SETTLE_DELAYS)
        self.assertLessEqual(max(ctf.FLAG_SETTLE_DELAYS), 0.6)

    def test_switched_off_as_before(self):
        self.close(self.delays({"ctf_flag_settle_official": False}), bots.DROP_SETTLE)


if __name__ == "__main__":
    unittest.main()
