# SPDX-License-Identifier: AGPL-3.0-only
"""Knocked down in Team Battle Royale (Nov 16, the owner's pick, a player).

KillPlayer kind 1 (bots.knock_msg) knocks the victim down on every screen,
ChangeHP kind 5 (bots.revived_msg) brings them back up (found in the game's
code: 0x14030f3b0 -> the groggy state 0x1400de600; 0x140313a10 kind 5). The
server keeps the rest ("knock_down_modes"): knocked HP that drains, a
teammate beside them for 3 s revives with 30% HP, a side all down dies.
"""

from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bot_ai import BotCase, make_bot  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401  (its loop takes out who sent no traffic)

bots = login_flow.bots
A, B, ENEMY = 0x2501, 0x2502, 0x2503
BOT1, BOT2 = 0x2601, 0x2602


class KnockDown(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        self.a = matchstate.Player(b"A" * 16, 31, "a", A, 0)
        self.b = matchstate.Player(b"B" * 16, 32, "b", B, 1)
        self.e = matchstate.Player(b"E" * 16, 33, "e", ENEMY, 2)
        for p, team in ((self.a, 1), (self.b, 1), (self.e, 0)):
            p.team = team
            matchstate.MATCH.players[p.launch_id] = p
            login_flow._match_mode[p.launch_id] = 49
            bots._PLAYERS[p.entity] = {"hp": 100.0, "max_hp": 100.0, "team": team, "pos": [0.0, 0.0, 0.0]}
        bots._PLAYERS[B]["pos"] = [5000.0, 0.0, 0.0]            # far off
        bots._PLAYERS[ENEMY]["pos"] = [-5000.0, 0.0, 0.0]
        self.saved_bots = dict(bots._STATE.get("bots", {}))
        bots._STATE["bots"].clear()
        bots._STATE["finished"] = False
        bots._STATE.pop("knock_tick_at", None)
        self.settings = {"knock_down_modes": [49]}
        self.sent = []
        real = login_flow.match_settings
        self.patches = [
            mock.patch.object(login_flow, "match_settings", lambda: dict(real(), **self.settings)),
            mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: None),
            mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs)),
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
            return login_flow.damage_real_player(victim, ENEMY, 0, 18, damage, lambda shown: b"\xbf")

    def test_a_lethal_hit_knocks_down(self):
        out = self.hit(self.a)
        self.assertIn(bots.knock_msg(A, ENEMY, 18), out)
        self.assertIn(bots.change_hp(A, login_flow.KNOCK_HP), out)
        self.assertFalse(any(m[:2] == b"\xae\x00" for m in out))
        q = bots._PLAYERS[A]
        self.assertFalse(q.get("dead"))
        self.assertTrue(q.get("knocked"))
        self.assertEqual(bots.knock_msg(A, ENEMY, 18)[:2], b"\xae\x01")
        self.assertEqual(struct.unpack_from("<IIHI", bots.knock_msg(A, ENEMY, 18), 2), (A, ENEMY, 18, 0))

    def test_hits_on_the_knocked_finish_them_after_the_safe_time(self):
        self.hit(self.a)
        self.assertEqual(self.hit(self.a), [])                         # groggy_no_damage_time
        bots._PLAYERS[A]["protected_until"] = 0.0
        out = self.hit(self.a)
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))       # the kill
        self.assertTrue(bots._PLAYERS[A]["dead"])

    def test_hardcore_safe_time_is_its_own(self):
        """gamemode_sndh.lua groggy_no_damage_time 700; Team Battle Royale's 500."""
        import time as _t
        for p in (self.a, self.b, self.e):
            login_flow._match_mode[p.launch_id] = 60
        self.settings = {"knock_down_modes": [60]}
        t0 = _t.monotonic()
        self.hit(self.a)
        self.assertTrue(bots._PLAYERS[A].get("knocked"))
        self.assertAlmostEqual(bots._PLAYERS[A]["protected_until"] - t0, 0.7, delta=0.1)
        for p in (self.a, self.b, self.e):
            login_flow._match_mode[p.launch_id] = 49
        self.assertEqual(login_flow._knock_safe_s(), login_flow.KNOCK_SAFE_S)

    def test_a_teammate_beside_them_revives(self):
        self.hit(self.a)
        bots._PLAYERS[B]["pos"] = [100.0, 0.0, 50.0]
        t = time.monotonic()
        login_flow._knock_tick(t)
        login_flow._knock_tick(t + 1.0)
        self.assertTrue(bots._PLAYERS[A]["knocked"])
        login_flow._knock_tick(t + 3.2)
        self.assertIn(bots.revived_msg(A, 30.0), self.sent)
        self.assertFalse(bots._PLAYERS[A].get("knocked"))
        self.assertAlmostEqual(bots._PLAYERS[A]["hp"], 30.0)
        self.assertEqual(struct.unpack_from("<IBf", bots.revived_msg(A, 30.0), 1), (A, 5, 30.0))

    def test_bleeding_out(self):
        self.hit(self.a)
        t = time.monotonic()
        for i in range(40):
            login_flow._knock_tick(t + i)
            if bots._PLAYERS[A].get("dead"):
                break
        self.assertTrue(bots._PLAYERS[A]["dead"])
        self.assertTrue(any(m[:2] == b"\xae\x00" and struct.unpack_from("<I", m, 2)[0] == ENEMY for m in self.sent))
        self.assertTrue(any(m[:1] == b"\xb9" and struct.unpack_from("<I", m, 1)[0] == A for m in self.sent))

    def cards(self, on):
        """(who gets it, whose hit, weapon) of the Attacks bf sent as a knocked player's side is all down."""
        self.settings["knock_killer_card"] = on
        self.hit(self.a)
        bots._PLAYERS[B]["dead"] = True                           # nobody up any more
        got = []
        with mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: got.extend((p.entity, m) for m in msgs)):
            login_flow._knock_tick(time.monotonic() + 1.0)
        self.assertTrue(bots._PLAYERS[A]["dead"])
        return [(e, struct.unpack_from("<I", m, 14)[0], struct.unpack_from("<H", m, 18)[0]) for e, m in got if m[:1] == b"\xbf"]

    def test_the_killed_by_card_names_the_knocker(self):
        self.assertEqual(self.cards(True), [(A, ENEMY, 18)])      # the last hit their game sees: the knocker's, their gun

    def test_the_card_setting_off(self):
        self.assertEqual(self.cards(False), [])

    def test_the_last_one_standing_dies(self):
        bots._PLAYERS[B]["dead"] = True
        out = self.hit(self.a)
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))
        self.assertTrue(bots._PLAYERS[A]["dead"])

    def test_a_side_all_down_dies(self):
        self.hit(self.a)
        bots._PLAYERS[A]["protected_until"] = 0.0
        self.hit(self.b)                                     # B down too: nobody standing
        login_flow._knock_tick(time.monotonic() + 1.0)
        self.assertTrue(bots._PLAYERS[A]["dead"])
        self.assertTrue(bots._PLAYERS[B]["dead"])

    def test_other_modes_and_setting_off_kill(self):
        self.settings["knock_down_modes"] = []
        out = self.hit(self.a)
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))

    def test_a_reviver_s_messages_are_noted(self):
        self.hit(self.a)
        bots._PLAYERS[B]["pos"] = [100.0, 0.0, 50.0]
        logged = []
        sb, sa = object(), object()
        who = {sb: self.b, sa: self.a}
        with mock.patch.object(login_flow, "_player_of", lambda s: who.get(s)), \
                mock.patch.object(login_flow, "_log_event", lambda ev, **kw: logged.append((ev, kw))):
            bots._STATE.pop("knock_note_ops", None)
            for _ in range(12):
                login_flow._knock_note_client(sb, b"\x8d\x01\x02", "tcp")
            login_flow._knock_note_client(sb, b"\x84" + bytes(20), "udp")       # its states: no
            for _ in range(5):
                login_flow._knock_note_client(sa, b"\x84" + bytes(20), "udp")   # the knocked one's own
        near = [kw for ev, kw in logged if ev == "knock_near_op"]
        own = [kw for ev, kw in logged if ev == "knock_own_state"]
        self.assertEqual(len(near), login_flow.KNOCK_NOTE_PER_OP)
        self.assertEqual((near[0]["op"], near[0]["knocked"], near[0]["hex"]), (0x8D, A, "8d0102"))
        self.assertEqual(len(own), login_flow.KNOCK_NOTE_STATES)

    def test_no_regen_while_knocked(self):
        self.hit(self.a)
        with mock.patch.object(bots, "REGEN", True):
            bots._STATE["regen_at"] = 0.0
            bots._PLAYERS[A]["hp"] = 50.0
            out = bots.regen_tick(time.monotonic() + 100.0)
        self.assertFalse(any(struct.unpack_from("<I", m, 1)[0] == A for m in out))



def bullet(target, attacker, weapon=18):
    return b"\x90" + struct.pack("<IIH", target, attacker, weapon) + bytes(36) + b"\x03\x06" + bytes(18)


class KnockBots(BotCase):
    """Bots knocked down too: a player A (team 1) shoots BOT1 (team 0)."""

    def setUp(self):
        super().setUp()
        matchstate.MATCH.players.clear()
        self.a = matchstate.Player(b"A" * 16, 31, "a", A, 0)
        self.a.team = 1
        matchstate.MATCH.players[self.a.launch_id] = self.a
        login_flow._match_mode[self.a.launch_id] = 49
        bots._PLAYERS[A] = {"hp": 100.0, "max_hp": 100.0, "team": 1, "pos": [0.0, 0.0, 3000.0], "t": time.monotonic()}
        self.b1 = make_bot(BOT1, 0, (0, 0, 0))
        self.b2 = make_bot(BOT2, 0, (0, 0, 2000))
        bots._STATE["bots"] = {BOT1: self.b1, BOT2: self.b2}
        bots._STATE.pop("knock_tick_at", None)
        self.settings = {"knock_down_modes": [49]}
        self.sent = []
        real = login_flow.match_settings
        self.patches = [
            mock.patch.object(login_flow, "match_settings", lambda: dict(real(), **self.settings)),
            mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: None),
            mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs)),
            mock.patch.object(bots, "RESPAWN", False),
        ]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        login_flow._match_mode.pop(self.a.launch_id, None)
        matchstate.MATCH.players.clear()
        super().tearDown()

    def shoot(self, target=BOT1):
        bots._STATE["bots"][target]["hp"] = min(bots._STATE["bots"][target]["hp"], 1.0)
        out = []
        bots.on_hit(bullet(target, A), out.extend, A)
        return out

    def test_a_lethal_hit_knocks_a_bot_down(self):
        out = self.shoot()
        self.assertIn(bots.knock_msg(BOT1, A, 18), out)
        self.assertIn(bots.change_hp(BOT1, login_flow.KNOCK_HP), out)
        self.assertFalse(any(m[:2] == b"\xae\x00" for m in out))
        self.assertTrue(self.b1["knocked"])
        self.assertIsNone(self.b1.get("dead_since"))
        self.assertEqual(self.b1["hp"], login_flow.KNOCK_HP)

    def test_hits_on_a_knocked_bot_finish_it_after_the_safe_time(self):
        self.shoot()
        self.assertFalse(any(m[:2] == b"\xae\x00" for m in self.shoot()))   # still protected
        self.b1["protected_until"] = 0.0
        out = self.shoot()
        kill = next(m for m in out if m[:2] == b"\xae\x00")
        self.assertEqual(struct.unpack_from("<II", kill, 2), (A, BOT1))
        self.assertFalse(self.b1.get("knocked"))
        self.assertIsNotNone(self.b1.get("dead_since"))

    def test_the_last_bot_standing_dies(self):
        self.b2["hp"] = 0.0
        out = self.shoot()
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))
        self.assertFalse(self.b1.get("knocked"))

    def test_a_knocked_bot_bleeds_out_to_the_knocker(self):
        self.shoot()
        t = time.monotonic()
        for i in range(40):
            login_flow._knock_tick(t + i)
            if self.b1["hp"] <= 0:
                break
        kill = next(m for m in self.sent if m[:2] == b"\xae\x00")
        self.assertEqual(struct.unpack_from("<II", kill, 2), (A, BOT1))
        self.assertIsNotNone(self.b1.get("dead_since"))

    def test_a_teammate_bot_comes_and_revives_it(self):
        self.shoot()
        t = time.monotonic()
        login_flow._knock_tick(t)
        self.assertEqual(self.b2.get("rescue"), BOT1)            # on its way
        self.assertTrue(self.b2["path"])
        self.b2["pos"] = [0.0, 0.0, 120.0]                         # arrived
        login_flow._knock_tick(t + 0.5)
        self.assertEqual(self.b2["path"], [])
        self.assertGreater(self.b2["hold_until"], t)
        login_flow._knock_tick(t + 1.5)
        self.assertTrue(self.b1["knocked"])
        login_flow._knock_tick(t + 3.6)
        self.assertIn(bots.revived_msg(BOT1, 30.0), self.sent)
        self.assertFalse(self.b1.get("knocked"))
        self.assertAlmostEqual(self.b1["hp"], 30.0)
        login_flow._knock_tick(t + 4.0)
        self.assertIsNone(self.b2.get("rescue"))
        self.assertIsNone(self.b2.get("focus"))

    def test_a_knocked_bot_holds_still_and_quiet(self):
        self.shoot()
        self.b1["trigger"] = True
        out = []
        with mock.patch.object(bots, "_targets", return_value=("player", A, [0, 0, 3000])), \
                mock.patch.dict(bots.EXTRAS, {"trigger": True}):
            self.b1["next_shot"] = self.b2["next_shot"] = 0.0
            bots.combat_tick(out.extend, out.extend, lambda e: [])
        self.assertFalse(self.b1["trigger"])                  # let go (f0 <bot> 00)
        self.assertIn(b"\xf0" + struct.pack("<IBI", BOT1, 0, 0), out)
        self.assertIsNone(self.b1["target"])
        self.assertEqual(self.b2["target"], A)                # (the one standing fights)
        states = bots.state_inner(1, b"\0\0\0\0")
        ents = [struct.unpack_from("<I", m, 2)[0] for m in states]
        # (Dec 23) it says that it lies there, as a knocked player's game does: with no state it ran on (test_knocked_bot_states)
        lying = states[ents.index(BOT1)]
        self.assertEqual((lying[7], struct.unpack_from("<If", lying, 8)), (0x10, (3, 0.0)))
        self.assertIn(BOT2, ents)
        with mock.patch.object(bots, "REGEN", True):
            bots._STATE["regen_at"] = 0.0
            regen = bots.regen_tick(time.monotonic() + 100.0)
        self.assertFalse(any(struct.unpack_from("<I", m, 1)[0] == BOT1 for m in regen))

    def test_setting_off_kills(self):
        self.settings["knock_down_bots"] = False
        out = self.shoot()
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))
        self.settings["knock_down_bots"] = True
        self.settings["knock_down_modes"] = []
        out = self.shoot(BOT2)
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))


if __name__ == "__main__":
    unittest.main()
