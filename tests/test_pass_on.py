# SPDX-License-Identifier: AGPL-3.0-only
"""Messages the official server passed on to everyone unchanged (DetectLockon
f8, EntityAttach fa, EntityDetach fb, BroadCastMessage a0) and a UAV's
DetectEnemy 9a, which it turned into a map mark for everyone (Oct 24)."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

drones = lf.drones


class P:
    entity = 0x401


class PassOn(unittest.TestCase):
    def setUp(self):
        self.sent = []
        saved_b, saved_s = lf._broadcast, lf.matchstate.MATCH.by_session
        lf._broadcast = self.sent.extend
        lf.matchstate.MATCH.by_session = lambda s: P()
        self.addCleanup(setattr, lf, "_broadcast", saved_b)
        self.addCleanup(setattr, lf.matchstate.MATCH, "by_session", saved_s)

    def test_lockon_attach_and_radio_go_to_everyone(self):
        for msg in (bytes.fromhex("f8ee050000"), bytes.fromhex("fb89060000"),
                    bytes.fromhex("a00201fe000000a2060000010000004d12c200b4eb"),
                    bytes.fromhex("faa2070000a9122dc434e798419dcd4bc33146b5c2fa6f0c3c265345bf00")):
            self.sent.clear()
            lf.pass_on_to_all(object(), msg)
            self.assertEqual(self.sent, [msg])
        self.sent.clear()
        lf.pass_on_to_all(object(), b"\x85\x01")              # not one of them
        self.assertEqual(self.sent, [])

    def test_a_uav_sighting_becomes_a_mark(self):
        drones.reset()
        self.addCleanup(drones.reset)
        drones._OBJ[0x5C4] = {"owner": 0x401, "drone": 3, "called": True}
        lf.detect_enemy(object(), bytes.fromhex("9a7f05000003e8030000c4050000"))
        self.assertEqual(self.sent, [bytes.fromhex("9a03010400007f050000e8030000")])
        self.sent.clear()
        drones._OBJ[0x5C4]["owner"] = 0x402                  # not the sender's drone
        lf.detect_enemy(object(), bytes.fromhex("9a7f05000003e8030000c4050000"))
        self.assertEqual(self.sent, [])

    def test_an_observer_sighting_names_the_drone_for_20_s(self):
        # official 9a 01 <observer> <enemy> 20000 (C 9a <enemy> 01 20000 <observer>)
        drones.reset()
        self.addCleanup(drones.reset)
        drones._OBJ[0x730] = {"owner": 0x401, "drone": 7, "called": True}
        lf.detect_enemy(object(), b"\x9a" + struct.pack("<IBII", 0x72E, 1, 20000, 0x730))
        self.assertEqual(self.sent, [b"\x9a\x01" + struct.pack("<III", 0x730, 0x72E, 20000)])

    def test_marks_over_udp_find_the_player_by_launch(self):
        # Oct 27 (a player): 9a and the
        # pass-on messages come over UDP, where each datagram has a fresh
        # session that by_session never knows
        class UdpSession:
            launch_id = b"L1"
        lf.matchstate.MATCH.by_session = lambda s: None
        saved = lf.matchstate.MATCH.by_launch
        lf.matchstate.MATCH.by_launch = lambda launch: P() if launch == b"L1" else None
        self.addCleanup(setattr, lf.matchstate.MATCH, "by_launch", saved)
        drones.reset()
        self.addCleanup(drones.reset)
        drones._OBJ[0x730] = {"owner": 0x401, "drone": 7, "called": True}
        lf.detect_enemy(UdpSession(), b"\x9a" + struct.pack("<IBII", 0x72E, 1, 20000, 0x730))
        self.assertEqual(self.sent, [b"\x9a\x01" + struct.pack("<III", 0x730, 0x72E, 20000)])
        self.sent.clear()
        lf.pass_on_to_all(UdpSession(), bytes.fromhex("f8ee050000"))
        self.assertEqual(self.sent, [bytes.fromhex("f8ee050000")])

    def test_a_grenade_bounce_goes_to_everyone_once(self):
        bots = lf.bots
        saved = dict(bots._STATE.get("thrown_by", {}))
        self.addCleanup(lambda: (bots._STATE["thrown_by"].clear(), bots._STATE["thrown_by"].update(saved)))
        bots._STATE.setdefault("thrown_by", {})[0x614] = (0x401, 0.0)
        bounce = b"\xf5" + struct.pack("<I", 0x614) + bytes(range(44))
        self.assertTrue(lf.thrown_contact(bounce))
        self.assertEqual(self.sent, [bounce])
        self.assertTrue(lf.thrown_contact(bounce))            # the same report again: not twice
        self.assertEqual(self.sent, [bounce])
        other = b"\xf5" + struct.pack("<I", 0x999) + bytes(44)
        self.assertFalse(lf.thrown_contact(other))           # not a thrown object
        self.assertEqual(self.sent, [bounce])

    def test_they_are_not_also_relayed_the_old_way(self):
        self.assertIn(0xF8, lf.PASS_ON_TO_ALL)


class Spectators(unittest.TestCase):
    """f9 0f from a dead player's spectator camera: the watched players are
    told who is watching (official f9 0f <id> 01 / 00)."""

    class Pl:
        def __init__(self, aid, entity):
            self.account_id, self.entity, self.launch_id = aid, entity, bytes([aid]) * 16
            self.got = []
            self.session = self

        def push(self, payload):
            self.got.append(payload)

    def setUp(self):
        self.a, self.b, self.c = self.Pl(7, 0x401), self.Pl(8, 0x402), self.Pl(9, 0x403)
        players = {p.launch_id: p for p in (self.a, self.b, self.c)}
        m = lf.matchstate.MATCH
        saved_players, saved_by = dict(m.players), m.by_session
        m.players.clear()
        m.players.update(players)
        m.by_session = lambda s: s if s in players.values() else None
        self.addCleanup(lambda: (m.players.clear(), m.players.update(saved_players)))
        self.addCleanup(setattr, m, "by_session", saved_by)

    def test_watching_and_moving_on(self):
        lf.spectate_change(self.a, b"\xf9\x0f" + struct.pack("<II", 0, 0x402))
        self.assertEqual(self.b.got, [b"\xf9\x0f" + struct.pack("<IB", 7, 1)])
        self.assertEqual(self.c.got, [])
        lf.spectate_change(self.a, b"\xf9\x0f" + struct.pack("<II", 0x402, 0x403))
        self.assertEqual(self.b.got[-1], b"\xf9\x0f" + struct.pack("<IB", 7, 0))
        self.assertEqual(self.c.got, [b"\xf9\x0f" + struct.pack("<IB", 7, 1)])
        self.assertEqual(self.a.got, [])                        # never to the watcher

    def test_other_sub_messages_and_short_ones_are_left_alone(self):
        lf.spectate_change(self.a, b"\xf9\x0a" + struct.pack("<II", 0, 0x402))
        lf.spectate_change(self.a, b"\xf9\x0f\x00")
        self.assertEqual(self.b.got, [])



class EmoteFill(unittest.TestCase):
    """Nov 1 (emotes on F5-F7): the game sent a0 with emote 0
    although its match loadout held emotes; official a0s carry the emote's
    item id of that slot (radio 14 / 15 / 16 = slots 0 / 1 / 2)."""

    class P:
        entity = 0x2E32
        account_id = 48

    def setUp(self):
        self.sent = []
        saved = (lf._broadcast, lf.matchstate.MATCH.by_session, lf.loadout_block, lf.parse_loadout_block)
        lf._broadcast = self.sent.extend
        lf.matchstate.MATCH.by_session = lambda s: self.P()
        emotes = [(133, 10529, 0x1000016A), (105, 10501, 0x10000150), None, None]
        lf.loadout_block = lambda aid: b"block"
        lf.parse_loadout_block = lambda b, o: ({"emotes": emotes}, 0)

        def undo():
            lf._broadcast, lf.matchstate.MATCH.by_session, lf.loadout_block, lf.parse_loadout_block = saved
        self.addCleanup(undo)

    def a0(self, radio, emote):
        return b"\xa0\x00\x00" + struct.pack("<III", radio, 0x2E32, emote)

    def test_an_empty_emote_gets_the_loadouts(self):
        lf.pass_on_to_all(object(), self.a0(14, 0))
        self.assertEqual(self.sent, [self.a0(14, 10529)])
        self.sent.clear()
        lf.pass_on_to_all(object(), self.a0(15, 0))
        self.assertEqual(self.sent, [self.a0(15, 10501)])

    def test_left_alone_otherwise(self):
        for msg in (self.a0(14, 10522),          # the game's own emote
                    self.a0(16, 0),              # an empty slot
                    self.a0(4, 0)):              # a radio line (gogo)
            self.sent.clear()
            lf.pass_on_to_all(object(), msg)
            self.assertEqual(self.sent, [msg])


if __name__ == "__main__":
    unittest.main()
