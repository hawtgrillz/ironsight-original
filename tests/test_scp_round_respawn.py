# SPDX-License-Identifier: AGPL-3.0-only
"""No respawn between Secure Point rounds (official, 150 recordings: no 8d
from 3b 0c to the next 3b 0b). Ours brought a player who died at a round's
end back by the 5 s timer and again at the next round, and the game showed
them with no weapon (Oct 29)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots
scp = login_flow.scp
ENT = 0x4B1


class BetweenRounds(unittest.TestCase):
    def setUp(self):
        self.saved = dict(scp.S)
        self.calls = []
        # (Dec 11) respawns also wait while a match is decided (login_flow._no_respawn_now): an earlier test may
        # leave bots._STATE "finished" set
        self.addCleanup(bots._STATE.__setitem__, "finished", bots._STATE.get("finished"))
        bots._STATE["finished"] = False
        bots._PLAYERS[ENT] = {"dead": True, "team": 1}

    def tearDown(self):
        scp.S.clear()
        scp.S.update(self.saved)
        bots._PLAYERS.pop(ENT, None)

    def respawn(self):
        once = bots.arm_respawn(ENT, lambda: self.calls.append(1))
        once()

    def test_held_while_a_round_is_over(self):
        scp.S.update(phase="ended", round=2)
        saved_active = scp.active
        scp.active = lambda: True
        try:
            self.respawn()
            self.assertEqual(self.calls, [])
            scp.S["phase"] = "live"
            self.respawn()
            self.assertEqual(self.calls, [1])
        finally:
            scp.active = saved_active

    def test_not_again_after_the_round_brought_them_back(self):
        # Nov 13, a player (Titan Secure Point): died near a round's
        # end, the next round revived them (a new entity), then the pending
        # death timer revived them again: their game and the server ended up
        # with different entities
        saved_active = scp.active
        scp.active = lambda: False
        try:
            once = bots.arm_respawn(ENT, lambda: self.calls.append(1))
            bots.reset_player(ENT)                  # the round start
            once()
            self.assertEqual(self.calls, [])
            self.assertNotIn("respawn_now", bots._PLAYERS[ENT])
            self.assertFalse(bots.request_respawn(ENT))
            bots._PLAYERS[ENT]["dead"] = True        # a later death respawns as usual
            self.respawn()
            self.assertEqual(self.calls, [1])
        finally:
            scp.active = saved_active

    def test_other_modes_unchanged(self):
        saved_active = scp.active
        scp.active = lambda: False
        try:
            scp.S["phase"] = "ended"
            self.respawn()
            self.assertEqual(self.calls, [1])
        finally:
            scp.active = saved_active


if __name__ == "__main__":
    unittest.main()
