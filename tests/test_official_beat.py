# SPDX-License-Identifier: AGPL-3.0-only
"""The official server's beat (login_flow, Dec 23): everybody's newest state, the player's own and the
bots' among them, in one C7 every 33 ms, instead of each state passed on as it comes."""

from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow as lf, matchstate  # noqa: E402

A, B = b"A" * 16, b"B" * 16
ON = {"bot_state_pump_ms": 33, "player_clock": "sender"}


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


class FakeUDP:
    def __init__(self):
        self.sent = []

    def push(self, launch_id, payload):
        self.sent.append((launch_id, payload))
        return True


def entries(datagram: bytes):
    """[(entity, stamp, x)] of a server datagram's C7, or None."""
    inner = datagram[14:14 + struct.unpack_from("<H", datagram, 12)[0]]
    if inner[:1] != b"\xc7":
        return None
    out, o = [], 1
    while o < len(inner):
        size = 6 + sum(n for bit, n in lf._STATE_BLOCKS if inner[o] & bit)
        out.append((struct.unpack_from("<I", inner, o + 1)[0], inner[o + 5], struct.unpack_from("<h", inner, o + 15)[0]))
        o += size
    return out


class BeatTests(unittest.TestCase):
    def setUp(self):
        for table in (lf._beat_out, lf._beat_stamp, lf._own_prev, lf._STAMPS, lf._bot_pump, lf._udp_keys):
            table.clear()
        self.udp = FakeUDP()
        self.settings = dict(ON)
        people = {A: mock.Mock(launch_id=A, entity=0x101, account_id=1), B: mock.Mock(launch_id=B, entity=0x102, account_id=2)}
        match = mock.Mock(players=dict(people))
        match.by_launch = people.get
        match.others = lambda launch: [p for k, p in people.items() if k != launch]
        self.sessions = {A: FakeSession(A, 1), B: FakeSession(B, 2)}
        for p in (mock.patch.object(lf, "match_settings", lambda: self.settings),
                  mock.patch.object(lf.lanes, "ACTIVE_UDP_LANE", self.udp, create=True),
                  mock.patch.object(lf.matchstate, "MATCH", match),
                  mock.patch.object(lf, "_finished", set()),
                  mock.patch.object(lf, "periodic_updates", lambda me: []),
                  mock.patch.object(lf, "_push_tcp", lambda *a: None),
                  mock.patch.object(lf, "_run_match_ticks", lambda: None),
                  mock.patch.object(lf.bots, "combat_tick", lambda *a: None),
                  mock.patch.object(lf.bots, "run_timers", lambda: None),
                  mock.patch.object(lf.bots, "regen_tick", lambda: []),
                  mock.patch.dict(lf.bots._STATE, {"bots": {}})):
            p.start()
            self.addCleanup(p.stop)

    def move(self, launch, seq, x):
        """One movement packet; what the server answers it with."""
        ent = {A: 0x101, B: 0x102}[launch]
        block = bytearray(25)
        struct.pack_into("<h", block, 9, x)
        struct.pack_into("<I", block, 21, 1_000_000 + int(time.monotonic() * 1000) % 1_000_000)
        inner = b"\x84" + bytes([seq, 0x02]) + struct.pack("<I", ent) + bytes(block)
        d = b"\x01" + struct.pack("<H", 15 + len(inner)) + b"K" * 8 + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4)
        return lf.udp_handler(self.sessions[launch], d)

    def c7s(self, sent):
        return [(who, e) for who, d in sent if (e := entries(d)) is not None]

    def test_everybody_in_one_c7_a_beat_with_the_newest_state(self):
        answers = self.move(A, 1, 10) + self.move(B, 1, 20) + self.move(A, 2, 11)
        self.assertEqual([entries(d) for d in answers if entries(d)], [])       # nothing goes with the answers
        self.assertEqual(self.c7s(self.udp.sent), [])                          # nor to the others at once
        self.assertEqual(lf._bot_pump_once(), 2)
        got = dict(self.c7s(self.udp.sent))
        self.assertEqual(len(self.udp.sent), 2)                                # one C7 each
        for who in (A, B):
            self.assertEqual({(ent, x) for ent, _s, x in got[who]}, {(0x101, 11), (0x102, 20)})

    def test_the_stamp_moves_on_one_step_a_beat(self):
        stamps = []
        self.move(B, 1, 20)
        lf._bot_pump_once()
        for n in range(1, 4):
            self.move(A, 3 * n, n)
            self.move(A, 3 * n + 1, n)                                         # (two packets in one beat: one step)
            self.udp.sent.clear()
            lf._bot_pump_once()
            stamps.append(dict(self.c7s(self.udp.sent))[B][0][1])
        self.assertEqual([(b - a) & 0xFF for a, b in zip(stamps, stamps[1:])], [lf.STAMP_STEP] * 2)

    def test_a_late_packet_takes_no_newer_ones_place(self):
        self.move(B, 1, 20)
        self.move(A, 5, 50)
        self.move(A, 4, 40)
        lf._bot_pump_once()
        self.assertEqual([x for e, _s, x in dict(self.c7s(self.udp.sent))[B] if e == 0x101], [50])

    def test_the_bots_states_follow_the_players_own_clock(self):
        lf._client_clock.pop(A, None)
        self.addCleanup(lf._client_clock.pop, A, None)
        self.move(A, 1, 10)                                                    # (each packet tells it, not only the first)
        first = lf._client_clock[A]
        time.sleep(0.01)
        self.move(A, 2, 11)
        self.assertGreater(lf._client_clock[A][0], first[0])

    def test_nothing_new_nothing_sent(self):
        self.move(A, 1, 10)
        lf._bot_pump_once()
        self.udp.sent.clear()
        self.assertEqual(lf._bot_pump_once(), 0)
        self.assertEqual(self.udp.sent, [])

if __name__ == "__main__":
    unittest.main()
