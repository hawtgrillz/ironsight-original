# SPDX-License-Identifier: AGPL-3.0-only
"""The ping shown on the scoreboard (Nov 9, the owner): the smoothed TCP round trip less the ~15 ms the player's
delayed ACKs add, never under the connection's own minimum."""
import os
import socket
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import lanes, login_flow  # noqa: E402

LAUNCH = b"P" * 16


class Conn:
    def __init__(self, srtt_ms, min_ms):
        self.info = bytearray(232)
        struct.pack_into("<I", self.info, 68, int(srtt_ms * 1000))
        struct.pack_into("<I", self.info, 148, int(min_ms * 1000))

    def getsockopt(self, level, opt, size):
        return bytes(self.info[:size])


@unittest.skipUnless(hasattr(socket, "TCP_INFO"), "Linux TCP_INFO")
class PingShown(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lanes.LAUNCH_SOCKETS.pop, LAUNCH, None)
        self.addCleanup(setattr, lanes, "PING_DELACK_MS", lanes.PING_DELACK_MS)
        real = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", real)
        login_flow.match_settings = lambda: {}

    def ping(self, srtt, least):
        lanes.LAUNCH_SOCKETS[LAUNCH] = Conn(srtt, least)
        return login_flow._ping_of(LAUNCH)

    def test_the_delayed_acks_off(self):
        self.assertEqual(self.ping(62.0, 44.0), 47)       # the usual case: 15 off
        self.assertEqual(self.ping(50.0, 44.0), 44)       # never under the minimum
        self.assertEqual(self.ping(180.0, 44.0), 165)     # a real spike still shows

    def test_off_and_odd_readings(self):
        login_flow.match_settings = lambda: {"ping_delack_ms": 0}
        self.assertEqual(self.ping(62.0, 44.0), 62)
        login_flow.match_settings = lambda: {}
        self.assertEqual(self.ping(62.0, 0.0), 62)        # no minimum known
        self.assertEqual(self.ping(30.0, 40.0), 30)       # minimum above the smoothed time


if __name__ == "__main__":
    unittest.main()
