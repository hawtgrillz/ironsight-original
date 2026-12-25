# SPDX-License-Identifier: AGPL-3.0-only
"""The ping from the game's own movement (Dec 17). The game stamps each movement
state with its clock, which each Pingtime sets from the server's time: the server's time when the state comes in,
less that stamp, is the round trip on the game's UDP lane. Kept always (state_ping_ms, in the "net" lines); the Tab
ping uses it with "ping_from_states" (off by default)."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402

L = b"state-ping-test1"


def entry(clock: int) -> bytes:
    e = bytearray(31)
    e[0] = 0x02                                   # a 0x02 block
    struct.pack_into("<I", e, 27, clock & 0xFFFFFFFF)
    return bytes(e)


class StatePing(unittest.TestCase):
    def setUp(self):
        for d in (lf._state_pings, lf._ab_first, lf._last_ping):
            self.addCleanup(d.pop, L, None)
            d.pop(L, None)
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)

    def feed(self, rtts, now):
        srv = lf.server_ms()
        for i, r in enumerate(rtts):
            lf._state_ping_note(L, entry(srv - r), now=now + i * 0.03)

    def test_nothing_before_this_process_set_the_games_clock(self):
        now = time.monotonic()
        self.feed([80] * 20, now)
        self.assertIsNone(lf.state_ping_ms(L, now + 1))
        lf._ab_first[L] = now - 0.5                    # a first Pingtime just now: not settled yet
        self.feed([80] * 20, now)
        self.assertIsNone(lf.state_ping_ms(L, now + 1))

    def test_the_median_round_trip(self):
        now = time.monotonic()
        lf._ab_first[L] = now - 10
        self.feed([70, 75, 80, 85, 90, 400, 82, 78, 81, 79, 77, 83], now)
        self.assertTrue(75 <= lf.state_ping_ms(L, now + 0.5) <= 85)      # one late state doesn't move it
        self.assertIsNone(lf.state_ping_ms(L, now + 10))                 # old samples: none

    def test_too_few_or_out_of_range(self):
        now = time.monotonic()
        lf._ab_first[L] = now - 10
        self.feed([80] * 5, now)
        self.assertIsNone(lf.state_ping_ms(L, now + 0.3))
        self.feed([-5000] * 20 + [lf.STATE_PING_MAX + 10] * 20, now)    # another clock's stamps
        self.assertIsNone(lf.state_ping_ms(L, now + 0.3))

    def test_the_tab_ping_with_the_setting(self):
        now = time.monotonic()
        lf._ab_first[L] = now - 10
        self.feed([120] * 30, time.monotonic())
        with mock.patch.object(lf.lanes, "tcp_rtt_ms", lambda launch: 999.0):
            self.assertEqual(lf._ping_of(L), 999)                         # off: the TCP time, as before
            self.settings["ping_from_states"] = True
            self.assertTrue(115 <= lf._ping_of(L) <= 125)
        self.settings["ping_from_states"] = True
        lf._state_pings.pop(L, None)
        with mock.patch.object(lf.lanes, "tcp_rtt_ms", lambda launch: 210.0):
            self.assertEqual(lf._ping_of(L), 210)                         # no samples: the TCP time

    def test_a_gap_in_pingtimes_starts_over(self):
        class S:
            launch_id, account_id = L, 4242

            def push(self, m):
                pass
        with mock.patch.object(lf, "_net_note", lambda s: None), \
                mock.patch.object(lf.lanes, "tcp_rtt_ms", lambda launch: 50.0):
            lf.pingtime(S())
            first = lf._ab_first[L]
            lf._state_pings[L] = __import__("collections").deque([(time.monotonic(), 80)])
            lf._last_ping[L] -= 1.5                                       # a second later: the same clock
            lf.pingtime(S())
            self.assertEqual(lf._ab_first[L], first)
            self.assertIn(L, lf._state_pings)
            lf._last_ping[L] -= lf.STATE_PING_GAP + 1                     # back after a while (a worker's match)
            lf.pingtime(S())
            self.assertGreater(lf._ab_first[L], first)
            self.assertNotIn(L, lf._state_pings)


class FromTheUdpHandler(unittest.TestCase):
    def test_a_movement_packet_gives_a_sample(self):
        import test_udp_echo as tue

        class Sess:
            account_id, launch_id = 96, b"q" * 8

            def push(self, m):
                pass
        saved_lane = getattr(lf.lanes, "ACTIVE_UDP_LANE", None)
        lf.lanes.ACTIVE_UDP_LANE = tue.Lane()
        self.addCleanup(setattr, lf.lanes, "ACTIVE_UDP_LANE", saved_lane)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        me, _ = matchstate.MATCH.join(Sess.launch_id, Sess.account_id, "sp", Sess())
        for d in (lf._state_pings, lf._ab_first, lf._last_ping):
            self.addCleanup(d.pop, Sess.launch_id, None)
        lf._ab_first[Sess.launch_id] = time.monotonic() - 10      # its clock set by this process 10 s ago
        lf._last_ping[Sess.launch_id] = time.monotonic()           # and a Pingtime just now (none due)
        b2 = bytearray(tue.BLOCK2)
        struct.pack_into("<I", b2, 21, (lf.server_ms() - 90) & 0xFFFFFFFF)     # the state's clock (entry byte 27)
        lf.udp_handler(Sess(), tue.dgram(b"\x84\x01\x02" + struct.pack("<I", me.entity) + bytes(b2)))
        got = [ms for _t, ms in lf._state_pings.get(Sess.launch_id, ())]
        self.assertEqual(len(got), 1)
        self.assertTrue(88 <= got[0] <= 200, got)


if __name__ == "__main__":
    unittest.main()
