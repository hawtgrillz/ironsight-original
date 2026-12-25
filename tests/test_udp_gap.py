# SPDX-License-Identifier: AGPL-3.0-only
"""Short UDP silences in a round are logged (Nov 5: a player froze
for 5.5 s and nothing in the logs showed it), with how many of the game's
own datagram numbers the gap skipped."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Log:
    def __init__(self):
        self.events = []

    def write(self, ev, **fields):
        self.events.append((ev, fields))


class Lane:
    def __init__(self):
        self._log = Log()

    def push(self, launch_id, datagram):
        pass


class Sess:
    launch_id = b"G" * 16
    account_id = 4242

    def __init__(self):
        self.push = lambda m: None


def dgram(counter, inner=b"\x9f\x00"):
    return bytes(3) + b"K" * 8 + b"\x00" + struct.pack("<H", len(inner)) + inner + struct.pack("<I", counter)


class UdpGap(unittest.TestCase):
    def setUp(self):
        self.s = Sess()
        self.saved = (lf.lanes.ACTIVE_UDP_LANE, lf.time.monotonic)
        self.lane = Lane()
        lf.lanes.ACTIVE_UDP_LANE = self.lane
        self.clock = [1000.0]
        lf.time.monotonic = lambda: self.clock[0]
        lf._round_clock[self.s.launch_id] = 1.0
        lf._finished.discard(self.s.launch_id)

    def tearDown(self):
        lf.lanes.ACTIVE_UDP_LANE, lf.time.monotonic = self.saved
        for d in (lf._round_clock, lf._udp_seen, lf._udp_count, lf._udp_keys):
            d.pop(self.s.launch_id, None)

    def feed(self, counter, t):
        self.clock[0] = t
        try:
            lf.udp_handler(self.s, dgram(counter))
        except Exception:
            pass                       # the opcode's own handling isn't what's tested here

    def gaps(self):
        return [f for ev, f in self.lane._log.events if ev == "udp_gap"]

    def test_lost_on_the_way(self):
        for i in range(10):
            self.feed(100 + i, 1000.0 + i * 0.033)
        self.feed(100 + 10 + 165, 1000.3 + 5.5)          # the game kept sending: 165 numbers skipped
        self.assertEqual(self.gaps(), [{"account": 4242, "seconds": 5.5, "missed": 165}])

    def test_the_game_sent_nothing(self):
        self.feed(500, 1000.0)
        self.feed(501, 1003.0)
        self.assertEqual(self.gaps(), [{"account": 4242, "seconds": 3.0, "missed": 0}])

    def test_short_waits_and_outside_a_round(self):
        self.feed(1, 1000.0)
        self.feed(2, 1001.5)
        self.assertEqual(self.gaps(), [])
        lf._round_clock.pop(self.s.launch_id)
        self.feed(3, 1010.0)
        self.assertEqual(self.gaps(), [])


if __name__ == "__main__":
    unittest.main()
