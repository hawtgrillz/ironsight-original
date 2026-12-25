# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront joined after the ship docked (Dec 17, the main server, joined past 5 minutes).

The join CA places the docked ship's parts, gates, bridges, rails and floor where they end up (S2). The catch-up then
played the round's own events of them again from the round start (map_ambient.history: mov_obj_gate_ani...,
br_ani..., floor_ani...), which ran them back through their moves in the joiner's game while the collision stayed
docked. The official server sent the CA and then only what happened after it (75.rep, joined 109 s in: six events in
its first 20 s, all of them the minimap's mini_off4 at 124 s). Now a joiner whose CA placed the docked parts gets
none of the tape's events from before the CA, only those after it, and the map's other events as before."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import map_ambient as ma  # noqa: E402
from sightline_dev import ocean_ca  # noqa: E402

OCEANFRONT = 1007
AID = 4242
DOOR = b"\x98" + bytes([len(b"run_ani_door_x")]) + b"run_ani_door_x" + bytes(4) + b"\x01" * 8 + bytes(30)


def names(msgs):
    return [m[2:2 + m[1]].decode("latin1") for m in msgs if m[:1] == b"\x98"]


class JoinAfterDocking(unittest.TestCase):
    def setUp(self):
        ma.reset(OCEANFRONT)
        lf._MAP_OBJ_EVENTS.clear()
        self.addCleanup(lf._MAP_OBJ_EVENTS.clear)
        self.addCleanup(ma.reset, None)
        self.addCleanup(lf._OCEAN_CA_AT.pop, AID, None)
        saved = dict(lf.matchstate.MATCH.players)
        lf.matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved)))
        real_map, real_settings = lf.current_map, lf.match_settings
        lf.current_map = lambda: OCEANFRONT
        self.addCleanup(setattr, lf, "current_map", real_map)
        self.settings = dict(real_settings(), ocean_join_ca=True, map_anims=False, scp_catch_up=False)
        lf.match_settings = lambda: self.settings
        self.addCleanup(setattr, lf, "match_settings", real_settings)
        live = lf.bots._STATE.get("live_at")
        self.addCleanup(lf.bots._STATE.__setitem__, "live_at", live)

    def play(self, seconds):
        """The round's tape played `seconds` far, live_at set as a real round's (time.monotonic)."""
        now = time.monotonic()
        live_at = now - seconds
        lf.bots._STATE["live_at"] = live_at
        ma.tick(OCEANFRONT, live_at, lf._broadcast, live_at + 0.05)
        ma.tick(OCEANFRONT, live_at, lf._broadcast, now)
        lf._broadcast([DOOR])                     # an event that isn't the tape's (a player's press)

    def joined(self, ca_s):
        lf._OCEAN_CA_AT[AID] = (lf._MATCH_SERIAL.get("n", 0), ca_s)

    def test_past_five_minutes_no_round_history(self):
        self.play(300.0)
        self.joined(299.0)
        n = names(lf.map_catch_up(AID))
        tape = {ma._key(bytes.fromhex(h)) for _ms, h in (ma.DATA.get(str(OCEANFRONT)) or {}).get("events")}
        self.assertFalse([m for m in lf.map_catch_up(AID) if ma._key(m) in tape])
        for gone in ("mov_obj_gate_ani1mo1", "main_gate_ani1", "main_br_ani1", "mov_obj_floor_animo1",
                     "on_off_br_bl_1offon1", "run_ani_start_anima2"):
            self.assertNotIn(gone, n)
        self.assertEqual(n, ["run_ani_door_x"])            # the map's other events still go

    def test_between_docking_and_the_crane_only_what_came_after_the_ca(self):
        self.play(130.0)
        self.joined(120.0)                                  # the CA at 120 s; mini_off4's events at 124 s
        n = names(lf.map_catch_up(AID))
        self.assertIn("on_off_mini_off4on1", n)
        for gone in ("main_gate_ani1", "main_br_ani2", "mov_obj_floor_animo1", "main_mini_off1"):
            self.assertNotIn(gone, n)

    def test_before_docking_as_before(self):
        self.play(60.0)
        self.joined(50.0)                                   # no docked parts in that CA: the gates' events go
        self.assertFalse(ocean_ca.placed_at(50.0))
        n = names(lf.map_catch_up(AID))
        self.assertIn("main_gate_ani1", n)
        self.assertIn("main_br_ani2", n)

    def test_no_ca_or_setting_off_as_before(self):
        self.play(300.0)
        self.assertIn("main_gate_ani1", names(lf.map_catch_up(AID)))        # no CA recorded for this player
        self.assertIn("main_gate_ani1", names(lf.map_catch_up()))
        self.joined(299.0)
        self.settings["ocean_join_settled"] = False
        self.assertIn("main_gate_ani1", names(lf.map_catch_up(AID)))

    def test_a_ca_of_an_earlier_match_doesnt_count(self):
        self.play(300.0)
        lf._OCEAN_CA_AT[AID] = (lf._MATCH_SERIAL.get("n", 0) - 1, 299.0)
        self.assertIn("main_gate_ani1", names(lf.map_catch_up(AID)))

    def test_the_join_ca_is_noted_for_the_player(self):
        self.play(300.0)
        ca = lf._ocean_join_ca(1, AID)                      # Team Deathmatch
        self.assertTrue(ca)
        serial, at = lf._OCEAN_CA_AT[AID]
        self.assertEqual(serial, lf._MATCH_SERIAL.get("n", 0))
        self.assertAlmostEqual(at, 300.0, delta=2.0)
        self.assertTrue(ocean_ca.placed_at(at))
        lf._OCEAN_CA_AT.pop(AID, None)
        self.assertEqual(lf._ocean_join_ca(5, AID), b"")    # Search and Destroy: no CA, nothing noted
        self.assertNotIn(AID, lf._OCEAN_CA_AT)

    def late(self, ca_s, load_s, mode=1):
        """A join ca_s into the round whose game is in at load_s: (its CA parsed, the names of its catch-up)."""
        ma.reset(OCEANFRONT)
        lf._MAP_OBJ_EVENTS.clear()
        lf._OCEAN_CA_AT.pop(AID, None)
        lf.bots._STATE["live_at"] = time.monotonic() - ca_s
        ca = lf._ocean_join_ca(mode, AID)
        self.play(load_s)
        return (ocean_ca.parse(ca) if ca else None), names(lf.map_catch_up(AID))

    def check(self, ca_s, load_s):
        """Everything on the map is where it is for the players already in: placed or running in the CA, or moved by
        an event the catch-up has. Events while the game loads are lost to it."""
        (s1, s2, s3), got = self.late(ca_s, load_s)
        runs = {x[2]: x[3] / ocean_ca.FRAMES_PER_SECOND for x in s1 if x[2]}
        for run, placed, end in (("start_anima2", "0000009ba6915160", 72.98), ("start_ani2ma1", "00d2006403108293", 185.02)):
            self.assertNotIn("run_ani_" + run, got)                         # never sails in again
            if ca_s < end:
                self.assertAlmostEqual(runs["run_ani_" + run], ca_s, delta=1)
                self.assertEqual("fin_ani_" + run in got, load_s >= end + 0.1, (ca_s, load_s, run))
            elif self.settings.get("ocean_join_ended_runs", True):          # ended: the run at its end, no S2 record
                self.assertTrue(end - 0.2 < runs["run_ani_" + run] < end, (ca_s, run, runs))
                self.assertNotIn(placed, {k for k, _ in s2})
            else:
                self.assertNotIn("run_ani_" + run, runs)
                self.assertIn(placed, {k for k, _ in s2})
        parts = [(ms / 1000.0, bytes.fromhex(h)) for ms, h in ma.DATA[str(OCEANFRONT)]["events"]]
        want = {n for t, b in parts if t <= load_s - 0.1
                for n in names([b]) if n.startswith(("mov_obj_", "fin_mov_", "on_off_"))}
        if ocean_ca.placed_at(ca_s):                                         # all placed: nothing of it again
            records = 14 if self.settings.get("ocean_join_ended_runs", True) else 16 if ca_s >= 185.02 else 15
            self.assertEqual(len(s2), records)
            self.assertFalse([n for n in got if n.startswith("mov_obj_")])
            self.assertEqual(len(s3), 12)                                    # the blockers too
        else:
            self.assertEqual(want - set(got), set(), (ca_s, load_s))

    def test_joins_at_one_five_and_nine_minutes(self):
        for ca_s, load_s in ((20, 35), (60, 70), (60, 85), (72, 100), (75, 90), (120, 140), (175, 200), (300, 320),
                             (540, 565)):
            with self.subTest(ca=ca_s, load=load_s):
                self.check(ca_s, load_s)

    def test_the_official_records_of_ended_runs_with_the_setting_off(self):
        self.settings["ocean_join_ended_runs"] = False
        for ca_s, load_s in ((60, 85), (120, 140), (300, 320)):
            with self.subTest(ca=ca_s, load=load_s):
                self.check(ca_s, load_s)

    def test_a_bomb_mode_has_its_ship(self):
        ca, got = self.late(300, 320, mode=5)                                 # no CA there: the round's own events
        self.assertIsNone(ca)
        self.assertIn("run_ani_start_anima2", got)
        self.assertIn("main_gate_ani1", got)
        self.settings["ocean_join_ca_bomb"] = True
        (_s1, s2, s3), got = self.late(300, 320, mode=5)
        self.assertEqual(len(s2), 14)
        self.assertEqual(len(s3), 6)                                          # not the bomb sites' states
        self.assertNotIn("run_ani_start_anima2", got)

    def test_the_catch_up_call_passes_the_player(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "login_flow.py")).read()
        self.assertIn("_push_tcp(me, map_catch_up(me.account_id))", src)
        self.assertIn("_ocean_join_ca(mode, account_id)", src)


if __name__ == "__main__":
    unittest.main()
