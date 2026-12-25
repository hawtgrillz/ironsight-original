# SPDX-License-Identifier: AGPL-3.0-only
"""Doors that open when someone walks up (Biolab t_d1 / t_d3, Ironwork
iw_dr_*): 98 <door>_enter when the first character walks in, _leave when the
last one walks out (Oct 23)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import map_triggers as mt  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

BIOLAB = 1015
A, B = 0x11, 0x22          # entities
PA, PB = 0x6a197, 0x2b6ab6  # their player ids


def centre(door="t_d1"):
    x0, x1, y0, y1, z0, z1 = mt.ZONES[str(BIOLAB)][door]["box"]
    return ((x0 + x1) // 2, 21, (z0 + z1) // 2)


FAR = (0, 21, -6000)


def parse(p):
    n = p[1]
    name = p[2:2 + n].decode()
    body = p[2 + n:]
    return (name, struct.unpack_from("<I", body, 0)[0],
            struct.unpack_from("<I", body, mt.TIME_AT)[0], body[mt.FLAG_AT])


class Run:
    def __init__(self):
        self.sent, self.ms, self.t = [], 9_000_000, 100.0
        mt.reset(BIOLAB)

    def tick(self, occ, dt=0.1):
        self.t += dt
        self.ms += int(dt * 1000)
        mt.zones_tick(BIOLAB, occ, self.sent.extend, lambda: self.ms, self.t)

    def names(self):
        return [parse(p)[0] for p in self.sent]


class Zones(unittest.TestCase):
    def test_next_round_closes_a_door_left_open(self):
        # Nov 10: someone in the doorway when the round ended; the
        # next round's reset forgot them and the door stayed open for good
        r = Run()
        r.tick([(A, PA, centre())])
        self.assertEqual(r.names(), ["t_d1_enter"])
        mt.reset(BIOLAB, keep_doors=True)            # scp / snd: the next round
        r.tick([(A, PA, FAR)], dt=8.0)               # respawned elsewhere
        self.assertEqual(r.names(), ["t_d1_enter", "t_d1_leave"])
        self.assertEqual(parse(r.sent[1])[1], PA)
        r.tick([(A, PA, centre())], dt=3.0)          # and it works on from there
        self.assertEqual(r.names(), ["t_d1_enter", "t_d1_leave", "t_d1_enter"])

    def test_next_round_door_state_carries_on(self):
        r = Run()
        r.tick([(A, PA, centre())])
        t_enter = r.ms
        mt.reset(BIOLAB, keep_doors=True)
        r.tick([(A, PA, FAR)], dt=8.0)
        self.assertEqual(parse(r.sent[1])[2:], (t_enter, 1))

    def test_new_match_forgets_doors(self):
        r = Run()
        r.tick([(A, PA, centre())])
        mt.reset(BIOLAB)                             # a new match: the map loads closed
        r.tick([(A, PA, FAR)], dt=8.0)
        self.assertEqual(r.names(), ["t_d1_enter"])

    def test_other_map_next_round_forgets_doors(self):
        r = Run()
        r.tick([(A, PA, centre())])
        mt.reset(1008, keep_doors=True)
        mt.reset(BIOLAB, keep_doors=True)
        r.tick([(A, PA, FAR)], dt=8.0)
        self.assertEqual(r.names(), ["t_d1_enter"])

    def test_round_callers_keep_doors(self):
        import inspect
        from sightline_dev import login_flow, scp, snd
        for mod in (scp, snd):
            self.assertIn("login_flow.map_new_round", inspect.getsource(mod._next_round))
        self.assertIn("map_triggers.reset(mp, keep_doors=True)", inspect.getsource(login_flow.map_new_round))

    def test_biolab_doors_known(self):
        self.assertIn("t_d1", mt.ZONES[str(BIOLAB)])
        self.assertIn("t_d3", mt.ZONES[str(BIOLAB)])

    def test_first_in_last_out(self):
        r = Run()
        r.tick([(A, PA, FAR), (B, PB, FAR)])
        self.assertEqual(r.sent, [])
        r.tick([(A, PA, centre()), (B, PB, FAR)])
        r.tick([(A, PA, centre()), (B, PB, centre())])
        self.assertEqual(r.names(), ["t_d1_enter"])
        self.assertEqual(parse(r.sent[0])[1], PA)
        r.tick([(A, PA, FAR), (B, PB, centre())])
        self.assertEqual(r.names(), ["t_d1_enter"])     # B still in the doorway
        r.tick([(A, PA, FAR), (B, PB, FAR)])
        self.assertEqual(r.names(), ["t_d1_enter", "t_d1_leave"])
        self.assertEqual(parse(r.sent[1])[1], PB)

    def test_door_state_flips_with_time_of_last_event(self):
        r = Run()
        r.tick([(A, PA, centre())])
        t_enter = r.ms
        r.tick([(A, PA, FAR)], dt=1.5)
        r.tick([(A, PA, centre())], dt=5.0)
        events = [parse(p) for p in r.sent]
        self.assertEqual(events[0][2:], (0, 0))           # a fresh door
        self.assertEqual(events[1][2:], (t_enter, 1))     # the enter 1.5 s before
        self.assertEqual(events[2][2:], (t_enter + 1500, 0))

    def test_quick_pass_leaves_no_mark(self):
        r = Run()
        r.tick([(A, PA, centre())])
        t_enter = r.ms
        r.tick([(A, PA, FAR)], dt=1.0)
        r.tick([(A, PA, centre())], dt=5.0)     # in ...
        r.tick([(A, PA, FAR)], dt=0.2)          # ... and out again within 0.3 s
        events = [parse(p) for p in r.sent]
        self.assertEqual(events[2][2:], (t_enter + 1000, 0))
        self.assertEqual(events[3][2:], (t_enter + 1000, 0))   # the quick enter left no mark
        r.tick([(A, PA, centre())], dt=4.0)
        self.assertEqual(parse(r.sent[4])[2:], (t_enter + 6200, 1))

    def test_edge_hysteresis(self):
        r = Run()
        x0 = mt.ZONES[str(BIOLAB)]["t_d1"]["box"][0]
        _cx, y, cz = centre()
        r.tick([(A, PA, (x0 + 1, y, cz))])
        r.tick([(A, PA, (x0 - 5, y, cz))])       # wobbling on the edge
        r.tick([(A, PA, (x0 + 1, y, cz))])
        self.assertEqual(r.names(), ["t_d1_enter"])
        r.tick([(A, PA, (x0 - 40, y, cz))])
        self.assertEqual(r.names(), ["t_d1_enter", "t_d1_leave"])

    def test_tick_rate(self):
        r = Run()
        r.tick([(A, PA, centre())], dt=0.01)
        r.tick([(A, PA, FAR)], dt=0.01)
        self.assertEqual(len(r.sent), 1)          # second call too soon, ignored

    def test_other_maps_untouched(self):
        sent = []
        mt.reset(1019)
        mt.zones_tick(1019, [(A, PA, centre())], sent.extend, lambda: 1, 100.0)
        self.assertEqual(sent, [])

    def test_template_fields_kept(self):
        r = Run()
        r.tick([(A, PA, centre("t_d3"))])
        tpl = bytes.fromhex(mt.ZONES[str(BIOLAB)]["t_d3"]["enter"])
        out = r.sent[0]
        n = out[1]
        self.assertEqual(out[:2 + n], tpl[:2 + n])
        self.assertEqual(out[2 + n + 4:2 + n + mt.TIME_AT], tpl[2 + n + 4:2 + n + mt.TIME_AT])
        self.assertEqual(len(out), len(tpl))


class Restamp(unittest.TestCase):
    def test_door_time_on_recipient_clock(self):
        r = Run()
        r.tick([(A, PA, centre())])
        r.tick([(A, PA, FAR)], dt=1.0)
        leave = r.sent[1]
        lid = b"zone-test"
        lf._clock_ema[lid] = 2500.0
        try:
            out = lf._trigger_restamp(lid, leave)
        finally:
            lf._clock_ema.pop(lid, None)
        n = leave[1]
        t_in = struct.unpack_from("<I", leave, 2 + n + mt.TIME_AT)[0]
        t_out = struct.unpack_from("<I", out, 2 + n + mt.TIME_AT)[0]
        self.assertEqual(t_out, t_in + 2500 - lf.EVENT_CLOCK_LAG_MS)

    def test_timed_names(self):
        self.assertTrue(mt.timed(b"t_d1_enter"))
        self.assertTrue(mt.timed(b"iw_dr_03_leave"))
        self.assertTrue(mt.timed(b"fin_ani_x"))
        self.assertFalse(mt.timed(b"leave_user_dom_a"))


class Walkers(unittest.TestCase):
    """Nov 11, a player's report"""

    def setUp(self):
        from sightline_dev import drones
        self.dr = drones
        self.saved = (lf.current_map, lf._broadcast, lf.match_settings)
        self.sent = []
        self.settings = {}
        lf.current_map = lambda: BIOLAB
        lf._broadcast = self.sent.extend
        lf.match_settings = lambda: self.settings
        mt.reset(BIOLAB)
        self.obj = 0x7f0123
        self.driver = 0x5151
        lf.bots._PIDS[self.driver] = PA
        x, y, z = centre()
        with drones._lock:
            drones._OBJ[self.obj] = {"drone": next(iter(drones.WALKER_KINDS)), "called": True, "owner": self.driver,
                                     "last12": struct.pack("<3h3h", x, y, z, 0, 0, 0)}

    def tearDown(self):
        lf.current_map, lf._broadcast, lf.match_settings = self.saved
        with self.dr._lock:
            self.dr._OBJ.pop(self.obj, None)
        lf.bots._PIDS.pop(self.driver, None)
        mt.reset(BIOLAB)

    def tick(self):
        mt._S["zone_t"] = 0.0
        lf._zones_tick()

    def test_a_walker_opens_a_door_in_its_drivers_name(self):
        self.tick()
        self.assertEqual([parse(p)[:2] for p in self.sent], [("t_d1_enter", PA)])

    def test_a_walker_down_lets_it_close(self):
        self.tick()
        with self.dr._lock:
            self.dr._OBJ[self.obj]["destroyed"] = True
        self.tick()
        self.assertEqual([parse(p)[0] for p in self.sent], ["t_d1_enter", "t_d1_leave"])

    def test_setting_off(self):
        self.settings["doors_for_walkers"] = False
        self.tick()
        self.assertEqual(self.sent, [])

    def test_other_drones_dont(self):
        with self.dr._lock:
            self.dr._OBJ[self.obj]["drone"] = 7            # an Observer
        self.tick()
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
