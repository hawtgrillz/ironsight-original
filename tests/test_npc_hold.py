# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 11: ghost bombers. A Takeover NPC is held out of the fight until its
AddPlayer has gone out (bots.npc_announced), and a bomber goes off no sooner than BOMBER_ARM_S after that: one that
blew up before the games had it was made afterwards and stayed, frozen, for ever."""
import time
import unittest

from sightline_dev import bots


class NpcHold(unittest.TestCase):
    def setUp(self):
        self.saved_bots = dict(bots._STATE["bots"])
        self.saved_arm = bots._STATE.get("bomber_arm_s")
        self.addCleanup(self.restore)

    def restore(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved_bots)
        if self.saved_arm is None:
            bots._STATE.pop("bomber_arm_s", None)
        else:
            bots._STATE["bomber_arm_s"] = self.saved_arm

    def test_announced_arms_the_bomber_later(self):
        now = time.monotonic()
        bots._STATE["bomber_arm_s"] = 1.0
        bots._STATE["bots"][900001] = {"unannounced": now, "protected_until": now + 10, "bomber": True}
        bots._STATE["bots"][900002] = {"unannounced": now, "protected_until": now + 10}
        bots._STATE["bots"][900003] = {"protected_until": 0.0}            # never held: untouched
        bots.npc_announced([900001, 900002, 900003, 123456789])
        b1, b2, b3 = (bots._STATE["bots"][e] for e in (900001, 900002, 900003))
        self.assertNotIn("unannounced", b1)
        self.assertNotIn("unannounced", b2)
        self.assertLessEqual(b1["protected_until"], time.monotonic())
        self.assertGreater(b1["armed_at"], time.monotonic() + 0.5)
        self.assertNotIn("armed_at", b2)
        self.assertNotIn("armed_at", b3)
        self.assertEqual(b3["protected_until"], 0.0)

    def test_not_armed_no_blast(self):
        bot = {"pos": [0.0, 0.0, 0.0], "hp": 100.0, "bomber": True, "team": 3,
               "armed_at": time.monotonic() + 5.0}
        tcp, shots = [], []
        bots._bomber_go(900010, bot, "player", 1, [50.0, 0.0, 0.0], time.monotonic(), tcp, shots, lambda m: None)
        self.assertEqual(bot["hp"], 100.0)
        self.assertEqual(tcp, [])
        self.assertEqual(shots, [])


if __name__ == "__main__":
    unittest.main()
