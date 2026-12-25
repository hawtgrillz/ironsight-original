# SPDX-License-Identifier: AGPL-3.0-only
"""Map objects worked with F play the official trigger chain (Oct 23:
Cruise middle, Island elevator, Tower centre did nothing)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import map_triggers as mt  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

TOWER = 1019
PLAYER = struct.pack("<I", 0x00012345)


def press(name="input_f_f_trg", player=PLAYER):
    n = name.encode()
    return b"\x98" + bytes([len(n)]) + n + player + bytes(30)


class Run:
    def __init__(self):
        self.timers, self.sent, self.ms = [], [], 5_000_000

    def schedule(self, due, fn):
        self.timers.append((due, fn))

    def send(self, msgs):
        self.sent.extend(msgs)

    def now_ms(self):
        return self.ms

    def fire_until(self, t):
        due = sorted([x for x in self.timers if x[0] <= t], key=lambda x: x[0])
        self.timers = [x for x in self.timers if x[0] > t]
        for _d, fn in due:
            fn()

    def named(self, prefix):
        out = []
        for p in self.sent:
            if p[0] == 0x98:
                name, body = mt._split(p)
                if name.startswith(prefix):
                    out.append((name, body))
        return out


class MapTriggers(unittest.TestCase):
    def setUp(self):
        mt.reset(TOWER)

    def test_data_has_the_reported_maps(self):
        for mp, name in ((1019, "input_f_f_trg"), (1020, "input_f_t_bar1_1f"), (1014, "input_f_t_elev1")):
            self.assertTrue(mt.chain_for(mp, name), (mp, name))

    def test_cruise_upper_bar_button_works_from_inside(self):
        """Oct 27, a player's report: bar1_2f had no recorded chain."""
        mt.reset(1020)
        r = Run()
        self.assertTrue(mt.on_press(1020, press("input_f_t_bar1_2f"), r.schedule, r.send, r.now_ms, now=100.0))
        r.fire_until(200.0)
        names = [n for n, _b in r.named("")]
        self.assertIn("main_t_bar1_2f", names)
        self.assertIn("run_ani_bar_movema1", names)        # the bar moves
        self.assertNotIn("main_t_bar2_2f", names)
        own = dict(r.named("on_off_t_bar1_2f"))["on_off_t_bar1_2fon1"]
        self.assertEqual(own[4:8], bytes.fromhex("40c1915b"))      # its own object, not bar2's

    def test_press_plays_the_chain_with_the_presser(self):
        r = Run()
        self.assertTrue(mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=100.0))
        r.fire_until(200.0)
        self.assertEqual(len(r.sent), len(mt.chain_for(TOWER, "input_f_f_trg")["events"]))
        mains = r.named("main_f_trg")
        self.assertTrue(mains)
        self.assertEqual(mains[0][1][:4], PLAYER)

    def test_presses_while_running_are_ignored(self):
        r = Run()
        mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=100.0)
        n = len(r.timers)
        self.assertTrue(mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=101.0))
        self.assertEqual(len(r.timers), n)
        mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=110.0)
        self.assertEqual(len(r.timers), 2 * n)

    def test_animation_state_carries_over_and_flips(self):
        r = Run()
        mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=100.0)
        r.fire_until(200.0)
        fin1 = r.named("fin_ani_")[-1][1]
        self.assertEqual(struct.unpack_from("<I", fin1, mt.TIME_AT)[0], 5_000_000)
        r.ms = 6_000_000
        r.sent.clear()
        mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=300.0)
        r.fire_until(400.0)
        run2 = r.named("run_ani_")[0][1]
        fin2 = r.named("fin_ani_")[-1][1]
        self.assertEqual(run2[mt.TIME_AT:mt.FLAG_AT + 1], fin1[mt.TIME_AT:mt.FLAG_AT + 1])
        self.assertNotEqual(fin2[mt.FLAG_AT], fin1[mt.FLAG_AT])

    def test_first_press_moves_even_from_a_back_press_template(self):
        # Cruise bar1_1f, Dam gate_1_2 and others were recorded on a "back"
        # press (run flag 1, fin flag 0): the first press must still flip
        for mp, name in ((1020, "input_f_t_bar1_1f"), (1009, "input_f_s_gate_1_2"), (1008, "input_f_tr_button2")):
            if not mt.chain_for(mp, name):
                continue
            mt.reset(mp)
            r = Run()
            mt.on_press(mp, press(name), r.schedule, r.send, r.now_ms, now=100.0)
            r.fire_until(200.0)
            runs = {mt._key(n): b for n, b in r.named("run_ani_")}
            fins = {mt._key(n): b for n, b in r.named("fin_ani_")}
            # animations that run and finish at once (Dam's crane switches)
            # carry the new state in both, like the official server
            at = {}
            for t, h in mt.chain_for(mp, name)["events"]:
                p = bytes.fromhex(h)
                if p[0] == 0x98:
                    at.setdefault(mt._key(mt._split(p)[0]), set()).add(t)
            for k in set(runs) & set(fins):
                if len(at.get(k, ())) < 2:
                    continue
                self.assertEqual(runs[k][mt.FLAG_AT], 0, (mp, name, k))
                self.assertNotEqual(runs[k][mt.FLAG_AT], fins[k][mt.FLAG_AT], (mp, name, k))

    def gondola(self, r, name, at):
        r.sent.clear()
        mt.on_press(1005, press(name), r.schedule, r.send, r.now_ms, now=at)
        r.fire_until(at + 60.0)
        body = r.named("mov_obj_t_gon1mo1")[0][1]
        return struct.unpack_from("<I", body, mt.TIME_AT)[0], body[mt.FLAG_AT]

    def test_cloud9_gondola_goes_back_and_forth_on_our_clock(self):
        # Oct 23 (a player): the gondola beeped but did not move. Its move event
        # carried a time from the recording's clock; the official server sent
        # the gondola's last move: (0, 0) at first, then (time, flag flipped)
        mt.reset(1005)
        r = Run()
        self.assertEqual(self.gondola(r, "input_f_f_gon2", 100.0), (0, 0))
        r.ms = 5_100_000
        self.assertEqual(self.gondola(r, "input_f_f_gon1", 200.0), (5_000_000, 1))
        r.ms = 5_200_000
        self.assertEqual(self.gondola(r, "input_f_f_gon2", 300.0), (5_100_000, 0))

    def test_other_end_waits_while_the_gondola_moves(self):
        mt.reset(1005)
        r = Run()
        mt.on_press(1005, press("input_f_f_gon1"), r.schedule, r.send, r.now_ms, now=100.0)
        n = len(r.timers)
        self.assertTrue(mt.on_press(1005, press("input_f_f_gon2"), r.schedule, r.send, r.now_ms, now=105.0))
        self.assertEqual(len(r.timers), n)            # ignored: it is still moving
        mt.on_press(1005, press("input_f_f_gon2"), r.schedule, r.send, r.now_ms, now=130.0)
        self.assertGreater(len(r.timers), n)

    def test_a_reset_drops_what_is_still_scheduled(self):
        # review: a chain running at match or round end leaked into the next
        mt.reset(1024)
        r = Run()
        mt.on_press(1024, press("input_f_t_elv3"), r.schedule, r.send, r.now_ms, now=100.0)
        r.fire_until(100.1)
        mt.reset(1024)
        n = len(r.sent)
        r.fire_until(200.0)
        self.assertEqual(len(r.sent), n)
        self.assertEqual(mt._S["obj"], {})

    def test_dam_gates_can_be_pressed_together(self):
        # official: gate_2_1 accepted 1.6-4.6 s after gate_1_1; the crane
        # switches in both chains start and finish at once
        mt.reset(1009)
        r = Run()
        self.assertTrue(mt.on_press(1009, press("input_f_s_gate_1_1"), r.schedule, r.send, r.now_ms, now=100.0))
        n = len(r.timers)
        mt.on_press(1009, press("input_f_s_gate_2_1"), r.schedule, r.send, r.now_ms, now=102.0)
        self.assertGreater(len(r.timers), n)

    def test_a_new_press_stops_the_old_chains_tail(self):
        mt.reset(1014)
        r = Run()
        mt.on_press(1014, press("input_f_t_elev1"), r.schedule, r.send, r.now_ms, now=100.0)
        r.fire_until(110.0)
        mt.on_press(1014, press("input_f_t_elev1"), r.schedule, r.send, r.now_ms, now=110.0)
        r.sent.clear()
        r.fire_until(126.5)          # the first press's last c4 (26.4 s) is not sent
        late = [p for p in r.sent if p[0] == 0xC4]
        second = [t for t, h in mt.chain_for(1014, "input_f_t_elev1")["events"] if h.startswith("c4") and t <= 16500]
        self.assertEqual(len(late), len(second))

    def test_every_elevator_button_starts_its_animation(self):
        # review: Station elv2_1's template had lost run_ani_elv_anima1
        for mp, triggers in mt.DATA.items():
            for name, tpl in triggers.items():
                started = set()
                for _t, h in tpl["events"]:
                    e = mt._obj_of(bytes.fromhex(h))
                    if e is None:
                        continue
                    if e[0].startswith(("mov_obj_", "run_ani_")):
                        started.add(e[1])
                    elif e[0].startswith(("fin_mov_", "fin_ani_")):
                        self.assertIn(e[1], started, (mp, name, e[0]))

    def test_island_door_finish_is_now_and_next_press_carries_it(self):
        mt.reset(1014)
        r = Run()
        mt.on_press(1014, press("input_f_t_elev1"), r.schedule, r.send, r.now_ms, now=100.0)
        r.fire_until(100.1)
        mov = r.named("mov_obj_t_door1mo1")[0][1]
        self.assertEqual((struct.unpack_from("<I", mov, mt.TIME_AT)[0], mov[mt.FLAG_AT]), (0, 0))
        r.ms = 5_000_500
        r.fire_until(160.0)
        fin = r.named("fin_mov_t_door1mo1")[0][1]
        self.assertEqual((struct.unpack_from("<I", fin, mt.TIME_AT)[0], fin[mt.FLAG_AT]), (5_000_500, 1))
        r.sent.clear()
        mt.on_press(1014, press("input_f_t_elev1"), r.schedule, r.send, r.now_ms, now=200.0)
        r.fire_until(200.1)
        mov = r.named("mov_obj_t_door1mo1")[0][1]
        self.assertEqual((struct.unpack_from("<I", mov, mt.TIME_AT)[0], mov[mt.FLAG_AT]), (5_000_500, 1))

    def test_no_recorded_clock_times_go_out(self):
        for mp, triggers in mt.DATA.items():
            for name in triggers:
                mt.reset(int(mp))
                r = Run()
                mt.on_press(int(mp), press(name), r.schedule, r.send, r.now_ms, now=100.0)
                r.fire_until(200.0)
                for p in r.sent:
                    e = mt._obj_of(p)
                    if e is not None:
                        self.assertIn(e[2], (0, r.ms), (mp, name, e[0]))

    def test_moving_object_events_go_on_the_player_clock(self):
        self.assertTrue(mt.timed(b"mov_obj_t_gon1mo1"))
        self.assertTrue(mt.timed(b"main_t_gon1"))
        self.assertFalse(mt.timed(b"main_f_trg"))

    def test_unknown_or_other_triggers(self):
        r = Run()
        self.assertFalse(mt.on_press(TOWER, press("input_f_nothing"), r.schedule, r.send, r.now_ms))
        self.assertFalse(mt.on_press(TOWER, press("check_start_install_dem_a"), r.schedule, r.send, r.now_ms))
        self.assertFalse(mt.on_press(9999, press(), r.schedule, r.send, r.now_ms))

    def test_new_match_resets(self):
        r = Run()
        mt.on_press(TOWER, press(), r.schedule, r.send, r.now_ms, now=100.0)
        mt.reset(TOWER)
        self.assertFalse(mt._S["busy"])


class CruiseRoundStart(unittest.TestCase):
    """Oct 25, a player: the first press of Cruise's centre bar put it back
    up and brought it down again, then its buttons stopped answering. The
    official server brought the bar down itself when the round went live."""
    CRUISE = 1020
    BAR = bytes.fromhex("0040540e43464080")

    def setUp(self):
        mt.reset(self.CRUISE)

    def test_the_bar_comes_down_once_per_round(self):
        r = Run()
        self.assertFalse(mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=99.0))
        self.assertTrue(mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=100.1))
        self.assertFalse(mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=100.2))
        r.fire_until(120.0)
        self.assertTrue(r.named("main_start_trg"))
        self.assertEqual(mt._S["obj"][self.BAR], (5_000_000, 1))       # down: state 1
        # the next press (a 1f button) carries "down", so the game moves it up
        r.sent.clear()
        mt.on_press(self.CRUISE, press("input_f_t_bar1_1f"), r.schedule, r.send, r.now_ms, now=130.0)
        r.fire_until(140.0)
        run = r.named("run_ani_bar_movema1")[0][1]
        self.assertEqual(run[mt.FLAG_AT], 1)
        # a new round: it comes down again
        mt.reset(self.CRUISE)
        self.assertTrue(mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=150.0 - 40.0))

    def test_the_bots_eyes_follow_the_bar(self):
        """Nov 1, (players): bots shot through the whole bar
        building (a placed prop the triggers move: never in cruise.bin). Its
        walls now follow its state: up as placed, moving while the chain
        runs, down once it has come down."""
        from sightline_dev import hazards
        r = Run()
        self.assertEqual(hazards.bar_state(self.CRUISE, now=99.0), "up")
        mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=100.0)
        self.assertEqual(hazards.bar_state(self.CRUISE, now=101.0), "moving")
        r.fire_until(120.0)
        self.assertEqual(hazards.bar_state(self.CRUISE, now=120.0), "down")
        walls = hazards.bar_walls(self.CRUISE, now=120.0)
        self.assertEqual(len(walls), 1)
        # down it is a lounge on the deck: its railing (hip high) and its
        # back wall block; the open deck beside it doesn't
        self.assertFalse(walls[0].clear((675.0, 70.0, -1100.0), (675.0, 70.0, 1300.0)))
        self.assertFalse(walls[0].clear((0.0, 250.0, 100.0), (900.0, 250.0, 100.0)))
        self.assertTrue(walls[0].clear((-200.0, 150.0, -1100.0), (-200.0, 150.0, 1300.0)))
        # up, it stands on the upper deck: its floor blocks a line under it
        # from above
        from sightline_dev import sight3d
        up = sight3d.part_for("cruise_bar_up")
        self.assertFalse(up.clear((675.0, 600.0, 100.0), (675.0, 100.0, 100.0)))
        self.assertIn(walls[0], hazards.blockers(self.CRUISE, now=120.0))
        self.assertIsNone(hazards.bar_state(TOWER, now=120.0))

    def test_the_next_round_brings_it_down_too(self):
        """Nov 1: from Secure Point's second round the round's reset
        rows started the bar's move in the game (run_ani .. main_start_trg,
        as recorded), but the rest of the chain never followed: no fin_ (now,
        1), no buttons lit again, and our state stayed "up" (reset) while
        the game had the bar down. Official (31.rep, a player 56): the fin_
        with flag 1 ~7.9 s after every round's reset."""
        from sightline_dev import hazards, scp
        rows = [bytes.fromhex(h) for h in scp.SCP_MAPS.get(str(self.CRUISE), {}).get("round_reset", [])]
        self.assertTrue(any(p[:1] == b"\x98" and mt._split(p)[0] == "run_ani_bar_movema1" for p in rows),
                        "Cruise's recorded round reset starts the bar")
        r = Run()
        mt.reset(self.CRUISE)                       # the next round
        self.assertTrue(mt.round_restart(self.CRUISE, rows, r.schedule, r.send, r.now_ms, now=200.0))
        self.assertEqual(hazards.bar_state(self.CRUISE, now=201.0), "moving")
        r.fire_until(205.0)
        sent_again = {mt._split(p)[0] for p in r.sent if p[:1] == b"\x98"}
        reset_names = {mt._split(p)[0] for p in rows if p[:1] == b"\x98"}
        self.assertFalse(sent_again & reset_names, "nothing the reset rows sent goes out twice")
        r.fire_until(220.0)
        fin = r.named("fin_ani_bar_movema1")
        self.assertEqual(len(fin), 1)
        self.assertEqual(fin[0][1][mt.FLAG_AT], 1)
        self.assertTrue(r.named("on_wait_button_2f"))           # its buttons answer again
        self.assertEqual(hazards.bar_state(self.CRUISE, now=220.0), "down")
        # and round_tick leaves this round alone
        self.assertFalse(mt.round_tick(self.CRUISE, 199.0, r.schedule, r.send, r.now_ms, now=200.5))
        # rows that don't start the bar (another map's) start nothing
        self.assertFalse(mt.round_restart(self.CRUISE, [b"\x3b\x0b"], r.schedule, r.send, r.now_ms, now=300.0))

    def test_presses_wait_while_it_comes_down(self):
        r = Run()
        mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=100.0)
        n = len(r.timers)
        mt.on_press(self.CRUISE, press("input_f_t_bar1_1f"), r.schedule, r.send, r.now_ms, now=103.0)
        self.assertEqual(len(r.timers), n)

    def test_not_started_late_in_a_round(self):
        r = Run()
        self.assertFalse(mt.round_tick(self.CRUISE, 100.0, r.schedule, r.send, r.now_ms, now=200.0))
        self.assertFalse(r.timers)

    def test_other_maps_have_none(self):
        r = Run()
        self.assertFalse(mt.round_tick(TOWER, 100.0, r.schedule, r.send, r.now_ms, now=100.0))


class TriggerTimesOnPlayerClock(unittest.TestCase):
    L = b"m" * 8

    def setUp(self):
        lf._clock_ema[self.L] = -300.0
        self.saved = lf.match_settings
        lf.match_settings = lambda: {}

    def tearDown(self):
        lf._clock_ema.pop(self.L, None)
        lf.match_settings = self.saved

    def event(self, name, t):
        n = name.encode()
        body = bytearray(30)
        struct.pack_into("<I", body, mt.TIME_AT, t)
        return b"\x98" + bytes([len(n)]) + n + bytes(body)

    def test_fin_time_moves_to_player_clock(self):
        out = lf._event_restamp(self.L, self.event("fin_ani_tr_ani_01ma1", 5_000_000))
        n = out[1]
        self.assertEqual(struct.unpack_from("<I", out, 2 + n + mt.TIME_AT)[0], 5_000_000 - 300 - lf.EVENT_CLOCK_LAG_MS)

    def test_other_events_and_zero_untouched(self):
        e = self.event("main_f_trg", 5_000_000)
        self.assertEqual(lf._event_restamp(self.L, e), e)
        z = self.event("run_ani_tr_ani_01ma1", 0)
        self.assertEqual(lf._event_restamp(self.L, z), z)


if __name__ == "__main__":
    unittest.main()


class IronworkCranes(unittest.TestCase):
    """Oct 26, a player: the cranes ran on their own on the official servers
    (every 20.05 s from the round start); ours only moved them on a button."""
    def setUp(self):
        from sightline_dev import map_triggers as mt
        self.mt = mt
        mt.reset(1008)

    def test_button_chains_leave_the_cranes_out(self):
        for name in ("input_f_tr_button1", "input_f_tr_button2"):
            names = [self.mt._split(bytes.fromhex(h))[0] for _t, h in self.mt.chain_for(1008, name)["events"]
                     if h[:2] == "98"]
            self.assertFalse([n for n in names if "wp_ani" in n])
            self.assertIn("main_press_ani", names)

    def test_loop_every_period_with_the_flag_flipping(self):
        sent = []
        t0 = 500.0
        for k in range(0, 62):
            self.mt.loop_tick(1008, t0, sent.append, lambda: 123456, now=t0 + k + 0.001)
        self.assertEqual(len(sent), 4)                 # at 0, 20.05, 40.1 and 60.15 s
        flags = [b[0][2 + b[0][1] + self.mt.FLAG_AT] for b in sent]
        self.assertEqual(flags, [1, 0, 1, 0])
        self.assertEqual(len(sent[0]), 8)
        import struct
        self.assertEqual(struct.unpack_from("<I", sent[0][0], 2 + sent[0][0][1] + self.mt.TIME_AT)[0], 123456)

    def test_other_maps_have_no_loop(self):
        self.assertEqual(self.mt.loop_tick(1020, 0.0, lambda m: None, lambda: 0, now=100.0), 0)
