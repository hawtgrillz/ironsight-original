# SPDX-License-Identifier: AGPL-3.0-only
"""A late joiner and what moves on the map (Dec 22): the train or rocket under way where it is now ("join_runs"), an elevator or gate that
has arrived with the move that took it there ("join_moves"). Both off unless set."""
import struct
import unittest
from unittest import mock

from sightline_dev import bots, login_flow as lf, map_ambient, ocean_ca


def ev(name: bytes, obj: int, ms: int = 0, end: int = 0) -> bytes:
    return b"\x98" + bytes([len(name)]) + name + bytes(4) + bytes([obj]) * 8 + bytes(5) + struct.pack("<I", ms) + bytes([end]) + bytes(8)


class JoinRuns(unittest.TestCase):
    def setUp(self):
        self.now, self.ms, self.map = 1000.0, {"join_runs": True, "map_anims": False, "catch_up_skip_cycled": True}, 1015
        for p in (mock.patch.object(lf, "current_map", lambda: self.map), mock.patch.object(lf, "match_settings", lambda *a: self.ms),
                  mock.patch.object(lf.time, "monotonic", lambda: self.now), mock.patch.object(lf.scp, "active", lambda: False),
                  mock.patch.dict(lf._MAP_OBJ_EVENTS, clear=True), mock.patch.dict(map_ambient._S), mock.patch.dict(bots._STATE)):
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["live_at"] = 1000.0

    def play(self, map_id, seconds):
        self.map = map_id
        map_ambient.reset(map_id)
        lf._MAP_OBJ_EVENTS.clear()
        while self.now < 1000.0 + seconds:
            self.now += 0.05
            map_ambient.tick(map_id, 1000.0, lf._note_map_events, now=self.now, now_ms=lambda: int((self.now - 900) * 1000))

    def tracks(self, map_id):
        out = lf.map_catch_up()
        self.assertEqual([], [m for m in out if map_ambient.is_join_run(map_id, m)])         # never from its beginning
        ca = [m for m in out if m[:1] == b"\xca"]
        self.assertLessEqual(len(ca), 1)
        s1, s2, s3 = ocean_ca.parse(ca[0]) if ca else ([], [], [])
        self.assertEqual(([], []), (s2, s3))
        return {name: (key, round(at)) for key, _slot, name, at, _f in s1}

    def test_bio_lab_train_goes_on_from_where_it_is(self):
        # official: 37.3 s into the run = 1120.4
        self.play(1015, 37.35)
        key, at = self.tracks(1015)["run_ani_train_anima1"]
        self.assertEqual("00b069648300d184", key)
        self.assertAlmostEqual(1120, at, delta=3)
        self.now, _ = 1000.0, self.play(1015, 110)                                            # it left at 106 s, comes again at 121
        self.assertEqual({}, self.tracks(1015))

    def test_titan_rocket_whose_finish_comes_with_the_next_start(self):
        self.play(1001, 73.3 + 55.7)
        self.assertAlmostEqual(1671, self.tracks(1001)["run_ani_t_m01ma1"][1], delta=6)

    def test_both_station_trains(self):
        self.play(1024, 6.9 + 6.8)
        got = self.tracks(1024)
        self.assertEqual({"run_ani_train_anima1", "run_ani_train_ani2ma2"}, set(got))
        self.assertAlmostEqual(119, got["run_ani_train_anima1"][1], delta=3)
        self.play(1024, 30)
        self.assertEqual({}, self.tracks(1024))

    def test_off_unless_set(self):
        self.ms = {"map_anims": False, "catch_up_skip_cycled": True}
        self.play(1015, 37.35)
        out = lf.map_catch_up()
        self.assertFalse([m for m in out if m[:1] == b"\xca"])
        self.assertTrue([m for m in out if map_ambient.is_join_run(1015, m)])

    def test_a_lift_that_arrived_comes_with_its_move(self):
        self.map = 1014
        go, there = ev(b"mov_obj_lift", 5, 100, 0), ev(b"fin_mov_lift", 5, 4000, 1)
        lf._note_map_events([go, there])
        self.assertEqual([there], lf.map_catch_up())
        self.ms["join_moves"] = True
        self.assertEqual([go, there], lf.map_catch_up())
        back = ev(b"mov_obj_lift", 5, 4000, 1)
        lf._note_map_events([back])
        self.assertEqual([back], lf.map_catch_up())                                           # on its way: the move alone


if __name__ == "__main__":
    unittest.main()
