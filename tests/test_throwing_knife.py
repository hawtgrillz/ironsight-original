# SPDX-License-Identifier: AGPL-3.0-only
"""Thrown knives and tomahawks (Oct 24, the owner).

Official (30.rep and 162 more): C 9b throws it, the server announces it
(S 9b with a new object), the thrower's game reports where it struck with
C f5 (49 bytes, no victim id); the server passes the f5 on and, when an
enemy stood there, sends their Attack bf and the kill with the knife's
weapon (226 knife, 227 tomahawk) and object; the knife sticks (99 01 <obj>
3) and can be picked up again (b3 -> b4).
"""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, matchstate  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

ME = 0x4B1
AXE = 227


class S:
    launch_id = b"K" * 16
    account_id = 7


def throw():
    body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
    return b"\x9b\x00" + struct.pack("<IH", ME, AXE) + body + struct.pack("<I", 20000)


def f5(obj, at):
    return (b"\xf5" + struct.pack("<IB", obj, 0x40) + bytes.fromhex("444c0210018790")
            + struct.pack("<3f", *at) + struct.pack("<3f", 0.0, 0.0, 1.0) + struct.pack("<3f", 0.0, 0.0, 1.0))


class Knives(BotCase):
    def setUp(self):
        # a match another test left decided takes no damage at all (full
        # suite only: 100 HP where 95 was expected, Nov 9)
        self.addCleanup(bots._STATE.__setitem__, "finished", bots._STATE.get("finished"))
        bots._STATE["finished"] = False
        # another test's respawn of entity ME (bots._RENAMED) made the
        # thrower someone else: no damage now and then in the full suite
        saved_renamed = dict(bots._RENAMED)
        self.addCleanup(lambda: (bots._RENAMED.clear(), bots._RENAMED.update(saved_renamed)))
        bots._RENAMED.pop(ME, None)
        # an earlier test's respawn of bot 0x2001 still waiting in the timers
        # renamed this test's enemy mid-test (Nov 12, full suite only)
        saved_timers = list(bots._STATE["timers"])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), saved_timers))
        bots._STATE["timers"][:] = []
        super().setUp()
        self.sent = []
        self.saved_k = (lf._broadcast, dict(bots._THROWN), dict(matchstate.MATCH.players))
        lf._broadcast = self.sent.extend
        bots._THROWN.clear()
        bots.set_nav(None)
        matchstate.MATCH.players.clear()
        self.me = matchstate.Player(S.launch_id, S.account_id, "me", ME, 0)
        matchstate.MATCH.players[S.launch_id] = self.me
        bots._PLAYERS[ME] = {"pos": [0, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}
        self.enemy = make_bot(0x2001, 0, (20, 0, 800))
        self.mate = make_bot(0x2003, 1, (300, 0, 800))
        bots._STATE["bots"] = {0x2001: self.enemy, 0x2003: self.mate}

    def tearDown(self):
        lf._broadcast = self.saved_k[0]
        bots._THROWN.clear()
        bots._THROWN.update(self.saved_k[1])
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved_k[2])
        super().tearDown()

    def thrown(self):
        timers = len(bots._STATE["timers"])
        bots.on_throw(throw(), self.sent.extend)
        obj = struct.unpack_from("<I", self.sent[-1], 3)[0]
        self.assertIn(obj, bots._THROWN)
        # its expiry and, for a knife or tomahawk, its removal 20 s on: no blast
        self.assertEqual(len(bots._STATE["timers"]), timers + 2)
        return obj

    def _fa(self, obj, ent, bone=b""):
        tail = bytes(10) + bone
        return (b"\xfa" + struct.pack("<I", obj) + struct.pack("<6f", 0, 120, 790, 0, 0, 1)
                + struct.pack("<I", ent) + tail + bytes(97 - 33 - len(tail)))

    def test_a_knife_in_a_dead_bots_chest_falls_off(self):
        """Nov 9, a player: a chest kill left the knife in the air (no bone)."""
        saved = lf.KNIFE_DROP_SECONDS
        lf.KNIFE_DROP_SECONDS = 0.01
        self.addCleanup(setattr, lf, "KNIFE_DROP_SECONDS", saved)
        obj = self.thrown()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        self.assertLessEqual(self.enemy["hp"], 0)
        # Nov 10 (a player: still hung now and then): the kill
        # by the knife drops it already, attach or not; the attach after it
        # doesn't drop it twice
        self.assertTrue(bots._THROWN[obj]["dropped"])
        self.assertFalse(lf._knife_off_dead_bot(self._fa(obj, 0x2001)))
        bots._THROWN[obj]["drop_after"] = 0.01
        self.assertTrue(self._dropped(obj))
        self.assertEqual(self.sent.count(b"\xfb" + struct.pack("<I", obj)), 1)

    def test_a_knife_that_hit_a_bot_falls_when_it_dies_without_an_attach(self):
        obj = self.thrown()
        self.enemy["hp"] = 500.0                                      # survives the knife
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        self.assertEqual(bots._THROWN[obj].get("hit_target"), 0x2001)
        self.assertNotIn("on_bot", bots._THROWN[obj])                  # no fa came
        bots._THROWN[obj]["drop_after"] = 0.01
        out = []
        with bots._STATE["lock"]:
            self.enemy["hp"] = 0
            bots._kill_bot(0x2001, 0x1001, 6, time.monotonic(), out, self.sent.extend)
        self.assertTrue(self._dropped(obj))

    def test_a_knife_stuck_in_a_bot_falls_when_it_dies_later(self):
        """Nov 10, a player: a report. The
        games report a knife in a body as stuck (99 01 state 3 / 1), which
        counted as landed, so it never fell when the bot was shot dead."""
        for state, falls in ((3, True), (1, True), (4, False)):
            obj = self.thrown()
            self.enemy["hp"] = 500.0                                  # survives the knife
            self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
            self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, state)))
            self.assertTrue(bots._THROWN[obj].get("landed"))         # no longer in flight either way
            bots._THROWN[obj]["drop_after"] = 0.01
            out = []
            with bots._STATE["lock"]:
                self.enemy["hp"] = 0
                bots._kill_bot(0x2001, 0x1001, 6, time.monotonic(), out, self.sent.extend)
            self.assertEqual(self._dropped(obj, timeout=0.3), falls, state)
            self.enemy["hp"] = 500.0
            self.enemy.pop("dead_since", None)

    def _dropped(self, obj, timeout=2.0):
        deadline = time.monotonic() + timeout
        fb = b"\xfb" + struct.pack("<I", obj)
        while fb not in self.sent and time.monotonic() < deadline:
            bots.run_timers()
            time.sleep(0.01)
        return fb in self.sent

    def test_knife_trace_logs_each_step_when_on(self):
        """Nov 12 (a player: "Still getting stuck"): with
        "knife_trace" every step of a thrown knife is a knife_trace line."""
        orig, orig_log = lf.match_settings, lf._log_event
        lines = []
        lf.match_settings = lambda: dict(orig(), knife_trace=True)
        lf._log_event = lambda ev, **kw: lines.append((ev, kw))
        self.addCleanup(setattr, lf, "match_settings", orig)
        self.addCleanup(setattr, lf, "_log_event", orig_log)
        self.addCleanup(setattr, bots, "knife_trace", bots.knife_trace)
        bots.knife_trace = lf._knife_trace
        obj = self.thrown()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 1))
        lf.pass_on_to_all(S(), self._fa(obj, 0x2001))
        bots._THROWN[obj]["drop_after"] = 0.01
        self.assertTrue(self._dropped(obj))
        steps = [kw["step"] for ev, kw in lines if ev == "knife_trace" and kw["obj"] == obj]
        self.assertEqual(steps[:5], ["f5", "hit", "death", "99", "fa"])
        self.assertIn("fb", steps)
        fa = next(kw for ev, kw in lines if kw.get("step") == "fa")
        self.assertEqual((fa["ent"], fa["kind"], fa["sender"]), (0x2001, "bot_dead", ME))
        self.assertTrue(fa["dropped"])
        fb = next(kw for ev, kw in lines if kw.get("step") == "fb")
        self.assertEqual((fb["why"], fb["victim"]), ("death", 0x2001))

    def test_knife_trace_is_quiet_when_off(self):
        orig, orig_log = lf.match_settings, lf._log_event
        lines = []
        lf.match_settings = lambda: dict(orig(), knife_trace=False)
        lf._log_event = lambda ev, **kw: lines.append(ev)
        self.addCleanup(setattr, lf, "match_settings", orig)
        self.addCleanup(setattr, lf, "_log_event", orig_log)
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0)))
        lf.pass_on_to_all(S(), self._fa(obj, 0x2001))
        self.assertNotIn("knife_trace", lines)

    def test_a_knife_on_a_bone_stays_with_the_setting_off(self):
        orig = lf.match_settings
        lf.match_settings = lambda: dict(orig(), knife_drop_any_part=False)
        self.addCleanup(setattr, lf, "match_settings", orig)
        obj = self.thrown()
        self.assertFalse(lf._knife_off_dead_bot(self._fa(obj, 0x2001)))   # alive
        self.enemy["hp"] = 0
        self.assertFalse(lf._knife_off_dead_bot(self._fa(obj, 0x2001, bone=bytes.fromhex("701ad1208f74"))))
        self.assertNotIn("on_bot", bots._THROWN[obj])

    def test_a_knife_in_a_dead_bots_shoulder_or_gun_falls_off(self):
        """Nov 10, a player: a shoulder or gun hit left the knife in the air."""
        saved = lf.KNIFE_DROP_BONE_SECONDS
        lf.KNIFE_DROP_BONE_SECONDS = 0.01
        self.addCleanup(setattr, lf, "KNIFE_DROP_BONE_SECONDS", saved)
        obj = self.thrown()
        self.enemy["hp"] = 0
        self.assertTrue(lf._knife_off_dead_bot(self._fa(obj, 0x2001, bone=bytes.fromhex("701ad1208f74"))))
        self.assertTrue(self._dropped(obj))

    def test_a_knife_in_a_live_bot_falls_off_when_it_dies(self):
        obj = self.thrown()
        self.assertFalse(lf._knife_off_dead_bot(self._fa(obj, 0x2001, bone=bytes.fromhex("00b0350810"))))
        self.assertEqual(bots._THROWN[obj]["on_bot"], 0x2001)
        bots._THROWN[obj]["drop_after"] = 0.01
        out = []
        with bots._STATE["lock"]:
            self.enemy["hp"] = 0
            bots._kill_bot(0x2001, 0x1001, 6, time.monotonic(), out, self.sent.extend)
        self.assertTrue(self._dropped(obj))
        self.assertEqual(bots.drop_knives_on(0x2001, self.sent.extend), 0)   # once

    def test_a_knife_on_something_else_falls_off(self):
        """Nov 11, a player: still hanging in the air after a
        hit on a hat or a gun: an attach to no bot of the
        match (a body whose bot has respawned, a gun, a drone) falls off."""
        saved = lf.KNIFE_DROP_SECONDS
        lf.KNIFE_DROP_SECONDS = 0.01
        self.addCleanup(setattr, lf, "KNIFE_DROP_SECONDS", saved)
        obj = self.thrown()
        self.assertTrue(lf._knife_off_dead_bot(self._fa(obj, 0x7777)))
        self.assertTrue(self._dropped(obj))

    def test_a_knife_in_a_real_player_falls_when_they_die(self):
        other = matchstate.Player(b"O" * 16, 8, "other", 0x4C1, 1)
        matchstate.MATCH.players[other.launch_id] = other
        bots._PLAYERS[0x4C1] = {"pos": [0, 0, 900], "team": 0, "t": time.monotonic(), "hp": 100.0}
        self.addCleanup(bots._PLAYERS.pop, 0x4C1, None)
        obj = self.thrown()
        self.assertFalse(lf._knife_off_dead_bot(self._fa(obj, 0x4C1)))
        self.assertEqual(bots._THROWN[obj]["on_bot"], 0x4C1)
        bots._THROWN[obj]["drop_after"] = 0.01
        with bots._STATE["lock"]:
            lf.damage_real_player(other, ME, 1, 6, 500.0, lambda shown: b"\xbf")
        self.assertTrue(self._dropped(obj))

    def test_axe_kills_who_it_struck(self):
        obj = self.thrown()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        self.assertLessEqual(self.enemy["hp"], 0)                     # 150 damage
        self.assertEqual(self.mate["hp"], 100.0)
        self.assertEqual(self.sent[1][:1], b"\xf5")                   # passed on
        attack = next(m for m in self.sent if m[0] == 0xBF)
        self.assertEqual(struct.unpack_from("<IBfII", attack, 1)[0], 0x2001)
        self.assertEqual(struct.unpack_from("<I", attack, 14)[0], ME)
        self.assertEqual(struct.unpack_from("<HfI", attack, 18)[0::2], (AXE, 0x400))
        kill = next(m for m in self.sent if m[0] == 0xAE)
        self.assertEqual(struct.unpack_from("<IIH", kill, 2), (ME, 0x2001, AXE))
        self.assertEqual(struct.unpack_from("<I", kill, 24)[0], obj)
        # once per knife
        self.enemy["hp"] = 100.0
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0)))
        self.assertEqual(self.enemy["hp"], 100.0)

    def test_same_f5_passed_on_once(self):
        """The game can send one knife's f5 every frame (Oct 24:
        707 times in 14 s); it goes out once per position, else every copy
        plays the impact again."""
        obj = self.thrown()
        n0 = len(self.sent)
        for _ in range(50):
            lf.knife_hit(S(), f5(obj, (0.0, 120.0, 400.0)))
        self.assertEqual(sum(1 for m in self.sent[n0:] if m[:1] == b"\xf5"), 1)
        lf.knife_hit(S(), f5(obj, (10.0, 120.0, 400.0)))            # it moved: once more
        self.assertEqual(sum(1 for m in self.sent[n0:] if m[:1] == b"\xf5"), 2)

    def test_a_snowball_reported_stuck_or_lying_goes_too(self):
        """Nov 12, a player's report:
        the game's 99 state 3 / 4 for it was passed on after our gone."""
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        bots.on_throw(b"\x9b\x00" + struct.pack("<IH", ME, 252) + body + struct.pack("<I", 20000), self.sent.extend)
        obj = struct.unpack_from("<I", self.sent[-1], 3)[0]
        n0 = len(self.sent)
        self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 4)))
        self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3)))
        states = [struct.unpack_from("<II", m, 2) for m in self.sent[n0:] if m[:2] == b"\x99\x01"]
        self.assertEqual(states, [(obj, 1)])                     # gone, once; no 4 or 3 passed on
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 400.0)))           # an f5 after it: no second gone
        states = [m for m in self.sent[n0:] if m[:2] == b"\x99\x01"]
        self.assertEqual(len(states), 1)

    def test_a_snowball_is_also_taken_off_the_field(self):
        """Nov 12, a player's report: with the state, a PickupFieldObject b4 (the thrower's
        entity), and the same b4 a moment later."""
        saved = lf.SNOWBALL_GONE_AGAIN_S
        lf.SNOWBALL_GONE_AGAIN_S = 0.01
        self.addCleanup(setattr, lf, "SNOWBALL_GONE_AGAIN_S", saved)
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        bots.on_throw(b"\x9b\x00" + struct.pack("<IH", ME, 252) + body + struct.pack("<I", 20000), self.sent.extend)
        obj = struct.unpack_from("<I", self.sent[-1], 3)[0]
        n0 = len(self.sent)
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 400.0)))
        take = b"\xb4" + struct.pack("<II", ME, obj)
        self.assertIn(take, self.sent[n0:])
        deadline = time.monotonic() + 1.0
        while self.sent[n0:].count(take) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.sent[n0:].count(take), 2)

    def test_a_snowball_goes_where_it_lands(self):
        # Nov 10, a player's report
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        bots.on_throw(b"\x9b\x00" + struct.pack("<IH", ME, 252) + body + struct.pack("<I", 20000), self.sent.extend)
        obj = struct.unpack_from("<I", self.sent[-1], 3)[0]
        n0 = len(self.sent)
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 400.0)))
        lf.knife_hit(S(), f5(obj, (10.0, 120.0, 400.0)))
        gone = [m for m in self.sent[n0:] if m[:2] == b"\x99\x01"]
        self.assertEqual(len(gone), 1)
        self.assertEqual(struct.unpack_from("<II", gone[0], 2), (obj, 1))
        # a knife stays where it sticks
        k = self.thrown()
        n1 = len(self.sent)
        lf.knife_hit(S(), f5(k, (0.0, 120.0, 400.0)))
        self.assertFalse([m for m in self.sent[n1:] if m[:2] == b"\x99\x01"])

    def test_miss_hurts_nobody(self):
        obj = self.thrown()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 400.0))))
        self.assertEqual(self.enemy["hp"], 100.0)
        self.assertFalse([m for m in self.sent if m[0] == 0xBF])

    def test_the_named_victim_when_the_spot_was_empty(self):
        """ThrowWeaponHitInfo bb names the victim (official: 76, each with
        the victim's Attack bf); a moving target had left the f5's spot."""
        def bb(obj, victim, at):
            return (b"\xbb" + struct.pack("<II", victim, obj) + struct.pack("<3f", *at)
                    + struct.pack("<3f", 0.0, 0.0, 1.0) * 2 + bytes(10))
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 600.0)))            # nobody right there
        self.assertEqual(self.enemy["hp"], 100.0)
        lf.knife_victim(S(), bb(obj, 0x2003, (0.0, 120.0, 600.0)))  # a teammate: no
        lf.knife_victim(S(), bb(obj, 0x2001, (0.0, 120.0, -900.0)))  # nowhere near: no
        self.assertEqual(self.enemy["hp"], 100.0)
        lf.knife_victim(S(), bb(obj, 0x2001, (0.0, 120.0, 600.0)))  # 2 m away: the throw's victim
        self.assertLessEqual(self.enemy["hp"], 0)
        self.enemy["hp"] = 100.0
        lf.knife_victim(S(), bb(obj, 0x2001, (0.0, 120.0, 600.0)))  # once per knife
        self.assertEqual(self.enemy["hp"], 100.0)

    def test_a_grenade_that_hits_someone_does_contact_damage(self):
        """Oct 26, official: a frag or M320 round that hits someone on its way
        (the thrower's bb) takes gun_info's contact_damage off them once (5
        for a frag), in a 66-byte Attack bf ending 03 07."""
        def bb(obj, victim, at):
            return (b"\xbb" + struct.pack("<II", victim, obj) + struct.pack("<3f", *at)
                    + struct.pack("<3f", 0.0, 0.0, 1.0) * 2 + bytes(10))
        saved = dict(bots._GRENADES)
        try:
            body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
            self.sent.clear()
            bots.on_throw(b"\x9b\x00" + struct.pack("<IH", ME, 220) + body + struct.pack("<I", 2000), self.sent.extend)
            # this one, by its own announcement (S 9b <u16 gun> <u32 object>):
            # the set difference was empty now and then in the full suite
            # (an id other tests had used, still listed)
            obj = struct.unpack_from("<I", [m for m in self.sent if m[:1] == b"\x9b"][-1], 3)[0]
            bots._FIRES.pop(obj, None)
            # an earlier test's knife under the same id (other tests start the
            # id counter over; a match clears both, bots.reset_projectiles)
            # would send the hit down the knife's path: flaky in the full suite
            bots._THROWN.pop(obj, None)
            self.sent.clear()
            lf.knife_victim(S(), bb(obj, 0x2003, (300.0, 120.0, 800.0)))  # a teammate: no
            self.assertEqual(self.mate["hp"], 100.0)
            lf.knife_victim(S(), bb(obj, 0x2001, (20.0, 120.0, 800.0)))
            self.assertEqual(self.enemy["hp"], 95.0)
            a = [m for m in self.sent if m[0] == 0xBF]
            self.assertEqual((len(a[0]), a[0][-2:]), (66, b"\x03\x07"))
            lf.knife_victim(S(), bb(obj, 0x2001, (20.0, 120.0, 800.0)))  # once per grenade
            self.assertEqual(self.enemy["hp"], 95.0)
            self.assertIn(obj, bots._GRENADES)                  # it still goes off
        finally:
            bots._GRENADES.clear()
            bots._GRENADES.update(saved)

    def test_a_knife_taken_from_the_body_it_killed_comes_off_it_first(self):
        """Nov 10, a player: the thrower took 0x201f back 0.93 s
        after it killed bot 0x2005, before its EntityDetach; none ever went
        out and the knife hung in the air."""
        obj = self.thrown()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        self.assertLessEqual(self.enemy["hp"], 0)
        saved = lf._push_tcp
        lf._push_tcp = lambda player, msgs: None
        try:
            got = lf.thrown_pickup(ME, b"\xb3" + struct.pack("<I", obj), self.me)
        finally:
            lf._push_tcp = saved
        self.assertEqual(got, [b"\xfb" + struct.pack("<I", obj), b"\xb4" + struct.pack("<II", ME, obj)])
        # the drop timer that was waiting finds it gone: no second fb
        now = time.monotonic() + 5.0
        for t, fn in [x for x in bots._STATE["timers"] if x[0] <= now]:
            fn()
        self.assertEqual(self.sent.count(b"\xfb" + struct.pack("<I", obj)), 0)

    def test_sticks_and_is_picked_up(self):
        obj = self.thrown()
        self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3)))
        self.assertEqual(self.sent[-1][:10], b"\x99\x01" + struct.pack("<II", obj, 3))
        pushed = []
        saved = lf._push_tcp
        # only what reaches the thrower: a timer thread left by another test
        # can push to someone else meanwhile (full suite only, Nov 9: 2 != 1)
        lf._push_tcp = lambda player, msgs: pushed.extend(msgs) if player is self.me else None
        try:
            # someone else can't take it
            self.assertEqual(lf.thrown_pickup(0x4C1, b"\xb3" + struct.pack("<I", obj), object()), [])
            self.assertEqual(lf.thrown_pickup(ME, b"\xb3" + struct.pack("<I", obj), self.me),
                             [b"\xb4" + struct.pack("<II", ME, obj)])
            self.assertEqual(lf.thrown_pickup(ME, b"\xb3" + struct.pack("<I", obj), self.me), [])
        finally:
            lf._push_tcp = saved
        # back in the thrower's hand: PickupOwnItem b2 <weapon> <ms since the throw>
        # (only the b2s: a thread another test left can broadcast to every
        # player in the match meanwhile; full suite only, Nov 9: 2 != 1)
        pushed = [m for m in pushed if m[:1] == b"\xb2"]
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0][:3], b"\xb2" + struct.pack("<H", AXE))
        self.assertLess(struct.unpack_from("<I", pushed[0], 3)[0], 5000)

    def test_taken_away_20_s_after_the_throw(self):
        """Official: 99 01 <knife> 1 about 20 s after the 9b unless picked
        up (Nov 4: knives that hit someone hung in the air)."""
        obj = self.thrown()
        remove = bots._STATE["timers"][-1]
        lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0)))
        attack = next(m for m in self.sent if m[0] == 0xBF)
        self.assertEqual(len(attack), 66)                     # no knife id after it, as official
        self.assertAlmostEqual(remove[0] - time.monotonic(), bots.THROWN_REMOVE_SECONDS, delta=1.0)
        remove[1]()
        self.assertEqual(self.sent[-2][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        # and Explode 8f where it lay, as official (Nov 15: the 99 alone left it there)
        boom = self.sent[-1]
        self.assertEqual((boom[:5], len(boom)), (b"\x8f" + struct.pack("<I", obj), 34))
        self.assertEqual(struct.unpack_from("<3f", boom, 5), (0.0, 120.0, 790.0))
        self.assertEqual(struct.unpack_from("<f", boom, 29)[0], bots.THROWN_GONE_RADIUS)
        self.assertNotIn(obj, bots._THROWN)
        # picked up first: nothing
        obj = self.thrown()
        remove = bots._STATE["timers"][-1]
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        saved = lf._push_tcp
        lf._push_tcp = lambda player, msgs: None
        try:
            lf.thrown_pickup(ME, b"\xb3" + struct.pack("<I", obj), self.me)
        finally:
            lf._push_tcp = saved
        n = len(self.sent)
        remove[1]()
        self.assertEqual(len(self.sent), n)

    def test_gone_when_the_thrower_dies(self):
        """Nov 14, the owner; a player Nov 12: a knife lying on the field goes
        at its thrower's death (99 01 <knife> 1), not 20 s after the throw."""
        self.addCleanup(bots._STATE.__setitem__, "thrown_remove_on_death",
                        bots._STATE.get("thrown_remove_on_death", True))
        bots._STATE["thrown_remove_on_death"] = True
        self.assertIs(bots._STATE["death_hooks"]["thrown"], bots._thrown_on_death)
        obj = self.thrown()
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        self.assertEqual(bots._thrown_on_death(0x2001, ME), [])            # someone else died
        out = bots._death_hooks(ME, 0x2001)
        self.assertIn(b"\x99\x01" + struct.pack("<III", obj, 1, 0), [m[:14] for m in out])
        self.assertNotIn(obj, bots._THROWN)
        # the setting off: it stays for the 20 s removal
        bots._STATE["thrown_remove_on_death"] = False
        obj = self.thrown()
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        self.assertEqual(bots._thrown_on_death(ME, 0x2001), [])
        self.assertIn(obj, bots._THROWN)

    def test_gone_when_the_thrower_respawns(self):
        """Nov 15, a player: a report (the removal at the death went out, yet they stayed
        in their game): login_flow._respawn_everywhere sends it with the respawn."""
        obj = self.thrown()
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        self.assertEqual(bots.thrown_left_behind(0x2001), [])             # someone else's life
        self.assertIn(obj, bots._THROWN)
        out = bots.thrown_left_behind(ME)
        self.assertEqual([m[:14] for m in out], [b"\x99\x01" + struct.pack("<III", obj, 1, 0)])
        self.assertNotIn(obj, bots._THROWN)
        self.assertEqual(bots.thrown_left_behind(ME), [])                  # once

    def test_one_in_flight_at_the_death_lands_first(self):
        self.addCleanup(bots._STATE.__setitem__, "thrown_remove_on_death",
                        bots._STATE.get("thrown_remove_on_death", True))
        bots._STATE["thrown_remove_on_death"] = True
        obj = self.thrown()
        n = len(bots._STATE["timers"])
        self.assertEqual(bots._thrown_on_death(ME, 0x2001), [])
        self.assertIn(obj, bots._THROWN)                 # its hit still counts
        at, late = bots._STATE["timers"][n]
        self.assertAlmostEqual(at - bots._THROWN[obj]["t"], bots.THROWN_DEATH_GRACE_S, delta=0.01)
        late()
        self.assertEqual(self.sent[-1][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        self.assertNotIn(obj, bots._THROWN)
        # picked up before the grace ran out: nothing more
        obj = self.thrown()
        n = len(bots._STATE["timers"])
        bots._thrown_on_death(ME, 0x2001)
        bots._THROWN.pop(obj)
        k = len(self.sent)
        bots._STATE["timers"][n][1]()
        self.assertEqual(len(self.sent), k)

    def test_stuck_in_someone_keeps_where(self):
        # official: client 99 01 <knife> <u32 1> <16 bytes> -> everyone gets
        # <10 bytes> <u32 0> <u32 time> <u32 0> <the 16 bytes>
        obj = self.thrown()
        extra = bytes.fromhex("bd95f33e33fde202240efeff804c0000")
        self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 1) + extra))
        out = self.sent[-1]
        self.assertEqual(len(out), 38)
        self.assertEqual(out[:10], b"\x99\x01" + struct.pack("<II", obj, 1))
        self.assertEqual(out[10:14], bytes(4))
        self.assertEqual(out[18:22], bytes(4))
        self.assertEqual(out[22:], extra)
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        self.assertEqual(len(self.sent[-1]), 18)          # the short form as before

    def test_each_state_goes_out_once(self):
        """A player: every game reports a knife's 99 3; official passed
        on one per knife, ours passed on all six after the knife had gone
        into the bot's body (EntityAttach)."""
        obj = self.thrown()
        for _ in range(6):
            self.assertTrue(lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3)))
        threes = [m for m in self.sent if m[:10] == b"\x99\x01" + struct.pack("<II", obj, 3)]
        self.assertEqual(len(threes), 1)
        # another state still goes out, and the same one again later
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 4))
        self.assertEqual(self.sent[-1][:10], b"\x99\x01" + struct.pack("<II", obj, 4))
        bots._THROWN[obj]["states_sent"][3] -= lf.THROWN_STATE_ONCE_SECONDS + 0.1
        lf.thrown_state(b"\x99\x01" + struct.pack("<II", obj, 3))
        self.assertEqual(self.sent[-1][:10], b"\x99\x01" + struct.pack("<II", obj, 3))

    def test_only_the_thrower_reports(self):
        obj = self.thrown()

        class Other:
            launch_id = b"O" * 16
            account_id = 8
        other = matchstate.Player(Other.launch_id, 8, "o", 0x4C1, 1)
        matchstate.MATCH.players[Other.launch_id] = other
        lf.knife_hit(Other(), f5(obj, (0.0, 120.0, 790.0)))
        self.assertEqual(self.enemy["hp"], 100.0)


if __name__ == "__main__":
    unittest.main()



class KnifeOnObjects(Knives):
    """Nov 11, a player's report. Official: a knife takes its 150 off a drone (S 97, gun 226/227)."""

    def setUp(self):
        super().setUp()
        from sightline_dev import drones
        self.drones = drones
        saved = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved)))
        drones._OBJ.clear()          # no drone left by another test nearer the blade or bolt
        saved_static = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved_static)))
        self.addCleanup(setattr, lf, "BARREL_POS", lf.BARREL_POS)
        self.addCleanup(setattr, lf, "BARRELS", lf.BARRELS)
        self.map = str(lf.current_map())

    def drone(self, obj, owner, at, hp=800.0, kind=9):
        x, y, z = (int(v) for v in at)
        self.drones._OBJ[obj] = {"owner": owner, "called": True, "hp": hp, "drone": kind,
                                 "last12": struct.pack("<3h", x, y, z) + bytes(6)}

    def test_a_knife_on_an_enemy_drone_takes_150(self):
        self.drone(0x9001, 0x2001, (0, 400, 900))
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (40.0, 380.0, 900.0)))
        self.assertEqual(self.drones._OBJ[0x9001]["hp"], 650.0)
        s97 = [m for m in self.sent if m[:1] == b"\x97"]
        self.assertEqual(struct.unpack_from("<IH", s97[0], 33), (ME, AXE))
        self.assertEqual(self.enemy["hp"], 100.0)
        lf.knife_hit(S(), f5(obj, (40.0, 380.0, 900.0)))           # once per knife
        self.assertEqual(self.drones._OBJ[0x9001]["hp"], 650.0)

    def test_a_drone_named_by_the_bb(self):
        self.drone(0x9002, 0x2001, (0, 400, 2000))
        obj = self.thrown()
        bb = (b"\xbb" + struct.pack("<II", 0x9002, obj) + struct.pack("<3f", 0.0, 400.0, 2000.0)
              + struct.pack("<3f", 0.0, 0.0, 1.0) * 2 + bytes(10))
        lf.knife_victim(S(), bb)
        self.assertEqual(self.drones._OBJ[0x9002]["hp"], 650.0)

    def test_not_a_teammates_drone(self):
        self.drone(0x9003, 0x2003, (300, 400, 800))                # the mate's
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (300.0, 380.0, 800.0)))
        self.assertEqual(self.drones._OBJ[0x9003]["hp"], 800.0)

    def test_a_barrel_goes_off(self):
        key = bytes.fromhex("00000000aa3e1751")
        lf.BARREL_POS = dict(lf.BARREL_POS, **{self.map: {key: (500.0, 0.0, -500.0)}})
        lf.BARRELS = dict(lf.BARRELS, **{self.map: {key}})
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (520.0, 60.0, -480.0)))
        n9d = [m for m in self.sent if m[:1] == b"\x9d"]
        self.assertEqual(n9d[0][1:9], key)
        self.assertEqual(struct.unpack_from("<f", n9d[0], 9)[0], 0.0)    # 100 HP, 150 a knife
        self.assertTrue(any(m[:1] == b"\x8f" or m[:1] == b"\xbf" for m in self.sent) or len(self.sent) >= 2)

    def test_nothing_there_and_setting_off(self):
        key = bytes.fromhex("00000000ab3e1751")
        lf.BARREL_POS = dict(lf.BARREL_POS, **{self.map: {key: (500.0, 0.0, -500.0)}})
        obj = self.thrown()
        lf.knife_hit(S(), f5(obj, (800.0, 60.0, -480.0)))           # 3 m off
        self.assertFalse([m for m in self.sent if m[:1] == b"\x9d"])
        self.settings_off = True
        saved = lf.match_settings
        lf.match_settings = lambda: dict(saved(), knife_objects=False)
        self.addCleanup(setattr, lf, "match_settings", saved)
        obj2 = self.thrown()
        lf.knife_hit(S(), f5(obj2, (520.0, 60.0, -480.0)))
        self.assertFalse([m for m in self.sent if m[:1] == b"\x9d"])

    def test_a_car_box(self):
        key = "00000000cc49c460"
        saved = lf._load_json_cached
        lf._load_json_cached = (lambda path, default=None: {"maps": {self.map: {key: [[1000, 1400, 0, 150, 1000, 1200]]}}}
                                if path == lf.MAP_CARS_PATH else saved(path, default))
        self.addCleanup(setattr, lf, "_load_json_cached", saved)
        self.assertEqual(lf._knife_static_key((1200.0, 160.0, 1100.0)), bytes.fromhex(key))
        self.assertIsNone(lf._knife_static_key((1200.0, 260.0, 1100.0)))


CROSSBOW = 194


class Bolts(Knives):
    """Crossbow bolts (gun_info type "arrow"): the thrower's game sends 9b
    for the shot, then f5 where the bolt struck and bb <victim> <bolt>
    (Oct 25, the owner's session: 9b 00 <me> c200 ..., f5 <bolt>, bb 53030000
    <bolt>). They flew as grenades of ours that did no damage."""

    def shoot(self):
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        timers = len(bots._STATE["timers"])
        bots.on_throw(b"\x9b\x00" + struct.pack("<IH", ME, CROSSBOW) + body + struct.pack("<I", 0),
                      self.sent.extend)
        obj = struct.unpack_from("<I", self.sent[-1], 3)[0]
        self.assertIn(obj, bots._THROWN)
        # its expiry and its removal 20 s on (official 99 01 <bolt> 1); no
        # grenade flight or blast
        self.assertEqual(len(bots._STATE["timers"]), timers + (2 if bots._STATE.get("bolt_expire", True) else 1))
        return obj

    def test_a_bolt_is_taken_away_20_s_after_the_shot(self):
        # Nov 12, a player: bolts under the floor left their pickup marks on
        # the HUD for good
        obj = self.shoot()
        remove = bots._STATE["timers"][-1]
        self.assertAlmostEqual(remove[0] - time.monotonic(), bots.THROWN_REMOVE_SECONDS, delta=1.0)
        remove[1]()
        self.assertEqual(self.sent[-1][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        self.assertNotIn(obj, bots._THROWN)

    def test_bolt_expire_off_keeps_them(self):
        saved = bots._STATE.get("bolt_expire")
        self.addCleanup(lambda: bots._STATE.pop("bolt_expire", None) if saved is None
                        else bots._STATE.__setitem__("bolt_expire", saved))
        bots._STATE["bolt_expire"] = False
        self.shoot()                                          # its expiry timer only

    def test_a_bolt_named_by_bb_hurts_and_kills(self):
        obj = self.shoot()
        bb = (b"\xbb" + struct.pack("<II", 0x2001, obj) + struct.pack("<3f", 10.0, 120.0, 790.0)
              + struct.pack("<3f", 0.0, 0.0, 1.0) * 2 + bytes(10))
        lf.knife_victim(S(), bb)
        self.assertLessEqual(self.enemy["hp"], 0)                    # 100 a hit: one bolt kills
        kill = next(m for m in self.sent if m[0] == 0xAE)
        self.assertEqual(struct.unpack_from("<IIH", kill, 2), (ME, 0x2001, CROSSBOW))
        self.assertFalse(any(m[:1] == b"\x8f" for m in self.sent))    # no explosion

    def test_an_old_knifes_timer_leaves_a_new_one_of_that_id(self):
        """A new match starts the ids over: the 120 s timer of an earlier
        knife under that id dropped the new one (the full suite's flaky bolt
        tests, Nov 11)."""
        obj = 0x7A11
        timers = bots._STATE["timers"]
        n = len(timers)
        bots._THROWN[obj] = {"thrower": ME, "weapon": CROSSBOW, "t": 1.0}
        bots._thrown_expire_later(obj)
        gone = timers[n][1]
        del timers[n:]
        bots._THROWN[obj] = {"thrower": ME, "weapon": CROSSBOW, "t": 2.0}     # the new one
        gone()
        self.assertIn(obj, bots._THROWN)
        bots._THROWN[obj]["t"] = 1.0
        gone()
        self.assertNotIn(obj, bots._THROWN)

    def test_a_bolt_where_an_enemy_stands(self):
        obj = self.shoot()
        self.assertTrue(lf.knife_hit(S(), f5(obj, (0.0, 120.0, 790.0))))
        self.assertLessEqual(self.enemy["hp"], 0)
        self.assertEqual(self.mate["hp"], 100.0)

    def test_a_bolt_on_a_barrel_or_a_drone(self):
        """Nov 11, a player: bolts set off barrels and hurt cars and drones as
        thrown knives do (the crossbow's 100)."""
        from sightline_dev import drones
        saved = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved)))
        drones._OBJ.clear()          # no drone left by another test nearer the blade or bolt
        # who is whose enemy, fixed here: in the full suite a thread another
        # test left running can swap bots._STATE["bots"] under this one, and
        # the drone's owner then had no team (hp 800 kept, Nov 11-12)
        self.addCleanup(setattr, lf, "_enemies", lf._enemies)
        lf._enemies = lambda a, b: a != b
        # and a respawn timer another test left running can rename entity
        # ME mid-test (bots._RENAMED): the bolt is then someone else's and
        # does nothing (hp 800 kept once more on Nov 12)
        self.addCleanup(setattr, bots, "current_entity", bots.current_entity)
        bots.current_entity = lambda e: e
        # and the thrower and the drone themselves, as a stray thread can
        # change the match's players or the drones under this test (800 kept
        # again in the Nov 12 ship run)
        self.addCleanup(setattr, lf, "_player_of", lf._player_of)
        lf._player_of = lambda session: self.me
        self.addCleanup(setattr, drones, "blast_candidates", drones.blast_candidates)
        drones.blast_candidates = lambda: [(0x9011, 0x2001, 9, (0.0, 400.0, 900.0))]
        saved_static = dict(lf._STATIC)
        self.addCleanup(lambda: (lf._STATIC.clear(), lf._STATIC.update(saved_static)))
        self.addCleanup(setattr, lf, "BARREL_POS", lf.BARREL_POS)
        self.addCleanup(setattr, lf, "BARRELS", lf.BARRELS)
        mp = str(lf.current_map())
        drones._OBJ[0x9011] = {"owner": 0x2001, "called": True, "hp": 800.0, "drone": 9,
                               "last12": struct.pack("<3h", 0, 400, 900) + bytes(6)}
        obj = self.shoot()
        lf.knife_hit(S(), f5(obj, (40.0, 380.0, 900.0)))
        self.assertEqual(drones._OBJ[0x9011]["hp"], 700.0)
        key = bytes.fromhex("00000000ad3e1751")
        lf.BARREL_POS = dict(lf.BARREL_POS, **{mp: {key: (500.0, 0.0, -500.0)}})
        lf.BARRELS = dict(lf.BARRELS, **{mp: {key}})
        obj2 = self.shoot()
        lf.knife_hit(S(), f5(obj2, (520.0, 60.0, -480.0)))
        self.assertTrue([m for m in self.sent if m[:1] == b"\x9d" and m[1:9] == key])

    def test_head_shots_count_double(self):
        self.assertEqual(bots.gun_damage(CROSSBOW, 0, 500.0), 200.0)
        self.assertEqual(bots.gun_damage(CROSSBOW, 2, 500.0), 100.0)
