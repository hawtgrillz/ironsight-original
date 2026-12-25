# SPDX-License-Identifier: AGPL-3.0-only
"""The old life's Crawler going off at the respawn must not kill the player
again (Nov 22, Dam TDM: "I got teleported"): the second
death set a respawn timer that respawned them, alive, 5 s into their new life.
login_flow._respawn_everywhere, "respawn_blast_safe"."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

REPLAY = Path(_REPLAY_17)
CRAWLER = 0x238E


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RespawnBlast(unittest.TestCase):
    def setUp(self):
        bots = login_flow.bots
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        bots._PLAYERS.clear()
        self.addCleanup(bots._PLAYERS.clear)
        renamed = dict(bots._RENAMED)
        self.addCleanup(lambda: (bots._RENAMED.clear(), bots._RENAMED.update(renamed)))
        timers = list(bots._STATE["timers"])
        self.addCleanup(lambda: (bots._STATE["timers"].clear(), bots._STATE["timers"].extend(timers)))
        bots._STATE["finished"] = False
        respawn = bots.RESPAWN
        self.addCleanup(setattr, bots, "RESPAWN", respawn)
        bots.RESPAWN = True                     # deaths set the respawn timer (other tests may have turned it off)
        self.settings = dict(login_flow.match_settings())
        self.settings["crawler_ends_at_respawn"] = True
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: self.settings
        self.events = []
        saved_log = login_flow._log_event
        self.addCleanup(setattr, login_flow, "_log_event", saved_log)
        login_flow._log_event = lambda kind, **kw: self.events.append((kind, kw))
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"respawn-blast-01", 9482)
        login_flow._match_mode[self.a.launch_id] = 1
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        # their Crawler, left out when they died, goes off at the respawn and hits them
        saved_lb = login_flow.drones.left_behind
        self.addCleanup(setattr, login_flow.drones, "left_behind", saved_lb)
        login_flow.drones.left_behind = lambda old: [(old, CRAWLER, 0x2102, [0.0, 0.0, 0.0], [])]
        saved_boom = login_flow._drone_blew_up
        self.addCleanup(setattr, login_flow, "_drone_blew_up", saved_boom)
        self.ignore_protection = False

        def boom(b, broadcast):
            owner = b[0]
            if self.ignore_protection:
                bots._PLAYERS[owner]["dead"] = True
                return
            with bots._STATE["lock"]:
                login_flow.damage_real_player(self.pa, owner, 1, CRAWLER, 1000.0, lambda shown: b"",
                                              score=False, obj=0x2102)
        login_flow._drone_blew_up = boom

    def respawn(self):
        """back(): reset to alive, then the respawn (as login_flow's death timer does)."""
        old = self.pa.entity
        login_flow.bots._PLAYERS[old]["protected_until"] = 0.0      # their spawn protection long over
        login_flow.bots.reset_player(old)
        login_flow._respawn_everywhere(old)
        new = matchstate.MATCH.by_launch(self.a.launch_id).entity
        self.assertNotEqual(new, old)
        return login_flow.bots._PLAYERS[new]

    def test_without_the_trial_the_blast_kills_him_into_the_new_life(self):
        self.settings["respawn_blast_safe"] = False
        p = self.respawn()
        self.assertTrue(p.get("dead"))                      # the bug: dead on the server in their new life
        self.assertIsNotNone(p.get("respawn_now"))          # and a second respawn on its way
        self.assertIn(("respawn_blast_death", {"map": login_flow.current_map(), "trial": False}), self.events)

    def test_trial_the_blast_cant_hurt_him(self):
        self.settings["respawn_blast_safe"] = True
        p = self.respawn()
        self.assertFalse(p.get("dead"))
        self.assertIsNone(p.get("respawn_now"))
        self.assertNotEqual(p.get("protected_until"), float("inf"))
        self.assertEqual([e for e in self.events if e[0] == "respawn_blast_death"], [])

    def test_trial_a_death_that_ignores_protection_doesnt_carry_over(self):
        self.settings["respawn_blast_safe"] = True
        self.ignore_protection = True
        p = self.respawn()
        self.assertFalse(p.get("dead"))
        self.assertIsNone(p.get("respawn_now"))
        self.assertIn(("respawn_blast_death", {"map": login_flow.current_map(), "trial": True}), self.events)


if __name__ == "__main__":
    unittest.main()
