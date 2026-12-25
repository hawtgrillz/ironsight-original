# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's fire always ends where the players' games can end its sound (LADDER_LET_GO): before a ladder, at its death, and
when it turns to another enemy."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

LADDER = {"nodes": [[0, 0, 0], [50, 0, 0], [80, 400, 0], [400, 400, 0]],
          "edges": [[1], [0, 2], [1, 3], [2]]}
ENT = 0x2BC0
STOP = b"\xf0" + struct.pack("<IBI", ENT, 0, 0)


class LetGoFirst(unittest.TestCase):
    KEYS = ("finished", "live_at", "paused", "sight3d", "danger_hook", "ladders", "ladder_cols", "ladder_snap",
            "bot_trigger_stops", "bots")

    def setUp(self):
        self.nav = dict(bots._NAV)
        self.saved = {k: bots._STATE.get(k) for k in self.KEYS}
        self.extras = dict(bots.EXTRAS)
        bots.EXTRAS["trigger"] = True
        bots.set_nav(LADDER)
        bots._STATE.update(finished=False, live_at=0.0, paused=False, sight3d=None, danger_hook=None, ladders=True,
                           ladder_snap=True, bot_trigger_stops=True, ladder_cols=[[80, 0, 20, 380, 50]])

    def tearDown(self):
        bots._NAV.clear()
        bots._NAV.update(self.nav)
        bots._STATE.update(self.saved)
        bots.EXTRAS.clear()
        bots.EXTRAS.update(self.extras)

    def bot(self, **more):
        return dict({"pos": [50.0, 0.0, 0.0], "path": [2, 3], "last": 0.0, "yaw": 0, "moving": True, "hp": 100.0}, **more)

    def test_a_firing_bot_waits_at_the_foot(self):
        b = self.bot(trigger=True)
        bots._advance(b, 0.5)
        self.assertFalse(b.get("climb"))
        self.assertEqual(b["pos"][1], 0.0)
        self.assertEqual(b["ladder_hold"], 0.5)

    def test_it_climbs_once_its_gun_is_quiet(self):
        b = self.bot(trigger=False, let_go_at=0.45)
        bots._advance(b, 0.5)
        self.assertFalse(b.get("climb"))
        bots._advance(b, 0.45 + bots.LADDER_LET_GO + 0.01)
        self.assertTrue(b["climb"])

    def test_a_quiet_bot_climbs_at_once(self):
        b = self.bot()
        bots._advance(b, 0.5)
        self.assertTrue(b["climb"])

    def test_on_the_ladder_nothing_holds_it(self):
        b = self.bot()
        bots._advance(b, 0.5)
        b["let_go_at"] = 0.9
        bots._advance(b, 1.0)
        self.assertGreater(b["pos"][1], 0.0)

    def test_off_as_before(self):
        bots._STATE["bot_trigger_stops"] = False
        b = self.bot(trigger=True)
        bots._advance(b, 0.5)
        self.assertTrue(b["climb"])

    def test_the_stop_says_when(self):
        b, out = self.bot(trigger=True), []
        bots._trigger(ENT, b, False, 7.0, out)
        self.assertEqual(out, [STOP])
        self.assertEqual(b["let_go_at"], 7.0)

    def dead(self):
        b = self.bot(trigger=True, hp=0.0, record=b"", dead_since=time.monotonic())
        bots._STATE["bots"] = {ENT: b}
        sent = []
        bots.combat_tick(sent.extend, sent.extend, lambda e: [])
        return b, [bytes(m) for m in sent]

    def test_killed_while_firing_it_is_stopped_once(self):
        b, sent = self.dead()
        self.assertEqual(sent.count(STOP), 1)
        self.assertFalse(b["trigger"])

    def test_killed_off_as_before(self):
        bots._STATE["bot_trigger_stops"] = False
        b, sent = self.dead()
        self.assertNotIn(STOP, sent)
        self.assertFalse(b["trigger"])

    # (Dec 23) a gun changed with the trigger still held
    def test_the_trigger_is_let_go_before_the_other_gun(self):
        b = self.bot(trigger=True)
        out = bots._draw(ENT, b, 1, 50.0, [])
        self.assertEqual(out, [STOP])
        self.assertFalse(b["trigger"])
        later = []
        bots._switch_tick(ENT, b, 50.0 + bots.SWITCH_AFTER_STOP - 0.01, later)
        self.assertEqual(later, [])
        bots._switch_tick(ENT, b, 50.0 + bots.SWITCH_AFTER_STOP + 0.01, later)
        self.assertEqual([m[0] for m in later], [0x85, 0xF3])
        self.assertEqual((later[0][5], later[1][5]), (1, bots.SUB_SWITCH[0]))
        bots._switch_tick(ENT, b, 52.0, later)
        self.assertEqual([m[5] for m in later[2:]], [0x13, 0x14, bots.SUB_IDLE])
        self.assertNotIn("switch_subs", b)

    def test_a_quiet_gun_is_changed_at_once(self):
        out = bots._draw(ENT, self.bot(trigger=False), 1, 50.0, [])
        self.assertEqual([m[0] for m in out], [0x85, 0xF3])

    def test_killed_before_the_draw_nothing_is_drawn(self):
        b = self.bot(trigger=True, hp=0.0, record=b"", dead_since=time.monotonic())
        bots._draw(ENT, b, 1, time.monotonic(), [])
        bots._STATE["bots"] = {ENT: b}
        bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
        self.assertNotIn("switch_subs", b)


if __name__ == "__main__":
    unittest.main()
