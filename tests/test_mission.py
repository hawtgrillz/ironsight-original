# SPDX-License-Identifier: AGPL-3.0-only
"""Missions (29 EMP / Airport, 32 Demolition / Mart) run from the maps'
trigger scripts (sightline_dev/mission.py, mission_data.json)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import mission  # noqa: E402


def walk(mode, steps=600):
    """A player who walks into whichever zone the script has turned on next
    (once each), plants each bomb, and every enemy that spawns dies at once."""
    run = mission.Run(mode, 0.0)
    run.start(0.0)
    now, pos, visited = 0.0, (0.0, -99999.0, 0.0), []
    seen = set()
    for step in range(steps):
        now += 1.0
        if step % 3 == 0:
            cands = []
            for n in run.zone_triggers:
                t = run.T[n]
                if (run.enabled.get(n) and run.obj_on.get(t["obj"], True) and t["obj"] in run.boxes
                        and not (t["once"] and n in run.acted)):
                    cands.append(("zone", n, t["obj"]))
            for r in run.rows:
                g = r["on"]
                if r["start_at"] is None and g and g not in run.gst_hit and run.obj_on.get(g, True) and g in run.boxes:
                    cands.append(("gst", g, g))
            for n, t in run.T.items():
                if (n.startswith("input_f_") and t["stand"] != "client" and run.enabled.get(n)
                        and run.obj_on.get(t["obj"], True) and n not in run.acted and t["obj"] in run.boxes):
                    cands.append(("use", n, t["obj"]))
                if n.startswith("install_") and run.obj_on.get(t["obj"], True) and t["obj"] in run.boxes and n not in run.acted:
                    kids = [f[1][0] for f in t["funcs"] if f[0] in ("active_trigger", "lua_call_active_trigger_checked")]
                    if any(k in run.T and run.enabled.get(k) and run.obj_on.get(run.T[k]["obj"], True) for k in kids):
                        cands.append(("plant", n, t["obj"]))
            cands = [c for c in cands if c[1] not in seen]
            if cands:
                kind, n, obj = cands[0]
                seen.add(n)
                pos = tuple(run.boxes[obj].pos)
                visited.append((kind, n))
                if kind == "use":
                    run.press(n, 7, now)
                elif kind == "plant":
                    run.client_act(n, 7, now)
        run.tick(now, {7: pos})
        out, spawns = run.take()
        for (i, prop, node, team) in spawns:
            if team != "red":
                run.died(i, now)
        if run.result:
            break
    return run, now, visited


class Data(unittest.TestCase):
    def test_both_missions_are_there(self):
        for mode, map_id in ((29, 1017), (32, 1006)):
            m = mission.DATA[str(mode)]
            self.assertEqual(m["map"], map_id)
            self.assertGreater(len(m["triggers"]), 800)
            for r in m["waves"]:                  # every spawn point and wave zone is on the map
                for name in (r["at"], r["gst"]):
                    if name:
                        self.assertIn(name, m["nodes"])

    def test_box(self):
        box = mission.Box({"pos": [0, 0, 0], "rot": [0, 90, 0], "scale": [4, 2, 1]})
        self.assertTrue(box.inside((0, 0, 190)))    # turned 90: the 4 m side runs along z
        self.assertFalse(box.inside((190, 0, 0)))
        flipped = mission.Box({"pos": [0, 0, 0], "rot": [180, 90, 180], "scale": [4, 2, 1]})
        self.assertTrue(flipped.inside((0, 0, 190)))   # (180, y, 180) is yaw 180 - y


class Script(unittest.TestCase):
    def test_start_leaves_the_mission_on(self):
        """main_start_mis1 turns mis_tr_off off before the map's main_start_trg
        runs, so the PvP clean-up can't switch the mission's zones off."""
        run = mission.Run(29, 0.0)
        run.start(0.0)
        run.tick(1.0, {})
        self.assertIn("main_start_trg", run.fired_log)
        self.assertNotIn("main_mis_tr_off", run.fired_log)
        self.assertTrue(run.obj_on.get("start_move", True))

    def test_events_are_children_first_with_the_trigger_objects_state(self):
        run = mission.Run(29, 0.0)
        run.start(0.0)
        out, _ = run.take()
        names = []
        for b in out:
            if b[0] == 0x98:
                names.append(b[2:2 + b[1]].decode())
        self.assertLess(names.index("on_off_start_mis1on1"), names.index("main_start_mis1"))
        ev = next(b for b in out if b[0] == 0x98 and b[2:2 + b[1]] == b"main_start_mis1")
        body = ev[2 + ev[1]:]
        self.assertEqual(body[4:12], mission.name_key("start_mis1"))   # its trigger object

    def test_turning_a_zone_off_sends_its_state(self):
        run = mission.Run(29, 0.0)
        run.set_object("gst_a", False)
        out, _ = run.take()
        self.assertEqual(out[-1][0], 0xC4)
        self.assertEqual(out[-1][1:9], mission.name_key("gst_a"))
        self.assertEqual(out[-1][1 + 8 + 1 + 24], 0)      # enabled byte

    def test_timer_waits(self):
        """on_wait_* (check_play_time since it was turned on)."""
        run = mission.Run(29, 0.0)
        run.start(0.0)
        run.fire("start_wait_wave_start", 0, 10.0)
        self.assertTrue(run.enabled["on_wait_wave_start"])
        run.tick(11.0, {})
        self.assertNotIn("main_wave_start", run.fired_log)
        run.tick(14.0, {})                                  # 3500 ms
        self.assertIn("main_wave_start", run.fired_log)

    def test_once_and_off_objects(self):
        run = mission.Run(29, 0.0)
        run.start(0.0)
        p = tuple(run.boxes["start_move"].pos)
        run.tick(1.0, {7: p})
        self.assertIn("main_start_move", run.acted)
        n = run.fired_log.count("main_start_move")
        run.tick(2.0, {})
        run.tick(3.0, {7: p})
        self.assertEqual(run.fired_log.count("main_start_move"), n)   # once


class Checkpoints(unittest.TestCase):
    def test_respawn_at_the_furthest_checkpoint(self):
        run = mission.Run(29, 0.0)
        run.start(0.0)
        start = run.respawn_spot()
        self.assertEqual(start, run.nodes["mis1_sp01"]["pos"])
        run.tick(1.0, {7: tuple(run.boxes["t_check2"].pos)})
        self.assertEqual(run.respawn_spot(), run.nodes["check_2"]["pos"])
        run.tick(2.0, {7: tuple(run.boxes["t_check1"].pos)})              # back at an earlier one: stays
        self.assertEqual(run.respawn_spot(), run.nodes["check_2"]["pos"])
        run.tick(3.0, {7: tuple(run.boxes["t_check4"].pos)})
        self.assertEqual(run.respawn_spot(), run.nodes["check_4"]["pos"])

    def test_mart_has_its_five(self):
        run = mission.Run(32, 0.0)
        self.assertEqual([c[1] for c in run.checkpoints], [f"check_{i}" for i in range(1, 6)])


class Rounds(unittest.TestCase):
    def test_airport_can_be_won(self):
        run, now, visited = walk(29)
        self.assertEqual(run.result, "naf")
        self.assertIn(("use", "input_f_f_use1"), visited)
        self.assertIn(4, run.groups_done)                  # gst_final's empty group

    def test_mart_can_be_won_with_its_three_bombs(self):
        run, now, visited = walk(32)
        self.assertEqual(run.result, "naf")
        self.assertEqual([n for k, n in visited if k == "plant"], ["install_01", "install_02", "install_03"])

    def test_time_runs_out(self):
        run = mission.Run(29, 0.0)
        run.start(0.0)
        run.tick(299.0, {})
        self.assertIsNone(run.result)
        run.tick(300.0, {})
        self.assertEqual(run.result, "eden")

    def test_a_group_final_trigger(self):
        """Airport group 2's last one down fires main_emp_end_01."""
        run = mission.Run(29, 0.0)
        run.start(0.0)
        rows = [r for r in run.rows if r["group"] == 2]
        for r in rows:
            run._start_row(r, 1.0)
        t = 1.0
        while any(r["spawned"] < r["count"] for r in rows) and t < 400:
            t += 1.0
            run.deadline = 10_000
            run.tick(t, {})
            _, spawns = run.take()
            for (i, prop, node, team) in spawns:
                if run.rows[i]["group"] == 2:
                    run.died(i, t)
        self.assertIn(2, run.groups_done)
        self.assertIn("main_emp_end_01", run.acted)


if __name__ == "__main__":
    unittest.main()
