# SPDX-License-Identifier: AGPL-3.0-only
"""A late joiner gets the latest event of each moved map object (Oct 26: Outpost's turbine stood for them, fallen for the others)."""
import struct
import unittest
from unittest import mock

from sightline_dev import login_flow as lf


def no_anims(case):
    """The map's animated objects aren't these tests' business: their state
    for whatever map and live time other tests left (map_anims.join_state)
    came in too, in the shared repo's CI (Nov 11)."""
    p = mock.patch.object(lf.map_anims, "join_state", lambda *a, **k: [])
    p.start()
    case.addCleanup(p.stop)


def ev(name: bytes, obj: int, t: int = 0, flag: int = 0) -> bytes:
    body = struct.pack("<IQ", 7, obj) + bytes(5) + struct.pack("<IB", t, flag) + bytes(8)
    return b"\x98" + bytes([len(name)]) + name + body


class CatchUp(unittest.TestCase):
    def setUp(self):
        no_anims(self)
        lf._MAP_OBJ_EVENTS.clear()
        self.addCleanup(lf._MAP_OBJ_EVENTS.clear)

    def test_latest_per_object_part(self):
        lf._note_map_events([ev(b"run_ani_turbine_fall", 0x55, 100, 0)])
        lf._note_map_events([ev(b"fin_ani_turbine_fall", 0x55, 900, 1),
                             ev(b"mov_obj_barge_mo1", 0x66, 50, 0),
                             ev(b"main_barge", 0x66, 50, 0),               # no state of its own
                             ev(b"check_dom_a", 0x77)])                     # a mode's, not the map's
        out = lf.map_catch_up()
        self.assertEqual(out, [ev(b"run_ani_turbine_fall", 0x55, 100, 0), ev(b"fin_ani_turbine_fall", 0x55, 900, 1),
                               ev(b"mov_obj_barge_mo1", 0x66, 50, 0)])
        lf._note_map_events([ev(b"fin_mov_barge_mo1", 0x66, 700, 1)])
        self.assertEqual(lf.map_catch_up()[-1], ev(b"fin_mov_barge_mo1", 0x66, 700, 1))
        self.assertEqual(len(lf.map_catch_up()), 3)

    def test_an_animation_gets_its_start_and_finish(self):
        # Oct 28, a player: Tower's turning centre, a toggle (the
        # finish's flag 1, 0, 1, ... official). The finish alone left a late
        # joiner's centre the other way round until the next F press.
        run, fin = b"run_ani_tr_ani_01ma1", b"fin_ani_tr_ani_01ma1"
        lf._note_map_events([ev(run, 0x77, 0, 0)])
        lf._note_map_events([ev(fin, 0x77, 5000, 1)])
        lf._note_map_events([ev(run, 0x77, 5000, 1)])
        lf._note_map_events([ev(fin, 0x77, 11000, 0)])
        self.assertEqual(lf.map_catch_up(), [ev(run, 0x77, 5000, 1), ev(fin, 0x77, 11000, 0)])
        lf._note_map_events([ev(run, 0x77, 11000, 0)])            # turning as they join
        self.assertEqual(lf.map_catch_up(), [ev(fin, 0x77, 11000, 0), ev(run, 0x77, 11000, 0)])

    def test_switches_go_too_the_last_one_last(self):
        # Oct 29, a player (Ironwork): what a press switched on or off, so a
        # late joiner's panels show their F prompt as everyone else's do
        b1_off, b2_on = b"on_off_button_1on1", b"on_off_button_1fon1"
        b2_off, b1_on = b"on_off_button_2on1", b"on_off_button_2fon1"
        lf._note_map_events([ev(b1_off, 0x10)])
        lf._note_map_events([ev(b2_on, 0x11)])
        lf._note_map_events([ev(b2_off, 0x12)])
        lf._note_map_events([ev(b1_on, 0x13)])
        lf._note_map_events([ev(b1_off, 0x10)])                     # button 1 pressed again
        self.assertEqual(lf.map_catch_up(), [ev(b2_on, 0x11), ev(b2_off, 0x12), ev(b1_on, 0x13), ev(b1_off, 0x10)])

    def test_broadcast_notes_them(self):
        saved = dict(lf.matchstate.MATCH.players)
        lf.matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved)))
        lf._broadcast([ev(b"fin_ani_fence_a01ma1", 0x99, 5, 1)])
        self.assertEqual(len(lf.map_catch_up()), 1)


if __name__ == "__main__":
    unittest.main()


class DamButtons(unittest.TestCase):
    """Oct 30 (a player, Dam): a report. Raising a gate switches its raise button off and its
    lower button on (TriggerObject c4); a late joiner's game kept the round
    start's buttons, so once a gate was up it could neither be lowered nor
    raised again from that game."""

    def setUp(self):
        no_anims(self)
        lf._MAP_OBJ_EVENTS.clear()
        self.addCleanup(lf._MAP_OBJ_EVENTS.clear)
        from unittest import mock
        p = mock.patch.object(lf, "current_map", lambda: 1009)
        p.start()
        self.addCleanup(p.stop)

    def test_the_chains_c4_buttons_are_known(self):
        objs = lf.map_triggers.c4_objects(1009)
        self.assertIn(bytes.fromhex("1bb991c40418a4a4"), objs)      # gate 1, raise
        self.assertIn(bytes.fromhex("1cb991c40418a4a4"), objs)      # gate 1, lower
        self.assertEqual(lf.map_triggers.c4_objects(1004), frozenset())

    def test_a_late_joiner_gets_the_buttons_as_they_are(self):
        off_raise = bytes.fromhex("c41bb991c40418a4a4" + "06" + "00" * 28)
        on_lower = bytes.fromhex("c41cb991c40418a4a4" + "06" + "00" * 27 + "01")
        zone = bytes.fromhex("c4000000403e8254" + "00" * 31)        # a Secure Point zone: not the map's
        lf._note_map_events([off_raise])
        lf._note_map_events([on_lower, zone])
        self.assertEqual(lf.map_catch_up(), [off_raise, on_lower])
        on_raise = bytes.fromhex("c41bb991c40418a4a4" + "06" + "00" * 27 + "01")
        lf._note_map_events([on_raise])                               # lowered again: raise is back on
        self.assertEqual(lf.map_catch_up(), [on_lower, on_raise])


class ScpZoneForLateJoiners(unittest.TestCase):
    """Oct 31, a player: after a late join the current round's Secure
    Point zone wasn't on the map or minimap. The catch-up (sent once the
    joiner's game runs) carries the zone again."""

    def setUp(self):
        no_anims(self)
        from sightline_dev import scp, bots
        self.scp = scp
        self._lock = lf._scp_lock
        self._lock.acquire()
        self.addCleanup(self._lock.release)
        lf._MAP_OBJ_EVENTS.clear()
        self.addCleanup(lf._MAP_OBJ_EVENTS.clear)
        self.addCleanup(scp.reset)
        bots._STATE["bots"] = {}
        scp.start_match(1006, now=1000.0)
        scp.S["phase"] = "live"
        scp._gen_zone(1021.0)

    def test_the_live_zone_comes_with_the_catch_up(self):
        site = self.scp.S["site"]
        out = lf.map_catch_up()
        on = self.scp.OBJECTS[site]
        lit = [m for m in out if m[:1] == b"\xc4" and m[2:2 + len(on)] == on and m[-5:-1] == b"\x01\0\0\0"]
        self.assertTrue(lit)
        self.assertIn(self.scp.markers(self.scp.EFF[site]), out)

    def test_nothing_without_secure_point(self):
        self.scp.reset()
        self.assertEqual(lf.map_catch_up(), [])
