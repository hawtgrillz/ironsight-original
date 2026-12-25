# SPDX-License-Identifier: AGPL-3.0-only
"""A death in the Secure Point zone leaves it at once, ahead of the kill
message (Nov 12, Broadcast on one server: 'Contesting' until the dead enemy
bot's body had gone; official: cancel_conflict_dom and leave_user_dom with
or before the KillPlayer, start_dom / intercept_dom at the next update)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import login_flow  # noqa: E402
from test_scp import Capture  # noqa: E402

scp = login_flow.scp
bots = login_flow.bots


class DeathLeave(Capture):
    def contest(self):
        self.run_until(20.5)
        site = scp.S["site"]
        c = scp.zone_centre(site)
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "pos": [c[0], c[1] - 100, c[2]]}
        bots._PIDS[0x401] = 77
        self.run_until(1.0)                                           # EDEN takes it
        bot = {"team": 0, "hp": 100.0, "pos": [c[0] + 50, c[1] - 100, c[2]]}
        bots._STATE["bots"] = {0x2001: bot}
        bots._PIDS[0x2001] = 0x2001
        out = self.run_until(0.5)
        self.assertIn(f"conflict_dom_{site}", self.names(out))
        return site, bot

    def test_the_dead_bot_leaves_before_its_kill(self):
        site, bot = self.contest()
        bot["hp"] = 0.0
        out = scp.leave_now(0x2001)
        self.assertEqual(self.names(out), [f"cancel_conflict_dom_{site}", f"leave_user_dom_{site}"])
        self.assertNotIn(0x2001, scp.S["inside"])
        nxt = self.names(self.run_until(0.5))                         # the next update
        self.assertEqual(nxt[:2], [f"start_dom_{site}", f"intercept_dom_{site}"])
        self.assertNotIn(f"leave_user_dom_{site}", nxt)               # not twice

    def test_through_the_kill_messages(self):
        site, bot = self.contest()
        saved = dict(login_flow.bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        bot["hp"] = 0.0
        msgs = bots.kill_msgs(0x2001, 0x401, 1)
        names = self.names(msgs[:2])
        self.assertEqual(names, [f"cancel_conflict_dom_{site}", f"leave_user_dom_{site}"])
        self.assertTrue(any(m[0] == 0xAE for m in msgs[2:]))

    def test_someone_outside_or_no_zone(self):
        self.run_until(20.5)
        self.assertEqual(scp.leave_now(0x2001), [])                 # never in it
        scp.reset()
        self.assertEqual(scp.leave_now(0x2001), [])


if __name__ == "__main__":
    unittest.main()
