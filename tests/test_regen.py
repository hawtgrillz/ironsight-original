# SPDX-License-Identifier: AGPL-3.0-only
"""Health regeneration: +1.04 HP every 135 ms, 7.1 s after the last hit."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402


class Regen(unittest.TestCase):
    def setUp(self):
        self._players = dict(bots._PLAYERS)
        self._bots = bots._STATE.get("bots")
        bots._PLAYERS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["finished"] = False
        bots._STATE["regen_at"] = 0.0
        bots._PLAYERS[0x501] = {"hp": 40.0, "team": 1, "dead": False}
        bots._PLAYERS[0x502] = {"hp": 10.0, "team": 0, "dead": True}

    def tearDown(self):
        bots._PLAYERS.clear()
        bots._PLAYERS.update(self._players)
        bots._STATE["bots"] = self._bots if self._bots is not None else {}
        bots._LAST_HIT.pop(0x501, None)

    def test_waits_after_a_hit(self):
        bots.note_damage(0x501, 0x777)
        t = bots._LAST_HIT[0x501]
        self.assertEqual(bots.regen_tick(t + 5.0), [])
        out = bots.regen_tick(t + 7.2)
        self.assertEqual(len(out), 1)                      # the dead one doesn't heal
        self.assertEqual(out[0][:5], b"\xb9" + struct.pack("<I", 0x501))
        self.assertAlmostEqual(struct.unpack_from("<f", out[0], 6)[0], 41.04, places=3)
        self.assertEqual(bots.regen_tick(t + 7.25), [])     # not before 135 ms
        self.assertEqual(len(bots.regen_tick(t + 7.4)), 1)

    def test_stops_at_full(self):
        bots._PLAYERS[0x501]["hp"] = 99.5
        bots._LAST_HIT[0x501] = 0.0
        out = bots.regen_tick(1000.0)
        self.assertEqual(struct.unpack_from("<f", out[0], 6)[0], 100.0)
        self.assertEqual(bots.regen_tick(1001.0), [])

    def test_steps_keep_their_pace(self):
        # Nov 30: called every 16 ms (the match loop), a step is due 135 ms after the last was DUE: ~7.4 steps a
        # second, not one every 135 + up to 16 ms
        bots._PLAYERS[0x501]["hp"] = 1.0
        bots._LAST_HIT[0x501] = 0.0
        t, steps = 1000.0, 0
        while t < 1010.0:
            steps += len(bots.regen_tick(t))
            t += 0.016
        self.assertGreaterEqual(steps, 73)          # 10 s / 0.135 = 74
        self.assertLessEqual(steps, 75)

    def test_each_heal_is_logged(self):
        # Nov 30 (the owner): regen_run per heal, to full or cut by a hit
        got = []
        old_hook = bots._STATE.get("regen_log_hook")
        bots._STATE["regen_log_hook"] = lambda **kw: got.append(kw)
        self.addCleanup(lambda: bots._STATE.__setitem__("regen_log_hook", old_hook) if old_hook else
                        bots._STATE.pop("regen_log_hook", None))
        self.addCleanup(bots._REGEN_RUNS.clear)
        bots._PLAYERS[0x501]["hp"] = 90.0
        bots.note_damage(0x501, 0x777)
        t = bots._LAST_HIT[0x501]
        now = t + 7.2
        for _ in range(20):
            bots.regen_tick(now)
            now += 0.14
        self.assertEqual(len(got), 1)
        r = got[0]
        self.assertEqual((r["how"], r["bot"], r["perk"]), ("full", False, False))
        self.assertAlmostEqual(r["delay_s"], 7.2, places=2)
        self.assertEqual(r["steps"], 10)                    # 90 -> 100 at 1.04 a step
        self.assertAlmostEqual(r["gap_ms"], 140.0, places=0)
        self.assertAlmostEqual(r["hp"], 10.0, places=1)
        # a heal cut short by a hit
        bots._PLAYERS[0x501]["hp"] = 50.0
        bots._LAST_HIT[0x501] = now
        now += 7.2
        for _ in range(5):
            bots.regen_tick(now)
            now += 0.14
        bots._LAST_HIT[0x501] = now
        bots.regen_tick(now + 7.2)
        self.assertEqual(got[-1]["how"], "cut")
        self.assertEqual(got[-1]["steps"], 5)


if __name__ == "__main__":
    unittest.main()


class RespawnRequest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        bots._PLAYERS[0x601] = {"hp": 0.0, "team": 1, "dead": True}
        self._timers = list(bots._STATE["timers"])

    def tearDown(self):
        bots._PLAYERS.pop(0x601, None)
        bots._STATE["timers"][:] = self._timers

    def test_runs_once(self):
        fn = bots.arm_respawn(0x601, lambda: self.calls.append(1))
        bots._PLAYERS[0x601]["dead_at"] -= 2.0             # respawn_delay has passed
        self.assertTrue(bots.request_respawn(0x601))
        fn()                                                # the 5 s force timer later
        self.assertEqual(self.calls, [1])
        self.assertFalse(bots.request_respawn(0x601))

    def test_early_request_waits(self):
        bots.arm_respawn(0x601, lambda: self.calls.append(1))
        self.assertTrue(bots.request_respawn(0x601))
        self.assertEqual(self.calls, [])                    # scheduled, not yet
        self.assertTrue(any(t[0] > 0 for t in bots._STATE["timers"]))

    def test_new_death_ignores_old_timer(self):
        old = bots.arm_respawn(0x601, lambda: self.calls.append("old"))
        bots.arm_respawn(0x601, lambda: self.calls.append("new"))
        old()
        self.assertEqual(self.calls, [])

    def test_not_armed_does_nothing(self):
        self.assertFalse(bots.request_respawn(0x601))      # e.g. Search and Destroy
