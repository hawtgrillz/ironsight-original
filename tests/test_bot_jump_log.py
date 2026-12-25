# SPDX-License-Identifier: AGPL-3.0-only
"""bot_jump (Nov 21, Broadcast: bots shown at their spawn and then
somewhere else): a line when a bot's first state after a respawn is far from
its spawn, or one tick moves it far; at most JUMP_LOGGED a match."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class JumpLog(unittest.TestCase):
    def setUp(self):
        self.saved = dict(bots._STATE["bots"])
        self.saved_state = {k: bots._STATE.get(k) for k in ("jump_log_hook", "jump_logs")}
        bots._STATE["bots"].clear()
        self.lines = []
        bots._STATE["jump_log_hook"] = lambda **kw: self.lines.append(kw)
        bots._STATE["jump_logs"] = 0
        rec = bytes([0x02]) + bytes(26)
        bots._STATE["bots"][0x2A3B] = {"record": rec, "hp": 0, "pos": [5000.0, 5.0, 5000.0], "yaw": 0,
                                       "dead_since": time.monotonic() - 6.0, "path": [], "block": None,
                                       "spawn": [100, 5, 200], "last": time.monotonic(), "target": None}
        self.addCleanup(self.restore)

    def restore(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved)
        bots._STATE.update(self.saved_state)

    def revive(self):
        bot = bots._STATE["bots"][0x2A3B]
        bot["hp"] = 100.0
        bot["pos"] = list(bot["spawn"])
        bot["revived"] = (time.monotonic(), list(bot["spawn"]))
        return bot

    def test_a_respawn_where_it_was_sent_logs_nothing(self):
        self.revive()
        bots.state_inner(1, b"\x00" * 4)
        self.assertEqual(self.lines, [])
        self.assertNotIn("revived", bots._STATE["bots"][0x2A3B])     # checked once

    def test_moved_away_before_its_first_state(self):
        bot = self.revive()
        bot["pos"] = [2600.0, 5.0, 200.0]           # something moved it after the respawn
        bots.state_inner(1, b"\x00" * 4)
        self.assertEqual(len(self.lines), 1)
        line = self.lines[0]
        self.assertEqual(line["why"], "respawn")
        self.assertEqual(line["spawn"], [100, 5, 200])
        self.assertEqual(line["pos"], [2600, 5, 200])
        self.assertIn("dead_since", line["flags"])

    def test_the_revive_marks_its_spawn(self):
        bot = bots._STATE["bots"][0x2A3B]
        bot["block"] = b"\x00" * 64
        try:
            bots.revive_bot(0x2A3B, lambda msgs: None)
        except Exception:
            pass                                   # (the messages need a real block; the mark comes first)
        revived = [b for b in bots._STATE["bots"].values() if b is bot]
        self.assertTrue(revived and "revived" in bot)
        self.assertEqual(bot["revived"][1], [100, 5, 200])

    def test_a_new_life_starts_its_leg_at_the_spawn(self):
        """(Nov 28) the old life's leg height let the first step climb onto a roof over the spawn."""
        bot = bots._STATE["bots"][0x2A3B]
        bot["block"] = b"\x00" * 64
        bot.update(seg_y=400.0, elev={"to": 1, "way": "up", "t0": 0.0}, fall_t=1.0, step_t=1.0)
        saved = bots._STATE.get("revive_fresh_leg")
        self.addCleanup(lambda: bots._STATE.__setitem__("revive_fresh_leg", saved) if saved is not None
                        else bots._STATE.pop("revive_fresh_leg", None))
        bots._STATE["revive_fresh_leg"] = True
        try:
            bots.revive_bot(0x2A3B, lambda msgs: None)
        except Exception:
            pass                                   # (the messages need a real block; the reset comes first)
        self.assertEqual(bot["seg_y"], 5.0)
        for key in ("elev", "fall_t", "step_t"):
            self.assertNotIn(key, bot)

    def test_fresh_leg_off_is_as_before(self):
        bot = bots._STATE["bots"][0x2A3B]
        bot["block"] = b"\x00" * 64
        bot.update(seg_y=400.0, fall_t=1.0)
        saved = bots._STATE.get("revive_fresh_leg")
        self.addCleanup(lambda: bots._STATE.__setitem__("revive_fresh_leg", saved) if saved is not None
                        else bots._STATE.pop("revive_fresh_leg", None))
        bots._STATE["revive_fresh_leg"] = False
        try:
            bots.revive_bot(0x2A3B, lambda msgs: None)
        except Exception:
            pass
        self.assertEqual(bot["seg_y"], 400.0)
        self.assertEqual(bot["fall_t"], 1.0)

    def test_at_most_a_few_a_match(self):
        for _ in range(bots.JUMP_LOGGED + 5):
            bot = self.revive()
            bot["pos"] = [9000.0, 5.0, 200.0]
            bots.state_inner(1, b"\x00" * 4)
        self.assertEqual(len(self.lines), bots.JUMP_LOGGED)


if __name__ == "__main__":
    unittest.main()
