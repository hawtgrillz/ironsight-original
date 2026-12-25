# SPDX-License-Identifier: AGPL-3.0-only
"""The bots' movement and shooting rounds hold the bots' lock one bot at a
time (bots._lock_one_bot_at_a_time; Dec 16, the server's hits on bots waited
60-370 ms behind a whole round)."""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import bots  # noqa: E402


class LockPerBot(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._STATE["bots"]), bots._STATE.get("lock_per_bot"), bots._advance)
        self.addCleanup(self.restore)
        bots._STATE["bots"].clear()
        for ent in (901, 902, 903):
            bots._STATE["bots"][ent] = {"record": b"\x00" * 40, "hp": 100, "pos": [0.0, 0.0, 0.0], "yaw": 0,
                                        "target": None}

    def restore(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved[0])
        bots._STATE["lock_per_bot"] = self.saved[1]
        bots._advance = self.saved[2]

    def _gap_seen(self, per_bot: bool) -> bool:
        """Does another thread get the lock between two bots' turns?"""
        bots._STATE["lock_per_bot"] = per_bot
        got = []
        lock = bots._STATE["lock"]

        def other():            # as bots.on_hit waits for it
            me = threading.get_ident()
            bots.HIT_WAITERS.add(me)
            lock.acquire()
            bots.HIT_WAITERS.discard(me)
            got.append(time.monotonic())
            lock.release()

        state = {"n": 0}

        def slow_advance(bot, now):
            state["n"] += 1
            if state["n"] == 1:
                t = threading.Thread(target=other)
                t.start()
                state["t"] = t
            time.sleep(0.05)

        bots._advance = slow_advance
        t0 = time.monotonic()
        bots.state_inner(0, b"\x00\x00\x00\x00")
        t_end = time.monotonic()
        state["t"].join(2)
        self.assertEqual(state["n"], 3)
        return bool(got) and got[0] < t_end - 0.02 and got[0] > t0

    def test_others_get_in_between_bots(self):
        self.assertTrue(self._gap_seen(True))

    def test_switch_off_holds_the_whole_round(self):
        self.assertFalse(self._gap_seen(False))

    def test_a_bot_removed_mid_round_is_skipped(self):
        bots._STATE["lock_per_bot"] = True
        seen = []

        def adv(bot, now):
            seen.append(id(bot))
            bots._STATE["bots"].pop(903, None)
        bots._advance = adv
        try:
            bots.state_inner(0, b"\x00\x00\x00\x00")
        except Exception:
            pass
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
