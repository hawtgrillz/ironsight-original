# SPDX-License-Identifier: AGPL-3.0-only
"""A bot's throw takes its hands (Dec 23). The steps and times of every character's throw in the recordings (bots.THROW_STEPS), and nothing
fired between the switch and the gun up again. match_settings "bot_throw_hands" (off unless set)."""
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

BOT, PLAYER = 0x6001, 0x7001


def ammo(ent, slot=0):
    return b"\x9c" + struct.pack("<IQHHH", ent, 0, {0: 1, 1: 101, 2: bots.BOT_GRENADE}[slot], 1, 0)


def name(m):
    return {0xF3: lambda: "%02x" % m[5], 0x85: lambda: "85 %d %x" % struct.unpack_from("<BI", m, 5),
            0x9C: lambda: "9c %d" % struct.unpack_from("<H", m, 13), 0xF1: lambda: "shot", 0xF0: lambda: "f0 %d" % m[5],
            0x9B: lambda: "thrown"}.get(m[0], lambda: "")()


class ThrowHands(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("bot_throw_hands", "bot_grenades", "grenade_mode", "npc_grenades", "timers", "room_bans", "ammo_hook",
                  "audit_log_hook", "knife"):
            old = bots._STATE.get(k)
            self.addCleanup(bots._STATE.__setitem__, k, old)
        bots._STATE.update(bot_throw_hands=True, bot_grenades=True, grenade_mode=True, npc_grenades=True, timers=[], room_bans=0,
                           ammo_hook=ammo, audit_log_hook=None, knife=False)
        self.bot = make_bot(BOT, 0, (0, 0, 0))
        self.bot.update(hold_slot=0, trigger=True)
        bots._STATE["bots"] = {BOT: self.bot}
        bots._PLAYERS.clear()
        bots._PLAYERS[PLAYER] = {"pos": [1200.0, 0.0, 0.0], "team": 1, "hp": 100.0}
        self.t0 = self.now = time.monotonic()
        self.sent = []
        for p in (mock.patch.dict(bots.EXTRAS, {"ammo": True, "trigger": True}),
                  mock.patch.object(bots.time, "monotonic", lambda: self.now),
                  mock.patch.object(bots, "is_live", lambda: True),
                  mock.patch.object(bots, "on_throw", lambda t, cast, sender=None: self.note([t])),
                  mock.patch.object(bots, "line_of_sight", lambda *a, **k: True),
                  mock.patch.object(bots, "_targets", lambda *a: ("player", PLAYER, list(bots._PLAYERS[PLAYER]["pos"])))):
            p.start()
            self.addCleanup(p.stop)

    def note(self, msgs):
        self.sent += [(round(self.now - self.t0, 2), name(bytes(m)), bytes(m)) for m in msgs if name(bytes(m))]

    def throw(self):
        with mock.patch("random.random", return_value=0.0):
            self.assertTrue(bots._bot_grenade(BOT, self.bot, PLAYER, [1200.0, 0.0, 0.0], 1200.0, self.now, self.note))
        self.t0 = self.now

    def run_for(self, seconds, step=0.05):
        end = self.now + seconds
        while self.now < end - 1e-6:
            bots.combat_tick(self.note, self.note, lambda e: [])
            bots.run_timers()
            self.now += step

    def what(self):
        return [w for _t, w, _m in self.sent]

    def at(self, w, n=0):
        return [t for t, x, _m in self.sent if x == w][n]

    def test_the_steps_and_times_of_a_players_throw(self):
        self.throw()
        self.run_for(1.65)
        self.assertEqual(self.what(), ["f0 0", "9c 220", "85 2 416", "12", "13", "16", "17", "thrown", "9c 1", "85 0 414", "13", "14"])
        for w, n, t in (("85 2 416", 0, 0.0), ("16", 0, 0.193), ("17", 0, 0.616), ("thrown", 0, 0.683), ("85 0 414", 0, 1.03)):
            self.assertAlmostEqual(self.at(w, n), t, delta=0.06, msg=w)

    def test_ten_ticks_a_second_keep_the_order_and_times(self):
        self.throw()
        self.run_for(1.65, 0.1)
        self.assertAlmostEqual(self.at("17"), 0.6, delta=0.01)
        self.assertAlmostEqual(self.at("thrown"), 0.7, delta=0.01)
        self.assertAlmostEqual(self.at("85 0 414"), 1.0, delta=0.01)

    def test_no_shot_until_its_gun_is_up(self):
        self.throw()
        self.run_for(4.0)
        self.assertIn("shot", self.what())
        self.assertGreaterEqual(self.at("shot"), 1.6)
        self.assertLessEqual(self.at("48"), self.at("shot"))
        self.assertEqual(self.what().count("thrown"), 1)

    def test_it_does_not_aim_down_its_sights_meanwhile(self):
        self.bot.update(target=PLAYER, shot_t=self.now)
        self.assertEqual(bots.aim_state(self.bot, self.now), bots.AIM_STATE_BYTE)
        self.throw()
        self.assertEqual(bots.aim_state(self.bot, self.now), bots.STATE_BYTE)

    def test_dead_before_the_grenade_is_out(self):
        self.throw()
        self.run_for(0.4)
        self.bot["hp"] = 0
        self.run_for(1.5)
        self.assertNotIn("thrown", self.what())
        self.assertNotIn("throwing", self.bot)

    def test_shocked_or_knocked_down_before_it_is_out(self):
        for how in ({"stunned_until": self.now + 9.0}, {"knocked": 1}):
            self.sent, self.bot["trigger"] = [], False
            self.bot.update(stunned_until=0.0, knocked=None, grenade_ready=0.0, grenades_thrown=0)
            self.throw()
            self.run_for(0.4)
            self.bot.update(how)
            self.run_for(1.0)
            self.assertNotIn("thrown", self.what())
            self.assertIn("85 0 414", self.what())             # its gun in its hands again
            self.assertEqual(self.bot["grenades_thrown"], 0)   # and the grenade still its own

    def test_the_bomb_or_a_ladder_keeps_its_hands(self):
        self.throw()
        self.run_for(0.4)
        self.bot["climb"] = True
        self.run_for(0.2)
        self.assertNotIn("85 0 414", self.what())              # (combat_tick's ladder_off draws it at the top)
        self.assertNotIn("throwing", self.bot)

    def test_the_match_ends_with_a_grenade_in_its_hand(self):
        self.throw()
        self.run_for(0.4)
        self.note(bots.stand_down())
        bots.run_timers()
        self.assertNotIn("thrown", self.what())
        self.assertEqual(self.what()[-3:], ["85 0 414", "13", "14"])

    def test_back_to_the_sidearm_it_held(self):
        self.bot["hold_slot"] = 1
        self.throw()
        self.run_for(1.65)
        self.assertIn("85 1 414", self.what())

    def test_not_with_its_hands_at_something_else(self):
        for k, v in (("reload_done", self.now + 1), ("switch_subs", [(self.now, 0x13)]), ("knife", {"t": 1}), ("acting", True)):
            self.bot[k] = v
            with mock.patch("random.random", return_value=0.0):
                self.assertFalse(bots._bot_grenade(BOT, self.bot, PLAYER, [1200.0, 0.0, 0.0], 1200.0, self.now, self.note), k)
            self.bot.pop(k)

    def test_it_leaves_towards_where_the_enemy_is_by_then(self):
        self.throw()
        self.run_for(0.4)
        bots._PLAYERS[PLAYER]["pos"] = [0.0, 0.0, 1200.0]
        self.run_for(0.5)
        ux, _uy, uz = struct.unpack_from("<3f", [m for _t, w, m in self.sent if w == "thrown"][0], 32)
        self.assertGreater(uz, 0.5)
        self.assertLess(abs(ux), 0.01)

    def test_a_mission_npc_too(self):
        bots._STATE.update(bot_grenades=False, grenade_mode=False)
        self.bot.update(npc="mis_rifle", throws=220)
        self.throw()
        self.run_for(1.65)
        self.assertLess(self.at("85 2 416"), self.at("thrown"))

    def test_a_slot_without_the_grenade_shows_no_other_item(self):
        bots._STATE["ammo_hook"] = lambda e, s=0: None if s == 2 else ammo(e, s)
        self.throw()
        self.run_for(4.0)
        self.assertNotIn("85 2 416", self.what())
        self.assertAlmostEqual(self.at("thrown"), 0.683, delta=0.06)
        self.assertGreaterEqual(self.at("shot"), 1.6)          # its hands are busy all the same

    def test_off_as_before(self):
        bots._STATE["bot_throw_hands"] = False
        self.throw()
        self.run_for(0.6)
        self.assertEqual(self.at("thrown"), 0.0)
        self.assertFalse([w for w in self.what() if w.startswith(("85", "9c")) or w in ("12", "13", "16", "17")])
        self.assertNotIn("throwing", self.bot)

    def test_the_setting(self):
        for value, on in ((True, True), (None, False), (False, False), ("yes", False)):
            with mock.patch.dict(bots._STATE):
                bots.set_extras({} if value is None else {"bot_throw_hands": value})
                self.assertIs(bots._STATE["bot_throw_hands"], on)


if __name__ == "__main__":
    unittest.main()
