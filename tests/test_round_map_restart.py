# SPDX-License-Identifier: AGPL-3.0-only
"""A round mode's next round starts the map over, as in the original ("round_map_restart", Dec 23; map_triggers.RUNS_ON)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import hazards, join_done, login_flow as lf, map_ambient, map_anims, map_triggers, ocean_ca, scp, snd  # noqa: E402

try:  # the round thread off: it pumps (and resets) the match state these tests set up by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

AID, T0 = 4245, 9000.0
DAM, STATION, IRONWORK, OCEAN, OUTPOST, TITAN, FARM = 1009, 1024, 1008, 1007, 1011, 1001, 1015


def ev(name, state=0):
    b = bytearray(42)
    b[join_done.FLAG_AT] = state
    return b"\x98" + bytes([len(name)]) + name.encode() + bytes(b)


def name(m):
    return m[2:2 + m[1]].decode("latin1") if m[:1] == b"\x98" else ""


class Rounds(unittest.TestCase):
    def setUp(self):
        self.now, self.map, self.sent, self.jobs = T0, DAM, [], []
        self.settings = {"round_map_restart": True, "join_done": True, "join_runs": True, "catch_up_skip_cycled": True}
        for p in (mock.patch.object(lf, "current_map", lambda: self.map),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "server_ms", lambda: int(self.now * 1000)),
                  mock.patch.object(lf, "_broadcast", self.send), mock.patch.object(lf, "_hazard_tick", lambda *a: None),
                  mock.patch.object(lf, "_schedule", lambda at, fn: self.jobs.append((at, len(self.jobs), fn))),
                  mock.patch.object(lf.time, "monotonic", lambda: self.now),
                  mock.patch.dict(lf._MAP_OBJ_EVENTS, clear=True), mock.patch.dict(lf._OCEAN_CA_AT, clear=True),
                  mock.patch.dict(map_ambient._S), mock.patch.dict(map_triggers._S), mock.patch.dict(map_anims._S),
                  mock.patch.dict(map_anims._S0), mock.patch.dict(hazards._S), mock.patch.dict(join_done._S, clear=True),
                  mock.patch.dict(snd.S, clear=True), mock.patch.dict(scp.S, clear=True),
                  mock.patch.dict(lf.bots._STATE, {"live_at": T0, "finished": False, "bots": {}, "paused": False})):
            p.start()
            self.addCleanup(p.stop)

    def send(self, msgs):
        msgs = [bytes(m) for m in msgs]
        self.sent += [(self.now - T0, m) for m in msgs]
        lf._note_map_events(msgs)

    def play(self, mp, rounds, until, mode=5, more=()):
        """A match with new rounds at `rounds` (s), up to `until`; more: [s, message] for everyone."""
        self.map, self.now = mp, T0
        self.sent.clear()
        self.jobs.clear()
        join_done.reset()
        lf._MAP_OBJ_EVENTS.clear()
        map_triggers.reset(mp)
        map_ambient.reset(mp)
        map_anims.reset(mp)
        mod = scp if mode == 14 else snd
        if mode == 14:
            scp.start_match(mp, now=T0, mode=14)
        else:
            self.send(snd.start_match([], now=T0, map_id=mp, mode=mode, bomb=mode == 5,
                                      reset_rows=None if mode == 5 else lf.tdm_map_reset(mp, mode)))
        rounds, more = sorted(rounds), sorted(more)
        for i in range(1, int(until * 10) + 1):
            self.now = T0 + i / 10
            if rounds and rounds[0] <= i / 10:
                rounds.pop(0)
                self.send(mod._next_round([], lambda e, p: [], self.send, self.now))
            while more and more[0][0] <= i / 10:
                self.send([more.pop(0)[1]])
            lf._ambient_tick()
            for j in sorted(j for j in self.jobs if j[0] <= self.now):
                self.jobs.remove(j)
                j[2]()

    def at(self, event, since=-1.0):
        return [(round(t, 1), join_done.event(m)[1]) for t, m in self.sent if name(m) == event and t > since]

    def ca(self):
        clips, placed = {}, []
        for m in lf.map_catch_up(AID):
            if m[:1] == b"\xca":
                s1, s2, _ = ocean_ca.parse(m)
                clips.update({r[2]: r[3] for r in s1})
                placed += [r[0] for r in s2]
        return clips, placed

    def near(self, got, want):
        self.assertEqual([s for _t, s in got], [s for _t, s in want], got)
        for (a, _), (b, _) in zip(got, want):
            self.assertAlmostEqual(a, b, delta=0.3)

    def test_dams_platforms(self):
        """81.rep: 10.0, 32.0, 54.0 s into every round, the first one out (state 0)."""
        for mode in (5, 14, 1):
            self.play(DAM, [100, 171], 220, mode)
            self.near(self.at("run_ani_sw_crane1ama1", 100.5),
                      [(110, 0), (132, 1), (154, 0), (181, 0), (203, 1)])

    def test_stations_trains(self):
        self.play(STATION, [185.7], 240)
        self.near(self.at("run_ani_train_anima1", 185), [(192.6, 0), (224.8, 0)])

    def test_ironworks_cranes(self):
        """17.rep: with the batch (state 0), then every 20.05 s, 1 and 0 in turn, over again each round."""
        self.play(IRONWORK, [77.8], 140)
        self.near(self.at("mov_obj_wp_ani1_1mo1"), [(0, 0), (20, 1), (40.1, 0), (60.1, 1), (77.8, 0), (97.9, 1), (117.9, 0),
                                                  (138, 1)])

    def test_the_batch_goes_once(self):
        self.play(DAM, [100], 105)
        for n in ("main_start_trg", "start_wait_sw_crane1a", "on_off_water_offon1"):
            self.assertEqual(len(self.at(n, 99)), 1, n)
        self.assertIn("on_off_water_offon1", {name(m) for m in map_ambient.history(DAM)})      # a joiner still gets it

    def test_four_maps_run_on(self):
        """49.rep, 56.rep, 77.rep, 46.rep: nothing starts with the round, what was under way goes on."""
        for mp in (OCEAN, OUTPOST, TITAN, FARM):
            for mode in (5, 14, 27):
                self.play(mp, [], 200, mode)
                alone = [(round(t, 1), m) for t, m in self.sent if name(m)[:8] in ("run_ani_", "mov_obj_") and t > 0.5]
                gen = map_triggers._S["gen"]
                self.play(mp, [68, 150], 200, mode)
                got = [(round(t, 1), m) for t, m in self.sent if name(m)[:8] in ("run_ani_", "mov_obj_") and t > 0.5]
                self.assertEqual([(t, name(m)) for t, m in got], [(t, name(m)) for t, m in alone], (mp, mode))
                self.assertEqual(map_triggers._S["gen"], gen + 1)
                self.assertNotIn("main_start_trg", [name(m) for t, m in self.sent if t > 60])

    def test_elimination_rounds_get_the_later_rounds_batch(self):
        self.play(OCEAN, [100], 101, mode=27)
        self.assertFalse(self.at("run_ani_start_ani2ma1", 99))
        self.settings["round_map_restart"] = False
        self.play(OCEAN, [100], 101, mode=27)
        self.assertTrue(self.at("run_ani_start_ani2ma1", 99))               # (as it was: the ship once more)

    def test_what_players_moved_is_back(self):
        gate = ev("run_ani_t_gate1_anma1")
        self.play(DAM, [100], 105, more=[(50, gate), (59, ev("fin_ani_t_gate1_anma1", 1))])
        self.assertNotIn("run_ani_t_gate1_anma1", self.ca()[0])
        self.assertFalse([m for m in lf.map_catch_up(AID) if b"t_gate1_an" in m])
        self.assertEqual(map_triggers._S["obj"], {})

    def test_who_joins_in_round_two(self):
        """The CA goes by the new round's clock: join_done's parts and join_runs' trains."""
        self.play(DAM, [100], 115)                                          # 5 s into the first way out
        self.assertAlmostEqual(self.ca()[0]["run_ani_sw_crane1ama1"], 5 * 31.05, delta=9)
        self.play(STATION, [100], 112)
        self.assertAlmostEqual(self.ca()[0]["run_ani_train_anima1"], 5.1 * 17.5, delta=6)
        self.play(IRONWORK, [70], 75)
        clips = self.ca()[0]
        self.assertIn("mov_obj_wp_ani1_1mo1", clips)

    def test_who_joins_outpost_in_round_two(self):
        """The turbine fell in round 1 and stays down there, for a joiner too (with the setting or without)."""
        for on in (True, False):
            self.settings["round_map_restart"] = on
            self.play(OUTPOST, [200], 230)
            self.assertAlmostEqual(self.ca()[0]["run_ani_boom_anima1"], 237, delta=1)

    def test_the_sync_of_later_rounds(self):
        """The fans and belts stopped with round 1: only moved parts stay in the 10 s sync; on the four maps all go on."""
        def syncs(since):
            return sum(m[:1] == b"\xcb" for t, m in self.sent if t > since)
        self.play(1020, [35], 80)
        self.assertEqual((syncs(-1), syncs(35.5)), (4, 0))
        self.assertEqual(map_anims.join_state(1020, T0, self.now), [])
        self.play(OCEAN, [35], 80)
        self.assertEqual(syncs(35.5), 5)
        self.play(1020, [], 30)                                             # the next match: they run again
        self.assertEqual(syncs(-1), 4)

    def test_off_as_before(self):
        self.settings = {}
        self.play(DAM, [100], 220)
        self.near(self.at("run_ani_sw_crane1ama1", 100.5), [(120, 1), (142, 0), (164, 1), (186, 0), (208, 1)])

    def test_no_door_in_a_rounds_batch(self):
        for mode in (5, 14, 27):
            self.play(IRONWORK, [30], 31, mode)
            self.assertTrue(self.at("main_start_trg", 29))
            self.assertFalse([m for t, m in self.sent if t > 29 and name(m).endswith(("_leave", "_enter"))])


if __name__ == "__main__":
    unittest.main()
