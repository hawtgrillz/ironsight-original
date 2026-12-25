# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's snowball is thrown with the arm, as a player's grenade that is already in hand (Dec 23): f3 16, 17, the 9b, then the
next one (85); no trigger (f0), no S_FIRE (f3 03), no bullet (f1). match_settings "bot_snowball_throw" (off unless set)."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow  # noqa: E402,F401  (login_flow sets bots' hooks at import)
from test_bot_ai import BotCase, make_bot  # noqa: E402

BOT, PLAYER = 0x2301, 0x4B1


def name(m):
    return {0xF3: lambda: "%02x" % m[5], 0x85: lambda: "85 %d" % m[5], 0xF0: lambda: "f0 %d" % m[5], 0xF1: lambda: "f1",
            0x9B: lambda: "ball"}.get(m[0], lambda: "")()


class SnowballThrow(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("bot_snowball_throw", "weapon_profile", "timers", "knife"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE.update(bot_snowball_throw=True, weapon_profile="snowball", timers=[], knife=False)
        self.bot = make_bot(BOT, 0, (0, 0, 0), yaw=0)
        self.bot.pop("gun", None)
        self.bot["hold_slot"] = 2
        bots._STATE["bots"] = {BOT: self.bot}
        self.now = self.t0 = time.monotonic()
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, 900], "team": 1, "t": self.now, "hp": 1e6}
        self.sent, self.seen = [], True
        for p in (mock.patch.dict(bots.EXTRAS, {"trigger": True}), mock.patch.object(bots.time, "monotonic", lambda: self.now),
                  mock.patch.object(bots, "is_live", lambda: True),
                  mock.patch.object(bots, "_targets", lambda *a: ("player", PLAYER, [0, 0, 900]) if self.seen else None)):
            p.start()
            self.addCleanup(p.stop)

    def note(self, msgs):
        self.sent += [(round(self.now - self.t0, 2), name(bytes(m)), bytes(m)) for m in msgs if name(bytes(m))]

    def run_for(self, seconds, step=0.05):
        end = self.now + seconds
        while self.now < end - 1e-6:
            bots.combat_tick(self.note, self.note, lambda e: [])
            bots.run_timers()
            self.now += step

    def what(self):
        return [w for _t, w, _m in self.sent]

    def at(self, w):
        return [t for t, x, _m in self.sent if x == w]

    def test_arm_back_arm_forward_ball_next_one(self):
        for step in (0.02, 0.05, 0.1):
            self.sent = []
            self.bot.pop("snow", None)
            self.bot["next_shot"] = 0.0
            self.run_for(9.0, step)
            self.assertFalse({"f1", "f0 1", "03"} & set(self.what()), step)
            seq = [w for w in self.what() if w in ("16", "17", "ball", "85 2")]
            self.assertGreaterEqual(seq.count("ball"), 4)
            self.assertEqual(seq[:8], ["16", "17", "ball", "85 2"] * 2, step)
            back, fwd, ball, nxt = (self.at(w) for w in ("16", "17", "ball", "85 2"))
            self.assertAlmostEqual(ball[0] - back[0], 0.51, delta=0.06)
            self.assertGreater(ball[0], fwd[0])
            self.assertAlmostEqual(nxt[0] - ball[0], 0.35, delta=0.06)
            self.assertGreaterEqual(min(b - a for a, b in zip(ball, ball[1:])), 1.05)      # no quicker than a player's hands
            self.assertGreaterEqual(min(b - a for a, b in zip(nxt, back[1:])), 0.19)

    def test_idle_only_when_no_new_throw_starts(self):
        self.run_for(1.2)
        while "ball" not in self.what():
            self.run_for(0.1)
        self.seen = False
        self.run_for(2.0)                                       # (a second one may be on its way already)
        self.assertEqual(self.what()[-1], "48")

    def test_an_enemy_gone_as_the_arm_comes_forward(self):
        while "17" not in self.what():
            self.run_for(0.05)
        self.seen = False
        self.run_for(0.3)
        self.assertEqual(self.what().count("ball"), 1)         # thrown at where they were
        self.assertEqual(struct.unpack_from("<I", [m for _t, w, m in self.sent if w == "ball"][0], 64)[0], BOT)

    def test_dead_before_it_leaves(self):
        while "16" not in self.what():
            self.run_for(0.05)
        self.bot["hp"] = 0
        self.run_for(1.0)
        self.assertNotIn("ball", self.what())
        self.assertNotIn("snow", self.bot)

    def test_shocked_or_the_match_over_before_it_leaves(self):
        while "16" not in self.what():
            self.run_for(0.05)
        self.bot["stunned_until"] = self.now + 5.0
        self.run_for(0.8)                                       # past its idle (48), 0.64 s after the arm came down
        self.assertNotIn("ball", self.what())
        self.assertIn("85 2", self.what())                     # its arm down again
        self.bot.update(stunned_until=0.0, next_shot=0.0)
        self.sent = []
        while "16" not in self.what() and self.now < self.t0 + 9:
            self.run_for(0.05)                                  # (it may take a moment to see its enemy again)
        self.note(bots.stand_down())
        self.assertEqual(self.what(), ["16", "85 2", "13", "14"])

    def test_nobody_aims_a_snowball(self):
        self.run_for(1.0)
        self.assertEqual(bots.aim_state(dict(self.bot, target=PLAYER, next_shot=self.now), self.now), bots.STATE_BYTE)

    def test_off_as_before(self):
        bots._STATE["bot_snowball_throw"] = False
        self.run_for(4.0)
        self.assertIn("f1", self.what())
        self.assertIn("ball", self.what())
        self.assertFalse({"16", "17"} & set(self.what()))

    def test_a_gun_is_fired_as_before(self):
        bots._STATE["weapon_profile"] = "rifle"
        self.run_for(4.0)
        self.assertIn("f1", self.what())
        self.assertFalse({"16", "17"} & set(self.what()))

    def test_the_setting(self):
        for value, on in ((True, True), (None, False), ("yes", False)):
            with mock.patch.dict(bots._STATE):
                bots.set_extras({} if value is None else {"bot_snowball_throw": value})
                self.assertIs(bots._STATE["bot_snowball_throw"], on)


if __name__ == "__main__":
    unittest.main()
