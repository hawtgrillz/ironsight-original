# SPDX-License-Identifier: AGPL-3.0-only
"""Animated map objects kept in step: AllAnimationInfo cb (an earlier decision,
sightline_dev/map_anims.py)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import map_anims as ma  # noqa: E402


def entries(m: bytes):
    body = m[1:]
    return [(body[o:o + 8].hex(), body[o + 8], struct.unpack_from("<f", body, o + 9)[0])
            for o in range(0, len(body), 13)]


class Clock(unittest.TestCase):
    def test_the_loops(self):
        self.assertAlmostEqual(ma.value({"g": "wrap", "rate": 30, "L": 300}, 10.5), 15.0)
        self.assertAlmostEqual(ma.value({"g": "ping", "rate": 30, "L": 300}, 10.5), 285.0)    # on its way back
        self.assertAlmostEqual(ma.value({"g": "ping", "rate": 30, "L": 300}, 20.5), 15.0)
        self.assertAlmostEqual(ma.value({"g": "lin", "rate": 30, "L": 0}, 70.0), 2100.0)
        self.assertEqual(ma.value({"g": "const", "v": 3.5}, 99.0), 3.5)

    def test_the_message(self):
        objs = [{"id": "00f0755e77480483", "g": "ping", "rate": 30.0, "L": 300.0},
                {"id": "0000009ba6915160", "g": "lin", "rate": 30.0, "L": 0.0}]
        saved = dict(ma.DATA)
        self.addCleanup(lambda: (ma.DATA.clear(), ma.DATA.update(saved)))
        ma.DATA["1007"] = objs
        m = ma.msg(1007, 20.0)
        self.assertEqual(m[:1], b"\xcb")
        self.assertEqual(len(m), 1 + 13 * 2)
        e = entries(m)
        self.assertEqual([(i, k) for i, k, _ in e], [("00f0755e77480483", 1), ("0000009ba6915160", 1)])
        self.assertAlmostEqual(e[0][2], 0.0, places=3)        # 600 frames: back at the start
        self.assertAlmostEqual(e[1][2], 600.0, places=3)
        self.assertTrue(all(v == 0.0 for _, _, v in entries(ma.msg(1007, 0.0))))     # the round start
        self.assertIsNone(ma.msg(999999, 5.0))

    def test_every_map_in_the_data_builds(self):
        for mp, objs in ma.DATA.items():
            m = ma.msg(mp, 123.4)
            clocked = [o for o in objs if o["g"] != "since"]      # event-timed ones: only while they play
            self.assertEqual(len(m), 1 + 13 * len(clocked), mp)
            for o in objs:
                self.assertEqual(len(bytes.fromhex(o["id"])), 8)
                self.assertIn(o["g"], ("lin", "wrap", "ping", "const", "since"))


class BioLabTrain(unittest.TestCase):
    """Nov 10, a player: the train's time is the seconds since its latest run
    (run_ani_train_anima1) x 30, as the official cb, and it is left out
    between runs; it was 30 x the seconds since the round start, past the
    end of its animation from the second run on."""
    TRAIN = "00b069648300d184"
    RUN = b"\x98\x14run_ani_train_anima1" + bytes(20)

    def setUp(self):
        saved = dict(ma._S)
        self.addCleanup(lambda: (ma._S.clear(), ma._S.update(saved)))
        ma.reset(1015)

    def train(self, m):
        return {i: v for i, _k, v in entries(m)}.get(self.TRAIN) if m else None

    def test_from_each_run(self):
        self.assertEqual(next(o for o in ma.objects(1015) if o["id"] == self.TRAIN)["g"], "since")
        self.assertIsNone(self.train(ma.msg(1015, 50.0, 1050.0)))           # no run yet: left out
        ma.on_sent(1015, [self.RUN, b"\x98\x0emain_train_ani"], 1000.0)
        self.assertAlmostEqual(self.train(ma.msg(1015, 10.0, 1010.0)), 300.0, places=2)
        self.assertAlmostEqual(self.train(ma.msg(1015, 100.0, 1100.0)), 3000.0, places=2)
        self.assertIsNone(self.train(ma.msg(1015, 110.0, 1110.0)))          # waiting for the next run
        self.assertIsNotNone(ma.msg(1015, 110.0, 1110.0))                   # the map's other objects still go
        ma.on_sent(1015, [self.RUN], 1121.0)                                # the next run starts it again
        self.assertAlmostEqual(self.train(ma.msg(1015, 455.0, 1131.0)), 300.0, places=2)

    def test_tick_and_late_join_use_it(self):
        sent = []
        ma.on_sent(1015, [self.RUN], 1000.0)
        ma.tick(1015, 1000.0, sent.extend, 1000.05)
        ma.tick(1015, 1000.0, sent.extend, 1090.0)
        self.assertAlmostEqual(self.train(sent[-1]), 2700.0, places=1)
        self.assertAlmostEqual(self.train(ma.join_state(1015, 1000.0, 1030.0)[0]), 900.0, places=1)
        ma.reset(1015)                                                       # a new match: forgotten
        self.assertIsNone(self.train(ma.msg(1015, 30.0, 1030.0)))


class OutpostTurbines(unittest.TestCase):
    """Nov 10, a player: the same rule elsewhere. Outpost's turbines run their
    start animation from run_ani_t_pro01ma1 / t_pro02ma1 (170 s, no loop),
    then a looped spin the map starts itself: sent only for the first."""
    TURBINES = ("0000009b463ad163", "0000009c463ad163")
    START = [b"\x98\x12run_ani_t_pro01ma1", b"\x98\x12run_ani_t_pro02ma1"]

    def setUp(self):
        saved = dict(ma._S)
        self.addCleanup(lambda: (ma._S.clear(), ma._S.update(saved)))
        ma.reset(1011)

    def values(self, m):
        d = {i: v for i, _k, v in entries(m)} if m else {}
        return [d.get(t) for t in self.TURBINES]

    def test_from_their_start_then_left_alone(self):
        for t in self.TURBINES:
            self.assertEqual(next(o for o in ma.objects(1011) if o["id"] == t)["g"], "since")
        ma.on_sent(1011, self.START, 1000.0)
        self.assertEqual([round(v, 1) for v in self.values(ma.msg(1011, 10.0, 1010.0))], [300.0, 300.0])
        self.assertEqual([round(v, 1) for v in self.values(ma.msg(1011, 160.0, 1160.0))], [4800.0, 4800.0])
        # official: 4,809 at 160 s, then 9 for the looped spin at 170.3 s, then nothing from 180 s
        self.assertEqual(self.values(ma.msg(1011, 180.0, 1180.0)), [None, None])
        self.assertEqual(self.values(ma.msg(1011, 350.0, 1350.0)), [None, None])     # never started over


class Tick(unittest.TestCase):
    def setUp(self):
        saved = dict(ma._S)
        self.addCleanup(lambda: (ma._S.clear(), ma._S.update(saved)))
        data = dict(ma.DATA)
        self.addCleanup(lambda: (ma.DATA.clear(), ma.DATA.update(data)))
        ma.DATA["1007"] = [{"id": "00f0755e77480483", "g": "wrap", "rate": 30.0, "L": 300.0}]
        ma.reset(1007)
        self.sent = []

    def send(self, msgs):
        self.sent += msgs

    def test_round_start_then_every_ten_seconds(self):
        self.assertEqual(ma.tick(1007, None, self.send, 5.0), 0)          # not live yet
        self.assertEqual(ma.tick(1007, 100.0, self.send, 99.0), 0)        # counting down
        self.assertEqual(ma.tick(1007, 100.0, self.send, 100.1), 1)       # the start: all 0
        self.assertEqual(entries(self.sent[-1])[0][2], 0.0)
        self.assertEqual(ma.tick(1007, 100.0, self.send, 105.0), 0)
        self.assertEqual(ma.tick(1007, 100.0, self.send, 110.2), 1)
        self.assertAlmostEqual(entries(self.sent[-1])[0][2], 0.0, places=3)   # 300 frames = one loop
        self.assertEqual(ma.tick(1007, 100.0, self.send, 110.9), 0)       # once per 10 s
        self.assertEqual(ma.tick(1007, 100.0, self.send, 145.0), 1)       # late: the latest one only
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(ma.tick(1007, 200.0, self.send, 200.5), 1)       # a new round starts over
        self.assertEqual(entries(self.sent[-1])[0][2], 0.0)

    def test_a_map_without_objects_sends_nothing(self):
        self.assertEqual(ma.tick(1023, 100.0, self.send, 130.0), 0)
        self.assertEqual(self.sent, [])

    def test_a_late_joiner_gets_the_time_now(self):
        out = ma.join_state(1007, 100.0, 105.0)
        self.assertAlmostEqual(entries(out[0])[0][2], 150.0, places=3)
        self.assertEqual(ma.join_state(1007, None, 105.0), [])


REPLAYS = "recordings"


@unittest.skipUnless(os.path.isdir(REPLAYS), "needs the official recordings")
class AgainstTheOfficialServer(unittest.TestCase):
    """Oceanfront: our values against the official cb's in the first 40 s
    (later the official clock drifted ~0.25 %, ours doesn't)."""

    def test_oceanfront(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import protocol_diff
        import repindex
        db = repindex.load()["files"]
        files = [p for p in repindex.files(op=0xcb) if db[p]["map"] == "map01007"][:3]
        if not files:
            self.skipTest("no Oceanfront recording")
        ours = {o["id"]: o for o in ma.objects(1007)}
        checked = 0
        for f in files:
            recs = list(protocol_diff.rep_records(f))
            cbs = [(t, q) for k, t, q in recs if k == 0 and q[:1] == b"\xcb"]
            t0 = next((t for t, q in cbs if all(v == 0.0 for _, _, v in entries(q))), None)
            if t0 is None:
                continue
            for t, q in cbs:
                sec = (t - t0) / 1000.0
                if not 0.5 < sec < 41:
                    continue
                for oid, kind, v in entries(q):
                    o = ours.get(oid)
                    if o is None or kind != 1:
                        continue
                    mine = ma.value(o, sec)
                    e = abs(mine - v)
                    if o["g"] == "wrap":
                        e = min(e, abs(o["L"] - e))
                    self.assertLess(e, 3.0, (f, oid, sec, mine, v))
                    checked += 1
        self.assertGreater(checked, 20)


class OceanfrontShip(unittest.TestCase):
    """Nov 11: the ship's and the crane's runs are sent while they
    play (73 s / 185 s from their run_ani), then left out, as official."""
    SHIP, CRANE = "0000009ba6915160", "00d2006403108293"

    def setUp(self):
        saved = dict(ma._S)
        self.addCleanup(lambda: (ma._S.clear(), ma._S.update(saved)))
        ma.reset(1007)

    def test_left_out_after_their_runs(self):
        ma.on_sent(1007, [b"\x98\x14run_ani_start_anima2", b"\x98\x15run_ani_start_ani2ma1"], 1000.0)
        at = lambda s: {i: v for i, _k, v in entries(ma.msg(1007, s, 1000.0 + s))}
        self.assertAlmostEqual(at(70.0)[self.SHIP], 2100.0, places=1)
        self.assertAlmostEqual(at(70.0)[self.CRANE], 2100.0, places=1)
        self.assertNotIn(self.SHIP, at(80.0))
        self.assertAlmostEqual(at(180.0)[self.CRANE], 5400.0, places=1)
        self.assertNotIn(self.CRANE, at(190.0))
        self.assertIn("00f0755e77480483", at(190.0))                       # the loops go on


class PressMovedObjects(unittest.TestCase):
    """Nov 11 (lead): the cb's kind 0, a u32 of ms since the press
    moved the object (Discovery's cable cars, Skypark's gondola), only while
    it runs, behind map_anims_events."""
    B = "00000424b1048070"
    MOVE_B = b"\x98\x15mov_obj_cable_b_trmo1" + bytes(20)

    def setUp(self):
        saved, saved0 = dict(ma._S), dict(ma._S0)
        self.addCleanup(lambda: (ma._S.clear(), ma._S.update(saved), ma._S0.clear(), ma._S0.update(saved0)))
        ma.reset(1016)

    @staticmethod
    def kind0(m):
        body = m[1:]
        return {body[o:o + 8].hex(): (body[o + 8], struct.unpack_from("<I", body, o + 9)[0])
                for o in range(0, len(body), 13)}

    def test_off_by_default(self):
        ma._S0["on"] = False
        ma.on_sent(1016, [self.MOVE_B], 1000.0)
        self.assertIsNone(ma.msg(1016, 10.0, 1007.0))
        self.assertEqual(ma.objects(1016), [])

    def test_from_the_move_while_it_runs(self):
        ma._S0["on"] = True
        self.assertIsNone(ma.msg(1016, 10.0, 1007.0))                      # nothing moving: no cb
        ma.on_sent(1016, [b"\x98\x0fmain_cable_b_tr", self.MOVE_B], 1000.0)
        got = self.kind0(ma.msg(1016, 10.0, 1007.145))
        self.assertEqual(got, {self.B: (0, 7145)})                         # official: 0, 7145 ms
        self.assertEqual(self.kind0(ma.msg(1016, 30.0, 1027.9))[self.B][1], 27900)
        self.assertIsNone(ma.msg(1016, 40.0, 1028.5))                      # stopped: left out
        sent = []
        ma.tick(1016, 990.0, sent.extend, 1010.5)
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.kind0(sent[0])[self.B], (0, 10500))
        self.assertEqual(len(sent[0]), 14)                                 # cb + one 13-byte entry, as official


if __name__ == "__main__":
    unittest.main()
