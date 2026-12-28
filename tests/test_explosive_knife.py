# SPDX-License-Identifier: AGPL-3.0-only
"""The Explosive Knife goes off when its thrower's game says so (99 01 <knife> 1, ~1.2 s after it sticks), in the one
it stuck in or where it stuck, not at the 10 s 8f (Nov 21)."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase  # noqa: E402

THROWER = 0x4B1
KNIFE, FRAG = 254, 220


def throw(weapon: int, fuse: int = 10000) -> int:
    before = set(bots._GRENADES)
    bots.on_throw(b"\x9b\x00" + struct.pack("<IH", THROWER, weapon) + bytes(52) + struct.pack("<I", fuse),
                  lambda m: None, THROWER)
    return max(set(bots._GRENADES) - before)


def state(obj: int, st: int) -> bytes:
    return b"\x99\x01" + struct.pack("<II", obj, st)


class ExplosiveKnife(BotCase):
    def setUp(self):
        super().setUp()
        self.blasts = []
        self.saved_hook = bots._STATE.get("grenade_player_hook")
        self.saved_setting = bots._STATE.get("knife_blast_on_trigger")
        bots._STATE["grenade_player_hook"] = lambda *a, **k: (self.blasts.append(a[3]), [])[1]
        bots._STATE["knife_blast_on_trigger"] = True
        bots._PLAYERS[THROWER] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        self.sent = []

    def tearDown(self):
        bots._STATE["grenade_player_hook"] = self.saved_hook
        bots._STATE["knife_blast_on_trigger"] = self.saved_setting
        super().tearDown()

    def ops(self, op):
        return [m for m in self.sent if m[:1] == bytes([op])]

    def test_goes_off_where_it_stuck_at_the_trigger(self):
        obj = throw(KNIFE)
        bots.note_stuck(obj, (1057.0, 29.0, -2367.0))
        self.assertTrue(bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend))
        blast = self.ops(0x8F)
        self.assertEqual(len(blast), 1)
        self.assertEqual(struct.unpack_from("<3f", blast[0], 5), (1057.0, 29.0, -2367.0))
        self.assertNotIn(obj, bots._GRENADES)
        self.assertEqual(self.blasts, [(1057.0, 29.0, -2367.0)])

    def test_goes_off_in_the_bot_it_stuck_in(self):
        bots._STATE["bots"][0x2155] = {"pos": [500.0, 10.0, 700.0], "hp": 1000, "team": 2, "id": 0x2155}
        obj = throw(KNIFE)
        bots.note_stuck(obj, (450.0, 30.0, 650.0))
        bots.note_stuck_victim(obj, 0x2155)
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)
        self.assertEqual(struct.unpack_from("<3f", self.ops(0x8F)[0], 5), (500.0, 10.0 + bots.STUCK_BLAST_UP_CM, 700.0))

    def test_the_late_8f_is_not_shown_again(self):
        obj = throw(KNIFE)
        bots.note_stuck(obj, (0.0, 0.0, 0.0))
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)
        self.sent.clear()
        late = b"\x8f" + struct.pack("<IBf3h3H", obj, 0, 0.0, 10, 20, 30, 0, 0, 0)
        self.assertTrue(bots.on_explode(late, self.sent.extend))
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.blasts), 1)

    def test_switch_off_is_as_before(self):
        bots._STATE["knife_blast_on_trigger"] = False
        obj = throw(KNIFE)
        bots.note_stuck(obj, (0.0, 0.0, 0.0))
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)
        self.assertEqual(self.ops(0x8F), [])
        self.assertIn(obj, bots._GRENADES)

    def test_frags_unchanged(self):
        obj = throw(FRAG, 2700)
        bots.note_stuck(obj, (0.0, 0.0, 0.0))
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)
        self.assertEqual(self.sent, [])
        self.assertIn(obj, bots._GRENADES)



class KnifeFallback(ExplosiveKnife):
    """(Dec 12: it went off after they respawned when they died throwing it.) Their game never sends the 1 once
    they are dead: the server sets it off KNIFE_FALLBACK_SECONDS after it stuck."""

    def setUp(self):
        super().setUp()
        bots._GRENADES.clear()          # another test's stuck knife would go off here too

    def age(self, obj, seconds):
        bots._GRENADES[obj]["stuck_t"] -= seconds

    def test_a_knife_nobody_set_off_goes_off_by_itself(self):
        obj = throw(KNIFE)
        bots.note_stuck(obj, (100.0, 20.0, 300.0))
        bots.mine_triggers(self.sent.extend)
        self.assertIn(obj, bots._GRENADES)                       # not before its time
        self.age(obj, bots.KNIFE_FALLBACK_SECONDS)
        bots.mine_triggers(self.sent.extend)
        self.assertNotIn(obj, bots._GRENADES)
        self.assertEqual(struct.unpack_from("<3f", self.ops(0x8F)[0], 5), (100.0, 20.0, 300.0))
        self.assertEqual(self.blasts, [(100.0, 20.0, 300.0)])
        self.sent.clear()
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)   # a late 1: nothing again
        self.assertEqual(self.ops(0x8F), [])
        self.assertEqual(len(self.blasts), 1)

    def test_the_throwers_trigger_still_comes_first(self):
        obj = throw(KNIFE)
        bots.note_stuck(obj, (0.0, 0.0, 0.0))
        bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend)
        self.age(obj, 5) if obj in bots._GRENADES else None
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(len(self.blasts), 1)

    def test_the_trigger_before_the_place_is_kept(self):
        """Its game's 1 at 1.8 s, the f5 only at 4.4 s (a line that lost it on the way)."""
        for on, blasts in ((True, 1), (False, 0)):
            bots._GRENADES.clear()
            self.blasts.clear()
            self.sent.clear()
            bots._STATE["knife_trigger_kept"] = on
            self.addCleanup(bots._STATE.pop, "knife_trigger_kept", None)
            obj = throw(KNIFE)
            self.assertTrue(bots.thrown_object_state(state(obj, 1), THROWER, self.sent.extend))
            bots.mine_triggers(self.sent.extend)
            self.assertEqual(self.blasts, [])                    # nobody knows where yet
            bots.note_stuck(obj, (100.0, 20.0, 300.0))
            bots.mine_triggers(self.sent.extend)
            self.assertEqual(self.blasts, [(100.0, 20.0, 300.0)] * blasts)
            self.assertEqual(obj in bots._GRENADES, not on)
        self.age(obj, bots.KNIFE_FALLBACK_SECONDS)               # off: 1.8 s later, as before
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(len(self.blasts), 1)

    def test_a_knife_in_flight_waits(self):
        obj = throw(KNIFE)
        bots._GRENADES[obj]["t"] -= 30
        bots.mine_triggers(self.sent.extend)
        self.assertIn(obj, bots._GRENADES)

    def test_switch_off(self):
        bots._STATE["knife_fallback"] = False
        try:
            obj = throw(KNIFE)
            bots.note_stuck(obj, (0.0, 0.0, 0.0))
            self.age(obj, 10)
            bots.mine_triggers(self.sent.extend)
            self.assertIn(obj, bots._GRENADES)
        finally:
            bots._STATE["knife_fallback"] = True


if __name__ == "__main__":
    unittest.main()
