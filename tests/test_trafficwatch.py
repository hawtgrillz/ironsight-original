# SPDX-License-Identifier: AGPL-3.0-only
"""Counters for messages repeated without end, requests answered with nothing, and entries "with parts" that name none."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import trafficwatch as tw  # noqa: E402


class Traffic(unittest.TestCase):
    def setUp(self):
        self.lines = []
        p = mock.patch.dict(tw.S, {"on": True, "cap": True, "quiet": {}, "quiet_at": None, "empty": {}}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.w = tw.Watch(lambda ev, **kw: self.lines.append((ev, kw)), lane="x")

    def test_the_same_report_350_times_a_second(self):
        left_out = 0
        for i in range(3500):
            left_out += self.w.note("in", b"\x8f" + struct.pack("<IH", 0x2041, i & 0xFFFF), 100.0 + i / 350)
        self.assertEqual([(e, k["op"], k["key"], k["way"]) for e, k in self.lines], [("msg_flood", 0x8F, "8f41200000", "in")])
        self.assertGreater(left_out, 3000)
        for i in range(500):                                      # still going a minute later: said again
            self.w.note("in", b"\x8f" + struct.pack("<IH", 0x2041, 0), 175.0 + i / 350)
        self.assertEqual([k["times"] for _e, k in self.lines], [1, 2])

    def test_ordinary_traffic_is_left_alone(self):
        for i in range(3000):
            self.assertFalse(self.w.note("out", b"\xc7" + bytes(20), 100.0 + i / 1000))
            self.assertFalse(self.w.note("in", b"\xf3" + struct.pack("<I", 0x2041), 100.0 + i / 20))
        self.assertEqual(self.lines, [])

    def test_the_game_s_own_habit_is_thinned_and_not_reported(self):
        left_out = sum(self.w.note("in", b"\xe0\x01" + bytes(12), 100.0 + i / 100) for i in range(900))
        self.assertGreater(left_out, 400)
        self.assertEqual(self.lines, [])

    def test_the_whole_log_when_asked(self):
        tw.settings({"log_flood_cap": False})
        self.assertFalse(any(self.w.note("in", b"\x8f" + bytes(6), 100.0) for _ in range(1000)))
        self.assertEqual(len(self.lines), 1)
        tw.settings({"traffic_watch": False})
        self.w.note("out", b"\xb1\x00" + struct.pack("<HHQB", 191, 2005, 0, 1) + b"\xff" * 10 + bytes(40), 200.0)
        self.assertEqual(len(self.lines), 1)

    def test_parts_without_parts(self):
        bare = struct.pack("<HHQB", 191, 2005, 0, 1) + b"\xff" * 10 + bytes(30)
        good = struct.pack("<HHQB", 191, 2005, 0, 0) + bytes(40)
        for msg in (b"\xb1\x00" + bare, b"\xb1\x00" + bare, b"\xb5" + struct.pack("<IB", 7, 1) + bare,
                    b"\xb1\x00" + good, b"\xb1\x06" + bare):
            self.w.note("out", msg, 100.0)
        self.assertEqual(self.lines, [("empty_entry", {"op": 0xB1, "gun": 191}), ("empty_entry", {"op": 0xB5, "gun": 191})])

    def test_requests_answered_with_nothing(self):
        write = self.w._write
        for i in range(5):
            tw.quiet(write, b"\xb3\x01\x02", 100.0 + i)
        tw.quiet(write, b"\x07", 101.0)
        self.assertEqual(self.lines, [])
        tw.quiet(write, b"\x57\x00", 701.0)
        self.assertEqual(self.lines, [("quiet_requests", {"minutes": 10, "kinds": 2, "counts": {"b3": 5, "5700": 1}})])


if __name__ == "__main__":
    unittest.main()
