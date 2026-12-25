# SPDX-License-Identifier: AGPL-3.0-only
"""What a player's game may send on to the other games (Dec 24, security audit): only the messages the retail game sends that
way, in the size it sends them, from a player of the match, in their own name."""
import os
import struct
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots, drones = lf.bots, lf.drones
ME, OTHER, BOT, DRONE = 0x401, 0x411, 0x701, 0x7A1
A, B = b"A" * 16, b"B" * 16


def e(n):
    return struct.pack("<I", n)


def dgram(inner, n=[0]):
    n[0] += 1
    return b"\x01" + struct.pack("<H", 15 + len(inner)) + b"K" * 8 + b"\x00" + struct.pack("<H", len(inner)) + inner + e(n[0])


class Case(unittest.TestCase):
    def setUp(self):
        self.ms, self.tcp, self.udp, self.all, self.log = {}, [], [], [], []
        self.me = types.SimpleNamespace(launch_id=A, account_id=1, entity=ME, team=1, session=None)
        self.other = types.SimpleNamespace(launch_id=B, account_id=2, entity=OTHER, team=0, session=None)
        self.sess = types.SimpleNamespace(launch_id=A, account_id=1)
        self.me.session = self.sess
        for obj, name, fn in ((lf, "match_settings", lambda: self.ms), (lf, "_broadcast", self.all.extend),
                              (lf, "_push_tcp", lambda p, msgs: self.tcp.append((p.entity, list(msgs)))),
                              (lf, "_udp_to_others", lambda launch, msgs, key: self.udp.extend(msgs)),
                              (lf, "_log_event", lambda ev, **kw: ev == "player_msg_refused" and self.log.append((kw["op"], kw["why"]))),
                              (lf.matchstate, "MATCH", lf.matchstate.Match(players={A: self.me, B: self.other}))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        for d, new in ((lf._MSG_REFUSED, {}), (drones._OBJ, {DRONE: {"owner": ME, "drone": 9, "called": True}}),
                       (bots._PLAYERS, {ME: {"hp": 100, "team": 1, "dead": False}, OTHER: {"hp": 100, "team": 0, "dead": False}})):
            p = mock.patch.dict(d, new, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def to_other(self):
        return [m for ent, msgs in self.tcp if ent == OTHER for m in msgs]


class Tcp(Case):
    def test_the_real_ones_go_on(self):
        for payload, out in ((b"\xf0" + e(ME) + bytes(9), b"\xf0" + e(ME) + bytes(5)), (b"\xf3" + e(ME) + b"\x14\x00",) * 2,
                             (b"\xf1" + e(ME) + bytes(22),) * 2, (b"\xf3" + e(DRONE) + b"\x01\x00",) * 2,
                             (b"\x85\x01" + bytes(5), b"\x85" + e(ME) + b"\x01" + bytes(5))):
            self.tcp.clear()
            self.assertEqual(lf.relay_to_others(self.sess, payload), out)
            self.assertEqual(self.to_other()[0], out)
        self.assertEqual(self.log, [])

    def test_the_servers_messages_dont(self):
        for op in range(256):
            if op in lf.RELAYED_OPS:
                continue
            for size in (5, 40, 4000):
                self.assertIsNone(lf.relay_to_others(self.sess, bytes([op]) + e(ME) + bytes(size - 5)))
        self.assertEqual(self.tcp, [])
        self.assertIn(("ae", "type"), self.log)                                  # KillPlayer
        self.assertEqual(len(self.log), len(set(self.log)))                      # once each, not once a message

    def test_not_in_another_size(self):
        for op, sizes in lf.PLAYER_MSG_BYTES.items():
            for size in (5, 6, 8, 13, 28, 128, 4000):
                self.assertEqual(lf._msg_size_ok(self.sess, bytes([op]) + e(ME) + bytes(size - 5), "tcp"), size in sizes, (op, size))
        self.assertIsNone(lf.relay_to_others(self.sess, b"\xf3" + e(ME) + bytes(500)))
        self.assertEqual(self.tcp, [])

    def test_not_from_outside_the_match_or_in_another_name(self):
        self.assertIsNone(lf.relay_to_others(types.SimpleNamespace(launch_id=b"X" * 16, account_id=9), b"\xf3" + e(ME) + b"\x14\x00"))
        self.assertIsNone(lf.relay_to_others(self.sess, b"\xf3" + e(OTHER) + b"\x14\x00"))
        self.assertEqual(self.tcp, [])

    def test_off(self):
        self.ms = {"player_msg_checks": False}
        self.assertIsNotNone(lf.relay_to_others(self.sess, b"\xae" + e(ME) + bytes(40)))


class Udp(Case):
    SHOT = bytes(22)

    def send(self, inner, launch=A):
        return lf.udp_handler(types.SimpleNamespace(launch_id=launch, account_id=1), dgram(inner))

    def test_shots(self):
        with mock.patch.dict(bots._RENAMED, {0x3F1: ME}):                       # a shot of the last life, on its way at the respawn
            for ent in (ME, DRONE, 0x3F1):
                self.udp.clear()
                self.send(b"\xf1" + e(ent) + self.SHOT)
                self.assertEqual(self.udp, [b"\xf1" + e(ent) + self.SHOT + bytes(12)])
        self.assertEqual(self.log, [])
        self.udp.clear()
        self.send(b"\xf1" + e(OTHER) + self.SHOT)
        self.send(b"\xf1" + e(ME) + bytes(300))
        self.assertEqual((self.udp, self.log), ([], [("f1", "not their shot"), ("f1", "size")]))

    def test_nothing_from_outside_the_match(self):
        for inner in (b"\xf1" + e(ME) + self.SHOT, b"\x84\x07\x02" + e(ME) + bytes(25), b"\xf8" + e(ME), b"\x90" + e(BOT) + e(ME) + bytes(57)):
            self.assertEqual(self.send(inner, b"X" * 16), [])
        self.assertEqual((self.udp, self.all, self.tcp), ([], [], []))

    def test_movement_that_cant_be_read(self):
        self.assertEqual(self.send(b"\x84\x07\xff" + bytes(900)), [])
        self.assertEqual((self.udp, self.log), ([], [("84", "movement not readable")]))

    def test_lock_on_attach_contact(self):
        self.send(b"\xf8" + e(DRONE))
        self.send(b"\xfa" + bytes(96))
        self.assertEqual(self.all, [b"\xf8" + e(DRONE), b"\xfa" + bytes(96)])
        self.all.clear()
        for inner in (b"\xf8" + bytes(300), b"\xfa" + bytes(300), b"\xfb" + bytes(9), b"\xa0" + bytes(200), b"\xf5" + bytes(400)):
            self.send(inner)
        self.assertEqual(self.all, [])


class InSomebodyElsesName(Case):
    def test_hits_and_throws(self):
        saved = bots._STATE["bots"]
        self.addCleanup(bots._STATE.__setitem__, "bots", saved)
        for attacker, hurt in ((OTHER, False), (ME, True)):
            bots._STATE["bots"] = {BOT: {"hp": 100, "team": 0, "id": e(5), "pos": [0, 0, 0]}}
            with mock.patch.object(bots, "frozen", lambda: False), mock.patch.object(bots, "_protected", lambda b: False):
                bots.on_hit(b"\x90" + e(BOT) + e(attacker) + struct.pack("<H", 6) + bytes(55), lambda m: None, ME)
            self.assertEqual(bots._STATE["bots"].get(BOT, {"hp": 0})["hp"] < 100, hurt)
        out = []
        throw = b"\x9b\x01" + e(OTHER) + struct.pack("<H", 220) + bytes(52) + e(3000) + b"\x00"
        bots.on_throw(throw, out.extend, ME)
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
