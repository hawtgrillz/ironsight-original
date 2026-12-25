# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player (the test server): a report. Who counts in a Secure Point zone (scp._occupants, and Front Line's and Demolition's): every death
route leaves at once, and two windows where a dead player still counted are closed:
  - a player brought back (bots.reset_player) kept the spot where they died until the respawn's position or their
    game's next state (bots.zone_holder, "pos_stale");
  - a death on the bots' thread while a zone update ran was written back into the zone (scp._still_alive)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import login_flow  # noqa: E402
import test_scp  # noqa: E402

from sightline_dev import dem, frn  # noqa: E402
scp, bots = login_flow.scp, login_flow.bots


class Corpses(unittest.TestCase):
    """(test_scp.Capture's match set-up, without its tests)"""
    run_until = test_scp.Capture.run_until
    names = test_scp.Capture.names
    tearDown = test_scp.Capture.tearDown

    def setUp(self):
        # test_scp.Capture's set-up clears and fills the bots' shared tables and leaves them so; put back
        # what was there, so a later file (test_batch16's scores for player id 77) doesn't see this file's kills
        saved = (dict(bots._PLAYERS), dict(bots._PIDS), dict(bots._STATS),
                 {k: bots._STATE.get(k) for k in ("bots", "live_at", "objective")})

        def restore():
            players, pids, stats, state = saved
            for d, s in ((bots._PLAYERS, players), (bots._PIDS, pids), (bots._STATS, stats)):
                d.clear()
                d.update(s)
            for k, v in state.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore)
        test_scp.Capture.setUp(self)
        self.respawn = bots.RESPAWN
        bots.RESPAWN = False                    # no respawn timers left behind by the kills here
        self.addCleanup(setattr, bots, "RESPAWN", self.respawn)
        finished = bots._STATE.get("finished")
        bots._STATE["finished"] = False         # (another test's match end left behind)
        self.addCleanup(bots._STATE.__setitem__, "finished", finished)
        self.run_until(20.5)
        self.site = scp.S["site"]
        c = self.c = scp.zone_centre(self.site)
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "hp": 100.0, "pos": [c[0], c[1] - 100, c[2]]}
        bots._PIDS[0x401] = 77
        self.run_until(2.0)                     # EDEN (the player) capturing
        self.assertEqual(scp.S["zone"]["user_data"], 1)

    def zone(self):
        return {k: scp.S["zone"].get(k) for k in ("state", "user_data", "conflict")}

    def enemy_in(self):
        bots._STATE["bots"] = {0x2001: {"team": 0, "hp": 100.0, "pos": [self.c[0] + 50, self.c[1] - 100, self.c[2]]}}
        bots._PIDS[0x2001] = 0x2001

    def assert_enemy_takes_it(self):
        self.enemy_in()
        score = scp.S["zone"]["score"]
        out = self.names(self.run_until(2.0))
        self.assertIn(f"start_dom_{self.site}", out)
        self.assertNotIn(f"conflict_dom_{self.site}", out)
        self.assertEqual(self.zone()["user_data"], 0)
        self.assertGreater(scp.S["zone"]["score"], score)      # NAF's way
        self.assertEqual(set(scp.S["inside"]), {0x2001})

    def test_die_command(self):
        """!die (bots.debug_kill_player): out at once, the enemy can take it."""
        msgs = []
        bots.debug_kill_player(0x401, msgs.extend, lambda e: [])
        self.assertEqual(self.names(msgs)[:2], [f"cancel_dom_{self.site}", f"leave_user_dom_{self.site}"])
        self.assertNotIn(0x401, scp.S["inside"])
        self.assert_enemy_takes_it()

    def test_killed_through_the_kill_messages(self):
        """A bot's or a player's kill (bots.kill_msgs after the dead flag), a fall's, a hazard's: the same path."""
        bots._PLAYERS[0x401].update(hp=0.0, dead=True)
        msgs = bots.kill_msgs(0x401, 0x401, 0xFFFF)
        self.assertIn(f"leave_user_dom_{self.site}", self.names(msgs))
        self.assert_enemy_takes_it()

    def test_a_dead_player_never_counts_even_if_the_flag_is_late(self):
        """HP 0 alone (the flag not yet set) already leaves the zone."""
        bots._PLAYERS[0x401]["hp"] = 0.0
        self.assertNotIn(0x401, scp._occupants())

    def test_brought_back_on_the_corpse_spot(self):
        """Back to life before the respawn's position (or with no respawn at all): not counted on the corpse."""
        bots._PLAYERS[0x401].update(hp=0.0, dead=True)
        scp.leave_now(0x401)
        bots.reset_player(0x401)                   # alive again, the position still where they died
        self.assertTrue(bots._PLAYERS[0x401]["pos_stale"])
        self.assertNotIn(0x401, scp._occupants())
        self.assert_enemy_takes_it()

    def test_a_reported_state_counts_again(self):
        bots.reset_player(0x401)
        bots.note_player(0x401, [self.c[0], self.c[1] - 100, self.c[2]])     # their game says they stand there
        self.assertIn(0x401, scp._occupants())

    def test_a_death_during_the_update(self):
        """The kill lands between the update's count and its write: not written back."""
        real = scp._occupants

        def counted_then_killed():
            out = real()
            bots._PLAYERS[0x401].update(hp=0.0, dead=True)       # the bots' thread kills them now
            scp._occupants = real
            scp.leave_now(0x401)
            return out
        scp.S["last_update"] = self.t
        self.t += 0.5
        scp._occupants = counted_then_killed
        try:
            scp._update_zone(self.t)
        finally:
            scp._occupants = real
        self.assertNotIn(0x401, scp.S["inside"])

    def test_bots_dying_in_the_zone(self):
        self.enemy_in()
        self.run_until(1.0)
        self.assertTrue(scp.S["zone"]["conflict"])
        bots._STATE["bots"][0x2001]["hp"] = 0.0
        out = scp.leave_now(0x2001)
        self.assertEqual(self.names(out), [f"cancel_conflict_dom_{self.site}", f"leave_user_dom_{self.site}"])
        nxt = self.names(self.run_until(0.5))
        self.assertEqual(nxt[:2], [f"start_dom_{self.site}", f"intercept_dom_{self.site}"])


class SharedByFrontLineAndDemolition(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(self.saved)))
        bots._PLAYERS.clear()
        saved_bots = bots._STATE.get("bots")
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        bots._STATE["bots"] = {}

    def test_the_same_rule(self):
        bots._PLAYERS[0x501] = {"team": 1, "dead": False, "hp": 100.0, "pos": [0, 0, 0], "pos_stale": True}
        bots._PLAYERS[0x502] = {"team": 1, "dead": False, "hp": 0.0, "pos": [0, 0, 0]}
        bots._PLAYERS[0x503] = {"team": 1, "dead": False, "hp": 100.0, "pos": [0, 0, 0]}
        inside = lambda site, pos: True       # noqa: E731
        orig_f, orig_s = frn._inside, scp._inside
        frn._inside = scp._inside = inside
        try:
            self.assertEqual(set(frn._occupants("a")), {0x503})
            self.assertEqual(set(dem.scp_occupants("a")), {0x503})
        finally:
            frn._inside, scp._inside = orig_f, orig_s


if __name__ == "__main__":
    unittest.main()
