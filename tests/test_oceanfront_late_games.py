# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's script runs once: the ship docks at the round start, the
gates open 27 s in and the bridges come down at 36 and 48 s, taking their
blockers with them. Only the first player to move had seen it start; the
others' games were still loading the map, so the gates and bridges never
moved for them (Oct 27). A game that comes in later now
gets everything the script has played, in order."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import map_ambient as ma  # noqa: E402

OCEANFRONT = 1007
TITAN = 1001


def names(msgs):
    return [m[2:2 + m[1]].decode("latin1") for m in msgs if m[:1] == b"\x98"]


class OneOffScript(unittest.TestCase):
    def setUp(self):
        ma.reset(OCEANFRONT)
        lf._MAP_OBJ_EVENTS.clear()
        self.addCleanup(lf._MAP_OBJ_EVENTS.clear)
        self.addCleanup(ma.reset, None)
        self.sent = []

    def tick(self, live_at, now, mp=OCEANFRONT):
        return ma.tick(mp, live_at, self.sent.extend, now)

    def test_oceanfront_runs_once_titan_cycles(self):
        self.assertTrue(ma.one_off(OCEANFRONT))
        self.assertFalse(ma.one_off(TITAN))
        self.assertFalse(ma.one_off(999))

    def test_a_late_game_gets_the_start_and_the_gates(self):
        self.tick(100.0, 100.05)
        self.assertIn("start_wait_gate_ani1", names(self.sent))
        self.assertEqual(names(ma.history(OCEANFRONT)), names(self.sent))
        self.tick(100.0, 160.0)                 # past the gates (27 s) and both bridges (36, 48 s)
        hist = names(ma.history(OCEANFRONT))
        for want in ("run_ani_start_anima2", "start_wait_gate_ani1", "start_wait_br_ani1",
                     "mov_obj_gate_ani1mo1", "main_gate_ani1", "fin_mov_gate_ani1mo1",
                     "main_br_ani1", "main_br_ani2", "main_br_bl_1off", "on_off_br_bl_1offon1"):
            self.assertIn(want, hist)
        # in the order they were played
        self.assertLess(hist.index("start_wait_gate_ani1"), hist.index("main_gate_ani1"))
        self.assertLess(hist.index("main_gate_ani1"), hist.index("main_br_ani1"))
        self.assertLess(hist.index("mov_obj_gate_ani1mo1"), hist.index("fin_mov_gate_ani1mo1"))
        self.assertEqual(len(hist), len(set(hist)))             # each once

    def test_catch_up_sends_the_history_then_other_objects_once(self):
        saved = dict(lf.matchstate.MATCH.players)
        lf.matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved)))
        real_map = lf.current_map
        lf.current_map = lambda: OCEANFRONT
        self.addCleanup(setattr, lf, "current_map", real_map)
        ma.tick(OCEANFRONT, 100.0, lf._broadcast, 100.05)
        ma.tick(OCEANFRONT, 100.0, lf._broadcast, 140.0)
        door = b"\x98" + bytes([len(b"run_ani_door_x")]) + b"run_ani_door_x" + bytes(4) + b"\x01" * 8 + bytes(30)
        lf._broadcast([door])                          # a player's trigger (map_triggers)
        out = lf.map_catch_up()
        n = names(out)
        self.assertEqual(n[0], names(ma.history(OCEANFRONT))[0])
        self.assertIn("main_gate_ani1", n)
        self.assertEqual(n[-1], "run_ani_door_x")
        self.assertEqual(len(out), len(set(out)))      # the moved objects aren't sent twice

    def test_with_the_join_ca_the_ship_and_crane_events_stay_out(self):
        # Dec 14, again (a player): the CA docks the ship for the joiner; the round start's
        # run_ani_start_anima2 after it sailed it in again from the sea, its docked collision already there
        saved = dict(lf.matchstate.MATCH.players)
        lf.matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved)))
        real_map, real_settings = lf.current_map, lf.match_settings
        lf.current_map = lambda: OCEANFRONT
        self.addCleanup(setattr, lf, "current_map", real_map)
        live = lf.bots._STATE.get("live_at")
        self.addCleanup(lf.bots._STATE.__setitem__, "live_at", live)
        lf.bots._STATE["live_at"] = 100.0
        ma.tick(OCEANFRONT, 100.0, lf._broadcast, 100.05)
        ma.tick(OCEANFRONT, 100.0, lf._broadcast, 160.0)
        lf.match_settings = lambda: dict(real_settings(), ocean_join_ca=True, map_anims=False)
        self.addCleanup(setattr, lf, "match_settings", real_settings)
        self.addCleanup(lf._OCEAN_CA_AT.pop, 7, None)
        lf._OCEAN_CA_AT[7] = (lf._MATCH_SERIAL.get("n", 0), 55.0)      # this player got one, 55 s in
        # (Dec 22) one who got none (loading since before the round, or a bomb mode) needs those events: no ship else
        self.assertIn("run_ani_start_anima2", names(lf.map_catch_up(8)))
        n = names(lf.map_catch_up(7))
        for gone in ("run_ani_start_anima2", "run_ani_start_ani2ma1", "main_start_ani", "main_start_ani2",
                     "act_trg_start_aniat1"):
            self.assertNotIn(gone, n)
        for kept in ("start_wait_gate_ani1", "main_gate_ani1", "main_br_ani1", "on_off_br_bl_1offon1"):
            self.assertIn(kept, n)
        # without the CA (the setting off) the joiner still gets the ship's start, as before
        lf.match_settings = lambda: dict(real_settings(), ocean_join_ca=False, map_anims=False)
        self.assertIn("run_ani_start_anima2", names(lf.map_catch_up()))

    def test_long_stall_on_a_one_off_map_still_plays_everything(self):
        self.tick(100.0, 100.05)
        self.tick(100.0, 200.0)              # nothing went for 100 s (a stall, or nobody's game ticking)
        n = names(self.sent)
        self.assertIn("main_gate_ani1", n)
        self.assertIn("main_br_ani2", n)

    def test_first_seen_late_plays_from_the_start(self):
        self.tick(100.0, 150.0)
        n = names(self.sent)
        self.assertIn("start_wait_gate_ani1", n)
        self.assertIn("main_br_ani1", n)

    def test_looping_maps_keep_no_history(self):
        ma.reset(TITAN)
        self.tick(100.0, 100.05, TITAN)
        self.tick(100.0, 200.0, TITAN)
        self.assertTrue(self.sent)
        self.assertEqual(ma.history(TITAN), [])

    def test_new_match_forgets_it(self):
        self.tick(100.0, 140.0)
        self.assertTrue(ma.history(OCEANFRONT))
        ma.reset(OCEANFRONT)
        self.assertEqual(ma.history(OCEANFRONT), [])


if __name__ == "__main__":
    unittest.main()


class CyclingScriptsOneTimeEvents(unittest.TestCase):
    """Oct 30 (players): Outpost's storm (the fan coming down,
    the boom, the wall) showed only for players who were there when it
    happened. A later game gets the events the script plays only once."""

    def tearDown(self):
        ma.reset(None)

    def test_outpost_storm_reaches_a_late_game(self):
        ma.reset(1011)
        sent = []
        for t in range(0, 560):
            ma.tick(1011, 100.0, sent.extend, 100.0 + t)
        hist = ma.history(1011)
        hn = names(hist)
        self.assertIn("main_storm_on", hn)
        self.assertTrue(set(hn) <= set(names(sent)))
        self.assertEqual(len(hn), len(set(hn)))
        once = ma.once_keys(1011)
        self.assertTrue(all(ma._key(p) in once for p in hist))
        self.assertLess(len(hist), len(sent) // 4)       # not the cycling part

    def test_station_has_nothing_one_time(self):
        ma.reset(1024)
        sent = []
        for t in range(0, 120):
            ma.tick(1024, 100.0, sent.extend, 100.0 + t)
        self.assertTrue(sent)
        self.assertEqual(ma.history(1024), [])
