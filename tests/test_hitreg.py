# SPDX-License-Identifier: AGPL-3.0-only
"""Hit registration counts (Nov 1): every gun hit a player's game
reports gets one outcome, and the counts go out with the player's net line."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf, matchstate  # noqa: E402

bots = lf.bots


def hit(target, attacker, weapon=5):
    return b"\x90" + struct.pack("<IIH", target, attacker, weapon) + bytes(60)


class HitOutcome(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(bots._PLAYERS.clear)
        saved_bots = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved_bots)))
        self.addCleanup(bots._STATE.__setitem__, "finished", bots._STATE.get("finished", False))
        self.addCleanup(bots._STATE.__setitem__, "ffa", bots._STATE.get("ffa", False))
        bots._STATE["finished"] = False
        bots._STATE["ffa"] = False
        lf._HITREG.clear()
        self.me = matchstate.Player(b"m" * 16, 1, "m", 0x701, 0, None)
        self.mate = matchstate.Player(b"t" * 16, 2, "t", 0x702, 0, None)
        self.foe = matchstate.Player(b"f" * 16, 3, "f", 0x703, 0, None)
        self.me.team, self.mate.team, self.foe.team = 1, 1, 0
        for p in (self.me, self.mate, self.foe):
            matchstate.MATCH.players[p.launch_id] = p
            bots.reset_player(p.entity)
        bots._STATE["bots"][0x7F1] = {"hp": 100.0}

    def outcome(self, target):
        return lf._hit_outcome(self.me, hit(target, self.me.entity))

    def test_outcomes(self):
        self.assertEqual(self.outcome(0x703), "damage")
        self.assertEqual(self.outcome(0x702), "friendly")
        self.assertEqual(self.outcome(0x701), "self")
        self.assertEqual(self.outcome(0x7F1), "damage")
        self.assertEqual(self.outcome(0x7AA), "no_target")       # a respawned target's old id
        bots._PLAYERS[0x703]["dead"] = True
        self.assertEqual(self.outcome(0x703), "target_dead")
        bots._PLAYERS[0x703].update(dead=False, protected_until=time.monotonic() + 3)
        self.assertEqual(self.outcome(0x703), "protected")
        bots._STATE["bots"][0x7F1]["hp"] = 0
        self.assertEqual(self.outcome(0x7F1), "target_dead")
        bots._STATE["ffa"] = True
        self.assertEqual(self.outcome(0x702), "damage")          # Free For All: no teams
        bots._STATE["finished"] = True
        self.assertEqual(self.outcome(0x703), "match_over")

    def test_counts_per_player(self):
        lf._hitreg_note(self.me.launch_id, "damage")
        lf._hitreg_note(self.me.launch_id, "damage")
        lf._hitreg_note(self.me.launch_id, "target_dead")
        lf._hitreg_note(self.foe.launch_id, "shooter_dead")
        self.assertEqual(lf._HITREG[self.me.launch_id], {"ok": 2, "dead": 1})
        self.assertEqual(lf._HITREG[self.foe.launch_id], {"sd": 1})

    def test_melee_counted_apart(self):
        """Nov 16 (Haruyama: a knife lunge on a real player did nothing):
        knife hits are counted too, with an "m" in front."""
        lf._hitreg_note(self.me.launch_id, "damage", prefix="m")
        lf._hitreg_note(self.me.launch_id, "short", prefix="m")
        lf._hitreg_note(self.me.launch_id, "damage")
        self.assertEqual(lf._HITREG[self.me.launch_id], {"mok": 1, "mshort": 1, "ok": 1})
