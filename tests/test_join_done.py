# SPDX-License-Identifier: AGPL-3.0-only
"""Whoever joins under way sees a map's parts where they are, not their animations once more (Dec 23, a player, Outpost by name; join_done.py, match setting "join_done")."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import join_done as jd, login_flow as lf, map_ambient, map_triggers, ocean_ca  # noqa: E402

AID = 4244
# what the official servers sent (the records after the event's name): Ironwork 52.rep, 9.66 s into the cranes' way back
CRANES = {"mov_obj_wp_ani1_1mo1": "be250000000000000000000000c028450080a244ffbfc144000000800000b4c200000000"
                                  "c0466e4024908f95008089440080a244ffbfc144000000800000b4c2000000000000a041",
          "mov_obj_wp_ani2_1mo1": "be2500000000000000000000000048440080a244000096c3000000800000b4c200000000"
                                  "c046724024908f95000048c40080a244000096c3000000800000b4c2000000000000a041"}
# their 10 s sync (cb): (map, start, its state, s since, the clip's frame)
SYNCED = [("1020", "run_ani_bar_movema1", 0, 3.68, 39.66), ("1020", "run_ani_bar_movema1", 1, 6.38, 16.6),
          ("1009", "run_ani_sw_crane1ama1", 0, 20.01, 621.34), ("1009", "run_ani_sw_crane1ama1", 1, 8.02, 433.08),
          ("1009", "run_ani_sw_crane2ama2", 1, 14.15, 245.69), ("1009", "run_ani_t_gate1_anma1", 0, 6.26, 187.74),
          ("1009", "run_ani_t_gate2_a2ma2", 1, 4.3, 71.45), ("1008", "run_ani_press_anima1", 1, 5.47, 136.17),
          ("1019", "run_ani_tr_ani_01ma1", 0, 2.16, 64.14), ("1024", "run_ani_elv_anima1", 1, 2.26, 106.42),
          ("1011", "run_ani_t_pro01ma1", 0, 50.0, 1502.16)]


def ev(name: str, state: int = 0) -> bytes:
    n = name.encode()
    body = bytearray(42)
    body[jd.FLAG_AT] = state
    return b"\x98" + bytes([len(n)]) + n + bytes(body)


def names(msgs):
    return [m[2:2 + m[1]].decode("latin1") for m in msgs if m[:1] == b"\x98"]


def ca(msgs):
    """({event name: frame}, [objects placed]) of every join state among msgs."""
    clips, placed = {}, []
    for m in msgs:
        if m[:1] == b"\xca":
            s1, s2, _s3 = ocean_ca.parse(m)
            clips.update({r[2]: r[3] if len(r) == 5 else None for r in s1})
            placed += [r[0] for r in s2]
    return clips, placed


class Records(unittest.TestCase):
    def test_a_move_is_the_official_record(self):
        for name, h in CRANES.items():
            section, r = jd.row(name, jd.part(1008, name), 1, 9.6625)
            self.assertEqual((section, r[8:12], r[14 + len(name):].hex()), (1, bytes(4), h))

    def test_a_place_is_the_official_record(self):
        """Oceanfront's gates and bridges, docked: the same places as in every recording."""
        seen = 0
        for h in ocean_ca.DATA["s2_docked"]:
            b = bytes.fromhex(h)
            if b[8]:
                continue
            fit = [jd.row(n, p, st, 999.0) for n, p in jd.DATA["1007"].items() if p["obj"] == b[:8].hex() for st in (0, 1)]
            self.assertTrue(all(s == 2 and len(r) == len(b) for s, r in fit))
            ours = [r for _s, r in fit if r[41:49] == b[41:49]]          # the same waypoint
            if ours:
                seen += 1
                for x, y in zip(struct.unpack("<6f", ours[0][49:73]), struct.unpack("<6f", b[49:73])):
                    self.assertAlmostEqual(x, y, delta=0.05)
        self.assertGreaterEqual(seen, 13)

    def test_a_clip_is_where_the_official_sync_had_it(self):
        for mp, name, state, since, frame in SYNCED:
            section, r = jd.row(name, jd.part(mp, name), state, since)
            at, back = struct.unpack("<fB", r[-5:])
            self.assertEqual((section, back), (1, state), name)
            self.assertAlmostEqual(at, frame, delta=3.0, msg=name)

    def test_every_part_of_every_map(self):
        for mp, parts in jd.DATA.items():
            for name, p in parts.items():
                for state in (0, 1):
                    for since in (0.0, 0.2, 5.0, 60.0, 900.0):
                        jd.reset()
                        self.addCleanup(jd.reset)
                        jd.note(mp, [ev(name, state)], 100.0, 1)
                        msg = jd.join(mp, 100.0 + since, 1)
                        if p.get("swap"):
                            self.assertEqual(msg, b"")
                            self.assertFalse(jd.left_out(mp, ev(name), 1))
                            continue
                        self.assertTrue(jd.left_out(mp, ev(name), 1))
                        s1, s2, s3 = ocean_ca.parse(msg)
                        self.assertEqual((len(s1) + len(s2), s3), (1, []))
                        if "last" in p:
                            frame, back = s1[0][3], bool(state) and p["two_way"]
                            self.assertEqual(bool(s1[0][4]), back)
                            self.assertTrue(0 <= frame <= p["last"], (name, frame))
                            if since > p["last"] / p["rate"]:
                                self.assertAlmostEqual(p["last"] - frame if not back else frame, 0.1 * p["rate"], places=2)
                        else:
                            self.assertEqual(len(s2), int(since * 1000 >= p["ms"]), name)


class Joining(unittest.TestCase):
    def setUp(self):
        self.now, self.map, self.settings = 5000.0, 1011, {"join_done": True, "join_runs": True, "catch_up_skip_cycled": True}
        for p in (mock.patch.object(lf, "current_map", lambda: self.map),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf.map_anims, "join_state", lambda *a, **k: []),
                  mock.patch.object(lf.time, "monotonic", lambda: self.now),
                  mock.patch.dict(lf._MAP_OBJ_EVENTS, clear=True), mock.patch.dict(lf._OCEAN_CA_AT, clear=True),
                  mock.patch.dict(map_ambient._S), mock.patch.dict(map_triggers._S, {"gen": 7}),
                  mock.patch.dict(lf.bots._STATE, {"live_at": 5000.0}), mock.patch.dict(jd._S, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def play(self, mp, seconds, more=()):
        """The map's own script from its start, and `more` ([s, message]), up to `seconds`; what a joiner gets then."""
        self.map, self.now = mp, 5000.0
        lf._MAP_OBJ_EVENTS.clear()
        jd.reset()
        map_ambient.reset(mp)
        more = sorted(more)
        for i in range(int(seconds * 5) + 1):
            self.now = 5000.0 + i / 5
            map_ambient.tick(mp, 5000.0, lf._note_map_events, now=self.now)
            while more and more[0][0] <= i / 5:
                lf._note_map_events([more.pop(0)[1]])
        return lf.map_catch_up(AID)

    def starts(self, out):
        return {n for n in names(out) if n.startswith(("run_ani_", "mov_obj_")) and "fence" not in n}

    def test_outpost(self):
        out = self.play(1011, 60)
        self.assertEqual(self.starts(out), set())
        self.assertAlmostEqual(ca(out)[0]["run_ani_t_pro01ma1"], 1800, delta=9)
        out = self.play(1011, 144)                       # the tower is coming down
        self.assertAlmostEqual(ca(out)[0]["run_ani_boom_anima1"], 118, delta=9)
        out = self.play(1011, 260)
        clips, placed = ca(out)
        self.assertEqual(self.starts(out), {"run_ani_t_pro01_ema1", "run_ani_t_pro02_ema1"})      # a loop, still going
        self.assertEqual({k: round(v) for k, v in clips.items()}, {"run_ani_boom_anima1": 237, "run_ani_boom_ani2ma2": 256})
        self.assertEqual(len(placed), 3)                 # the storm's three clouds, gone
        self.assertFalse([n for n in names(out) if n.startswith("camshake_")])
        self.assertIn("on_off_boom_anion1", names(out))  # (what it switched on and off still goes, before the places)
        self.assertEqual(out[-1][:1], b"\xca")

    def test_without_it_as_before(self):
        self.settings["join_done"] = False
        out = self.play(1011, 260)
        self.assertLessEqual({"run_ani_boom_anima1", "run_ani_boom_ani2ma2", "mov_obj_eft_dw1mo1"}, self.starts(out))
        self.assertEqual(ca(out), ({}, []))
        self.assertTrue([n for n in names(out) if n.startswith("camshake_")])

    def test_a_press_on_every_map(self):
        for mp, name in ((1009, "run_ani_t_gate1_anma1"), (1009, "run_ani_t_gate2_a2ma2"), (1020, "run_ani_bar_movema1"),
                         (1019, "run_ani_tr_ani_01ma1"), (1008, "run_ani_press_anima1"), (1024, "run_ani_elv_anima1")):
            for state in (0, 1):
                fin = ev("fin_ani_" + name[8:], 1 - state)
                out = self.play(mp, 60, [(5, ev(name, state)), (20, fin)])
                last, back = jd.part(mp, name)["last"], state
                self.assertNotIn(name, names(out))
                self.assertIn(fin, out)
                self.assertAlmostEqual(ca(out)[0][name], 0 if back else last, delta=4, msg=name)
        for mp, name in ((1005, "mov_obj_t_gon1mo1"), (1014, "mov_obj_t_elev_animo1"), (1016, "mov_obj_cable_b_trmo1"),
                         (1008, "iw_dr_02_enter"), (1015, "t_d1_enter")):
            out = self.play(mp, 60, [(5, ev(name))])
            self.assertNotIn(name, names(out))
            self.assertIn(jd.part(mp, name)["obj"], ca(out)[1])
            out = self.play(mp, 5.1, [(5, ev(name))])
            self.assertIn(name, ca(out)[0])

    def test_the_latest_way_counts(self):
        """Dam's platforms go out and back: the way they are on now, not the round's first."""
        for t in (15, 40, 100, 250):
            clips, _ = ca(self.play(1009, t))
            self.assertIn("run_ani_sw_crane1ama1", clips)
        a, b = (ca(self.play(1009, t))[0]["run_ani_sw_crane1ama1"] for t in (20, 25))
        self.assertAlmostEqual(b - a, 155, delta=8)
        a, b = (ca(self.play(1009, t))[0]["run_ani_sw_crane1ama1"] for t in (40, 45))
        self.assertAlmostEqual(a - b, 155, delta=8)

    def test_a_new_round_starts_the_map_over(self):
        self.play(1009, 30, [(5, ev("run_ani_t_gate1_anma1"))])
        map_triggers._S["gen"] = 8
        out = lf.map_catch_up(AID)
        self.assertNotIn("run_ani_t_gate1_anma1", names(out))
        self.assertEqual(ca(out), ({}, []))

    def test_trains_and_rocket_stay_with_join_runs(self):
        for mp, name in ((1001, "run_ani_t_m01ma1"), (1015, "run_ani_train_anima1"), (1024, "run_ani_train_anima1")):
            for t in (20, 95):
                self.settings["join_done"] = True
                on = self.play(mp, t)
                self.settings["join_done"] = False
                self.assertEqual(on, self.play(mp, t), (mp, t))

    def test_oceanfronts_own_join_state_stays(self):
        self.settings.update(ocean_join_ca=True)
        for t in (60, 200, 300):
            for own in (True, False):
                self.play(1007, t)
                lf._OCEAN_CA_AT.clear()
                if own:
                    lf._OCEAN_CA_AT[AID] = (lf._MATCH_SERIAL.get("n", 0), float(t))
                on = lf.map_catch_up(AID)
                if own:
                    self.settings["join_done"] = False
                    self.assertEqual(on, lf.map_catch_up(AID))
                    self.settings["join_done"] = True
                else:
                    self.assertEqual(self.starts(on), {"mov_obj_br_ani1mo2"} if t > 36 else set())
                    self.assertIn("run_ani_start_ani2ma1", ca(on)[0])

    def test_the_round_starts_own_moves(self):
        """Secure Point's opening on Dam raises a gate, on Discovery it sends the cable cars: over for a late joiner."""
        for mp, moved in ((1009, ["run_ani_t_gate1_anma1", "run_ani_t_gate1_a2ma2"]),
                          (1016, ["mov_obj_cable_a_trmo1", "mov_obj_cable_b_trmo1"])):
            self.play(mp, 100)
            rows = lf.tdm_map_reset(mp, 14)
            self.assertLessEqual(set(moved), set(names(rows)))
            kept = lf._late_reset(AID, rows)
            self.assertFalse(set(moved) & set(names(kept)))
            clips, placed = ca(lf.map_catch_up(AID))
            for n in moved:
                self.assertTrue(n in clips or jd.part(mp, n)["obj"] in placed, n)
            self.settings["join_done"] = False
            self.assertLessEqual(set(moved), set(names(lf._late_reset(AID, rows))))
            self.settings["join_done"] = True


if __name__ == "__main__":
    unittest.main()
