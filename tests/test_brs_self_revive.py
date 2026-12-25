# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale Solo (45): knocked down, up again with a syringe (Dec 18).

gamemode_brm.lua: enable_revive, teammatch false, syringe_self_revive "true". The game lets a knocked character in 45
switch to the Syringe alone (FUN_1400cba70) and uses it as any syringe (UseThrowWeapon 9b 01 <slot> <u16 235>); the
server stands them up with ChangeHP kind 5. Match setting "brs_self_revive" (off unless set).
"""

from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots
A, B, ENEMY = 0x2701, 0x2702, 0x2703
BOT1 = 0x2711
SYRINGE = b"\x9b\x01\x03" + struct.pack("<H", 235) + bytes(12)


class SelfRevive(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        self.a = matchstate.Player(b"A" * 16, 41, "a", A, 0)
        self.b = matchstate.Player(b"B" * 16, 42, "b", B, 1)
        self.e = matchstate.Player(b"E" * 16, 43, "e", ENEMY, 2)
        for p, team in ((self.a, 1), (self.b, 1), (self.e, 2)):
            p.team = team
            matchstate.MATCH.players[p.launch_id] = p
            login_flow._match_mode[p.launch_id] = login_flow.BR_MODE
            bots._PLAYERS[p.entity] = {"hp": 100.0, "max_hp": 100.0, "team": team, "pos": [0.0, 0.0, 0.0]}
        bots._PLAYERS[ENEMY]["pos"] = [-5000.0, 0.0, 0.0]
        self.saved_bots = dict(bots._STATE.get("bots", {}))
        bots._STATE["bots"].clear()
        bots._STATE["finished"] = False
        bots._STATE.pop("knock_tick_at", None)
        self.settings = {"brs_self_revive": True, "knock_down_modes": []}
        self.held = {A: 1, B: 1}                  # syringes in the hand (the ammo tracker)
        self.sent, self.own = [], []
        real = login_flow.match_settings

        def ammo(ent):
            n = self.held.get(ent)
            return None if n is None else {3: [235, 0, min(n, 1), max(n - 1, 0), 1, 2]}

        self.patches = [
            mock.patch.object(login_flow, "match_settings", lambda: dict(real(), **self.settings)),
            mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: self.own.extend(msgs)),
            mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs)),
            mock.patch.object(login_flow, "_ammo_state", ammo),
            mock.patch.object(login_flow, "loadout_block", lambda aid: b""),
            mock.patch.object(login_flow, "SYRINGE_REFILL_SECONDS", 60.0),
            mock.patch.object(login_flow, "_log_event", lambda ev, **kw: None),
            mock.patch.object(bots, "RESPAWN", False),
        ]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        for e in (A, B, ENEMY):
            bots._PLAYERS.pop(e, None)
        for p in (self.a, self.b, self.e):
            login_flow._match_mode.pop(p.launch_id, None)
        matchstate.MATCH.players.clear()
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved_bots)

    def hit(self, victim, damage=150.0):
        with bots._STATE["lock"]:
            return login_flow.damage_real_player(victim, ENEMY, 2, 18, damage, lambda shown: b"\xbf")

    def killed(self, out):
        return any(m[:2] == b"\xae\x00" for m in out)

    def test_a_lethal_hit_knocks_one_with_a_syringe_down(self):
        out = self.hit(self.a)
        self.assertIn(bots.knock_msg(A, ENEMY, 18), out)
        self.assertFalse(self.killed(out))
        self.assertTrue(bots._PLAYERS[A]["knocked"]["solo"])

    def test_no_syringe_dies_unless_always(self):
        self.held[A] = 0
        self.assertTrue(self.killed(self.hit(self.a)))
        self.assertTrue(bots._PLAYERS[A]["dead"])
        self.settings["brs_self_revive"] = "always"
        self.held[B] = 0
        out = self.hit(self.b)
        self.assertFalse(self.killed(out))
        self.assertTrue(bots._PLAYERS[B]["knocked"])

    def test_off_a_lethal_hit_kills(self):
        self.settings = {}
        self.assertTrue(self.killed(self.hit(self.a)))
        self.assertNotIn(login_flow.BR_MODE, login_flow._knock_modes())

    def test_the_syringe_stands_them_up(self):
        self.hit(self.a)
        self.sent.clear()
        self.assertTrue(login_flow.use_syringe(self.a, SYRINGE))
        hp = 100.0 * login_flow.KNOCK_REVIVED_RATE
        self.assertEqual(self.sent, [bots.revived_msg(A, hp)])
        self.assertIsNone(bots._PLAYERS[A]["knocked"])
        self.assertEqual(bots._PLAYERS[A]["hp"], hp)
        self.assertEqual(struct.unpack_from("<IQHHH", self.own[-1], 1)[2:], (235, 0, 0))   # none left
        self.assertEqual(login_flow._knock_modes(), {login_flow.BR_MODE})

    def test_the_syringe_stands_them_up_for_real(self):
        """"revive_stand_up": 8D 01 behind the kind 5, from nobody (no "X revived Y" line)."""
        self.settings["revive_stand_up"] = True
        self.hit(self.a)
        self.sent.clear()
        self.assertTrue(login_flow.use_syringe(self.a, SYRINGE))
        self.assertEqual(self.sent, [bots.revived_msg(A, 30.0), b"\x8d\x01" + struct.pack("<II", 0, A)])
        self.assertIsNone(bots._PLAYERS[A]["knocked"])

    def test_alone_they_bleed_and_no_one_revives(self):
        self.hit(self.a)
        bots._PLAYERS[B]["pos"] = [100.0, 0.0, 50.0]       # another player beside them (team value alike)
        t = time.monotonic()
        login_flow._knock_tick(t)
        login_flow._knock_tick(t + 4.0)
        q = bots._PLAYERS[A]
        self.assertTrue(q["knocked"])                       # no "side all down", no revive by standing
        self.assertLess(q["hp"], login_flow.KNOCK_HP)
        self.assertFalse(q.get("dead"))
        hold = b"\x8d\x02" + struct.pack("<II", self.b.account_id, self.a.account_id)
        with mock.patch.object(login_flow, "_player_of", lambda s: self.b):
            login_flow._revive_hold_msg(object(), hold, 2)
        self.assertNotIn(login_flow.revive_bar(2, B, A), self.sent)
        for s in range(5, 31):
            login_flow._knock_tick(t + s)                   # a tick counts a second at most
        self.assertTrue(q.get("dead"))                      # bled out

    def test_one_syringe_one_use(self):
        # the loot's one syringe: the loadout's count of two made it count twice (a free second one 15.5 s later)
        bots._PLAYERS[A]["hp"] = 40.0
        login_flow.use_syringe(self.a, SYRINGE)
        self.assertEqual(self.sent[-1], b"\xb9" + struct.pack("<IBf", A, 8, 90.0))
        self.assertEqual(struct.unpack_from("<IQHHH", self.own[-1], 1)[3:], (0, 0))

    def test_bots_die_as_before(self):
        bots._STATE["bots"][BOT1] = {"hp": 100.0, "team": 3, "pos": [0.0, 0.0, 0.0]}
        self.assertIsNone(login_flow._bot_knock_hook(BOT1, ENEMY, 18))


if __name__ == "__main__":
    unittest.main()
