# SPDX-License-Identifier: AGPL-3.0-only
"""Mission: EMP (29, Airport) and Mission: Demolition (32, Mart) driven to their end
through the server's own match path (login_flow's Mission section: _mission_tick, _mission_act, the death hook,
_score_reached, _team_scores, team_finish): a player walks the objectives in order, presses and plants as the game
reports them, the waves' enemies fall, the mission is won, and the end screen says so; and a mission left to the
clock is lost. Self-contained: every patch and every piece of shared state is restored in a cleanup."""
import os
import sys
import time as _time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, matchstate, mission  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ME = 0x4F1


def _next_target(run, seen):
    """What a player heads for next: the first zone, wave gate, F press or bomb site the script has on."""
    for n in run.zone_triggers:
        t = run.T[n]
        if (n not in seen and run.enabled.get(n) and run.obj_on.get(t["obj"], True) and t["obj"] in run.boxes
                and not (t["once"] and n in run.acted)):
            return "zone", n, t["obj"]
    for r in run.rows:
        g = r["on"]
        if (g and g not in seen and r["start_at"] is None and g not in run.gst_hit and run.obj_on.get(g, True)
                and g in run.boxes):
            return "gst", g, g
    for n, t in run.T.items():
        if n in seen or n in run.acted or t["obj"] not in run.boxes or not run.obj_on.get(t["obj"], True):
            continue
        if n.startswith("input_f_") and t["stand"] != "client" and run.enabled.get(n):
            return "use", n, t["obj"]
        if n.startswith("install_"):
            kids = [f[1][0] for f in t["funcs"] if f[0] in ("active_trigger", "lua_call_active_trigger_checked")]
            if any(k in run.T and run.enabled.get(k) and run.obj_on.get(run.T[k]["obj"], True) for k in kids):
                return "plant", n, t["obj"]
    return None


def _act(name: str) -> bytes:
    raw = name.encode("latin1")
    return b"\x98" + bytes([len(raw)]) + raw + ME.to_bytes(4, "little")


@unittest.skipUnless(mission.DATA, "needs mission_data.json")
class FullMission(unittest.TestCase):
    def start(self, mode):
        self.clock = [1000.0]
        fake_time = types.SimpleNamespace(**{k: getattr(_time, k) for k in dir(_time) if not k.startswith("_")})
        fake_time.monotonic = lambda: self.clock[0]
        self.sent, self.events, self.next_ent = [], [], [0x3000]
        mp = int(mission.DATA[str(mode)]["map"])

        def spawn(run, row, prop, node, team_name):
            ent = self.next_ent[0]
            self.next_ent[0] += 1
            lf._MISSION["rows"][ent] = row
            if team_name == "red":                # an ally: stays standing, as a bot would
                bots._STATE["bots"][ent] = {"hp": 100.0, "team": 0, "pos": list(node["pos"])}
            return []

        patches = [mock.patch.object(lf, "time", fake_time),
                   mock.patch.object(lf, "match_settings", lambda: {"mission_scripts": True}),
                   mock.patch.object(lf, "current_map", lambda: mp),
                   mock.patch.object(lf, "_broadcast", lambda msgs: self.sent.extend(msgs)),
                   mock.patch.object(lf, "_log_event", lambda ev, **kw: self.events.append((ev, kw))),
                   mock.patch.object(lf, "_mission_spawn", spawn),
                   mock.patch.object(lf, "_mission_drop", lambda run, row, victim: []),
                   mock.patch.object(bots, "npc_announced", lambda ents: None),
                   mock.patch.dict(bots._PLAYERS, {}, clear=True),
                   # no players left in the match by an earlier file: the Mission's side is then team 0
                   # (_mission_human_team), which the scores below are read against
                   mock.patch.dict(matchstate.MATCH.players, {}, clear=True)]
        saved_state = {k: bots._STATE.get(k) for k in ("live_at", "finished", "bots")}

        def restore_state():
            for k, v in saved_state.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        saved_mission = dict(lf._MISSION)
        self.addCleanup(lambda: (lf._MISSION.clear(), lf._MISSION.update(saved_mission)))
        self.addCleanup(restore_state)
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["bots"] = {}
        bots._STATE["finished"] = False
        bots._STATE["live_at"] = self.clock[0]
        lf._mission_reset(mode)
        self.assertIsNotNone(lf._MISSION["run"])
        return lf._MISSION["run"]

    def step(self, pos, dt=1.0):
        self.clock[0] += dt
        bots._PLAYERS[ME] = {"pos": list(pos), "t": self.clock[0], "dead": False, "team": 0}
        lf._mission_tick()
        run = lf._MISSION["run"]
        for ent, row in list(lf._MISSION["rows"].items()):
            if run.rows[row]["team"] != "red" and ent not in bots._STATE["bots"]:
                self.sent.extend(lf._mission_death(ent, ME))          # the enemies fall as they come

    def play(self, mode, limit=600):
        run = self.start(mode)
        session = types.SimpleNamespace(player=types.SimpleNamespace(entity=ME))
        pos, seen, done = (0.0, -99999.0, 0.0), set(), []
        self.step(pos)
        for i in range(limit):
            if i % 3 == 0:
                nxt = _next_target(run, seen)
                if nxt is not None:
                    kind, name, obj = nxt
                    seen.add(name)
                    pos = tuple(run.boxes[obj].pos)
                    done.append((kind, name))
                    if kind in ("use", "plant"):
                        self.assertTrue(lf._mission_act(session, _act(name)), name)
            self.step(pos)
            if run.result is not None:
                break
        return run, done

    def names(self):
        return [m[2:2 + m[1]].decode("latin1") for m in self.sent if m[:1] == b"\x98"]

    def check_win(self, mode):
        self.assertTrue(lf._score_reached(mode))
        scores = lf._team_scores(mode)
        self.assertEqual(scores, {0: 1, 1: 0})
        self.assertEqual(lf.team_finish(0, scores), lf.finish_game(0, 1, 0, 0))    # result 0: Victory
        ends = [kw for ev, kw in self.events if ev == "mission_end"]
        self.assertEqual(len(ends), 1)
        self.assertEqual((ends[0]["mode"], ends[0]["result"]), (mode, "naf"))
        self.assertEqual([ev for ev, _ in self.events if ev == "mission_start"], ["mission_start"])

    def test_emp_is_won_in_order(self):
        run, done = self.play(29)
        self.assertEqual(run.result, "naf")
        order = [n for _k, n in done]
        for a, b in (("main_start_stop", "main_find_emp"), ("main_find_emp", "main_gst_c"),
                     ("main_gst_c", "main_gst_b"), ("main_gst_b", "input_f_f_use1")):
            self.assertLess(order.index(a), order.index(b))
        sent, fired = self.names(), run.fired_log
        # the press of the EMP device runs its server half (main_f_use1 -> main_f_end1), then the last wave; in the
        # order the script ran them (the events go out children first, as the official chains did)
        for a, b in (("main_start_mis1", "main_find_emp"), ("main_find_emp", "main_f_use1"),
                     ("main_f_use1", "main_f_end1"), ("main_f_end1", "main_wave_start")):
            self.assertIn(a, sent)
            self.assertIn(b, sent)
            self.assertLess(fired.index(a), fired.index(b))
        self.assertIn(4, run.groups_done)                       # gst_final's empty group: the win
        self.check_win(29)

    def test_demolition_is_won_with_its_bombs_in_order(self):
        run, done = self.play(32)
        self.assertEqual(run.result, "naf")
        self.assertEqual([n for k, n in done if k == "plant"], ["install_01", "install_02", "install_03"])
        sent, fired = self.names(), run.fired_log
        for i in (1, 2, 3):
            self.assertIn(f"main_f_end{i}", sent)
        ends = [fired.index(f"main_f_end{i}") for i in (1, 2, 3)]         # each bomb's server half, in order
        self.assertEqual(ends, sorted(ends))
        self.assertLess(fired.index("main_start_mis2"), ends[0])
        self.assertEqual(done[-1], ("zone", "main_gst_final"))          # out through the last zone
        self.check_win(32)

    def test_left_to_the_clock_it_is_lost(self):
        for mode in (29, 32):
            with self.subTest(mode=mode):
                run = self.start(mode)
                self.step((0.0, -99999.0, 0.0))
                limit = run.m["lua"]["limit_ms"] / 1000.0
                self.step((0.0, -99999.0, 0.0), dt=limit - 2.0)
                self.assertIsNone(run.result)
                self.assertFalse(lf._score_reached(mode))
                self.step((0.0, -99999.0, 0.0), dt=3.0)
                self.assertEqual(run.result, "eden")
                self.assertTrue(lf._score_reached(mode))
                scores = lf._team_scores(mode)
                self.assertEqual(scores, {0: 0, 1: 1})
                self.assertEqual(lf.team_finish(0, scores), lf.finish_game(0, 0, 1, 1))    # result 1: Defeat
                self.assertEqual([kw["result"] for ev, kw in self.events if ev == "mission_end"], ["eden"])
                self.doCleanups()


class KeepLayout(unittest.TestCase):
    """mission_keep_layout: a running Mission's map gets no PvP opening (main_mis_tr_off & co.)."""

    def names(self, mode):
        return [m[2:2 + m[1]].decode("latin1") for m in lf.tdm_map_reset(1006, mode) if m[:1] == b"\x98"]

    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(lf._MISSION, {"run": object()})
        p.start()
        self.addCleanup(p.stop)

    def test_off_by_default(self):
        self.assertIn("main_mis_tr_off", self.names(32))

    def test_a_mission_keeps_its_layout(self):
        self.settings["mission_keep_layout"] = True
        self.assertEqual(lf.tdm_map_reset(1006, 32), [])
        self.assertIn("main_mis_tr_off", self.names(1))           # Mart's PvP modes as before
        self.assertIn("main_mis_tr_off", self.names(5))
        lf._MISSION["run"] = None                                 # a Mission played as AI TDM (no script): as before
        self.assertIn("main_mis_tr_off", self.names(32))


if __name__ == "__main__":
    unittest.main()
