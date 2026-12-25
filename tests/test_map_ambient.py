# SPDX-License-Identifier: AGPL-3.0-only
"""The maps' own scripts play from the round start (Oct 23: Titan's rocket
stood in its exhaust cloud all round; the official server ran the test every
73 s)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import map_ambient as ma  # noqa: E402

TITAN = 1001


def names(msgs):
    msgs = [m[0] if isinstance(m, tuple) else m for m in msgs]
    return [m[2:2 + m[1]].decode("latin1") for m in msgs if m[0] == 0x98]


class Ambient(unittest.TestCase):
    def setUp(self):
        ma.reset(TITAN)
        self.sent = []

    def tick(self, live_at, now):
        return ma.tick(TITAN, live_at, self.sent.extend, now)

    def test_titan_tape(self):
        times, msgs = ma.schedule_for(TITAN)
        self.assertEqual(times, sorted(times))
        self.assertLess(times[0], 1.0)
        n = names(msgs)
        self.assertIn("run_ani_t_m01ma1", n)
        blast = [t for t, (m, _shift) in zip(times, msgs) if m[0] == 0x98 and b"camshake_t_s1cs1" in m]
        self.assertAlmostEqual(blast[0], 41.0, delta=1.0)
        self.assertAlmostEqual(blast[1] - blast[0], 73.3, delta=1.0)
        self.assertGreater(times[-1], 1000)

    def test_dam_cranes_keep_going(self):
        """Dam's two cranes swing every 22 s all match, as on the official
        servers. Our tape had only their first unlock at ~10 s, so they moved
        once and then stood still (Oct 24)."""
        times, msgs = ma.schedule_for(1009)
        n = names(msgs)
        runs = [t for t, (m, _s) in zip(times, msgs) if m[0] == 0x98 and b"run_ani_sw_crane1ama1" in m]
        self.assertGreater(len(runs), 20)
        self.assertAlmostEqual(runs[2] - runs[1], 22.0, delta=0.5)
        self.assertGreater(times[-1], 1000)          # on past the tape, every 22 s
        self.assertIn("main_water_off", n)

    def test_nothing_before_the_round_starts(self):
        self.assertEqual(self.tick(None, 100.0), 0)
        self.assertEqual(self.tick(105.0, 100.0), 0)        # countdown still running
        self.assertEqual(self.sent, [])

    def test_plays_in_time_and_once(self):
        self.tick(100.0, 100.1)
        self.assertIn("run_ani_t_m01ma1", names(self.sent))
        self.assertNotIn("camshake_t_s1cs1", names(self.sent))
        first = len(self.sent)
        self.tick(100.0, 100.2)
        self.assertEqual(len(self.sent), first)
        self.tick(100.0, 142.0)
        self.assertIn("camshake_t_s1cs1", names(self.sent))
        self.assertEqual(names(self.sent).count("camshake_t_s1cs1"), 1)
        self.assertTrue(any(m[0] == 0xC4 for m in self.sent))       # the blast's trigger state

    def test_reload_mid_round_does_not_replay(self):
        self.tick(100.0, 400.0)          # first tick 300 s into the round
        self.assertLess(len(self.sent), 15)

    def test_waits_for_the_countdown_and_follows_an_earlier_start(self):
        # round_start: go_live(30) -> live_at 30 s ahead; the player moves at
        # 5 s -> go_live(0) brings it forward. The tape must start then.
        self.assertEqual(self.tick(130.0, 101.0), 0)
        self.tick(105.0, 105.1)
        self.assertIn("run_ani_t_m01ma1", names(self.sent))
        self.tick(105.0, 146.5)
        self.assertIn("camshake_t_s1cs1", names(self.sent))

    def test_recorded_times_move_onto_our_clock(self):
        import struct
        outpost = 1007          # its fences' fin_/run_ani_ events carry recorded times
        ma.reset(outpost)
        sent = []
        live, live_ms = 100.0, 5_000_000
        for k in range(0, 7000):
            now = live + k / 10
            ma.tick(outpost, live, sent.extend, now, now_ms=lambda now=now: live_ms + (now - live) * 1000)
        timed = [m for m in sent if ma._timed(m) and ma._time_of(m)]
        self.assertTrue(timed)
        for m in timed:
            t = ma._time_of(m)
            self.assertTrue(live_ms - 200_000 <= t <= live_ms + 700_000, t)

    def test_other_map_or_unknown(self):
        sent = []
        ma.reset(999)
        self.assertEqual(ma.tick(999, 100.0, sent.extend, 200.0), 0)

    def test_new_match_starts_over(self):
        self.tick(100.0, 100.1)
        ma.reset(TITAN)
        self.sent.clear()
        self.tick(500.0, 500.1)
        self.assertIn("run_ani_t_m01ma1", names(self.sent))


if __name__ == "__main__":
    unittest.main()


class NoButtonPressesInTapes(unittest.TestCase):
    """Oct 31, a player: Dam's tape switched gate 1's first button off 10 s
    into every round (a recorded player's press), leaving gate 1 with no
    working button. No tape may switch a button after the round start."""

    def test_no_button_state_after_the_start(self):
        import json, os
        from sightline_dev import map_ambient
        here = os.path.dirname(map_ambient.__file__)
        trg = json.load(open(os.path.join(here, "map_triggers.json")))
        for mp, tape in map_ambient.DATA.items():
            if not isinstance(tape, dict):
                continue
            buttons = {h[2:18] for ch in (trg.get(mp) or {}).values() for _t, h in ch.get("events", [])
                       if h.startswith("c4")}
            late = [t for t, h in tape.get("events", []) if h.startswith("c4") and h[2:18] in buttons and t > 0]
            self.assertEqual(late, [], mp)


class NoSecurePointZonesInTapes(unittest.TestCase):
    """Oct 31, a player: Capture the Flag on Station showed extra "Move" markers
    by the flags; Station's, Outpost's and Harvest's tapes carried the
    Secure Point zones' states from the recordings' round starts."""

    def test_no_zone_states(self):
        from sightline_dev import map_ambient, scp
        zones = {"00" + o.hex() for o in scp.OBJECTS.values()} | {scp.START_SCP_KEY.hex()}
        for mp, tape in map_ambient.DATA.items():
            if isinstance(tape, dict):
                bad = [t for t, h in tape.get("events", []) if h.startswith("c4") and h[2:18] in zones]
                self.assertEqual(bad, [], mp)


class NoRoundResetTapes(unittest.TestCase):
    """Nov 1: Mart's and Airport's tapes, built from Search and Destroy
    recordings, were that mode's round reset (mission layers off, doors and
    props) repeated every 65 / 57 s in every mode. The official TDM on both
    sent it once, at the start; they have no script of their own."""

    def test_mart_airport_and_island_have_no_tape(self):
        for mp in (1006, 1017, 1014):
            self.assertEqual(ma.schedule_for(mp), ([], []))
            self.assertEqual(ma.tick(mp, 0.0, lambda out: self.fail(out), now=200.0), 0)

    def test_no_tape_is_mostly_a_round_reset(self):
        from sightline_dev import snd
        for mp, tape in ma.DATA.items():
            evs = [h for _t, h in tape.get("events", [])] if isinstance(tape, dict) else []
            reset = {m.hex() for m in snd.MAP_RESET.get(mp, [])}
            if evs and reset:
                share = sum(h in reset for h in evs) / len(evs)
                self.assertLess(share, 0.5, mp)

    def test_no_planted_bomb_loops(self):
        for mp, tape in ma.DATA.items():
            for _t, h in tape.get("events", []):
                p = bytes.fromhex(h)
                if p[0] == 0x98:
                    self.assertNotIn(b"_inst_", p[2:2 + p[1]], mp)


class StationElevator(unittest.TestCase):
    """Nov 1, a player's report. Station's
    tape was a Secure Point recording whose round resets (main_inter_hide:
    its on_off actions switch the elevator's upper buttons off, c4 on=0)
    came every ~3 minutes in every mode. The elevator had gone up;
    the reset hid the buttons that call it down, for everyone,
    and nobody could use it for the rest of the match. The official TDM, CTF
    and Team Sniper sent it once, at the start; the rebuilt tape (the current
    tool, which ends a round at the next round start) has it there only."""

    STATION = 1024
    OPENING = 2.0

    def test_the_elevator_buttons_are_hidden_only_at_the_start(self):
        times, msgs = ma.schedule_for(self.STATION)
        self.assertTrue(times)
        hides = [t for t, (m, _s) in zip(times, msgs)
                 if m[0] == 0x98 and m[2:2 + m[1]].startswith((b"main_inter_hide", b"on_off_inter_hide"))]
        self.assertTrue(hides)                        # the round start's
        self.assertEqual([t for t in hides if t > self.OPENING], [])

    def test_the_trains_still_run_all_match(self):
        times, msgs = ma.schedule_for(self.STATION)
        runs = [t for t, (m, _s) in zip(times, msgs) if m[0] == 0x98 and m[2:2 + m[1]] == b"run_ani_train_anima1"]
        self.assertGreater(len(runs), 30)
        self.assertGreater(runs[-1], 1800)

    def test_no_tape_replays_a_press(self):
        import json
        here = os.path.dirname(ma.__file__)
        trg = json.load(open(os.path.join(here, "map_triggers.json")))
        for mp, tape in ma.DATA.items():
            if not isinstance(tape, dict):
                continue
            chain = {bytes.fromhex(h)[2:2 + bytes.fromhex(h)[1]] for ch in (trg.get(mp) or {}).values()
                     for _t, h in ch.get("events", []) if h.startswith("98")}
            bad = sorted({bytes.fromhex(h)[2:2 + bytes.fromhex(h)[1]] for _t, h in tape.get("events", [])
                          if h.startswith("98")} & chain)
            self.assertEqual(bad, [], mp)


class RiversideBridge(unittest.TestCase):
    """Riverside's bridge collapse (Nov 20, the owner): a tape made from riverside.trg, 5 minutes in; !bridge brings it
    forward for a test; a player who joins later gets it (one-off script)."""

    def setUp(self):
        ma.reset(ma.RIVERSIDE)
        self.sent = []

    def tick(self, now):
        return ma.tick(ma.RIVERSIDE, 100.0, self.sent.extend, now)

    def test_event_layout(self):
        p = ma.trigger_event("check_bridge_trigger", "t_bridge", 0)
        n = p[1]
        body = p[2 + n:]
        self.assertEqual(p[2:2 + n], b"check_bridge_trigger")
        self.assertEqual(len(body), 42)
        self.assertEqual(body[4:12].hex(), "004018031205e484")      # t_bridge, as in the rebuilt level
        self.assertEqual(body[12], 6)
        self.assertEqual(body[37], 1)
        self.assertEqual(ma.trigger_event("bridge_finish", "t_bridge", 1)[2 + 13 + 21], 1)

    def test_later_in_the_match(self):
        self.assertTrue(ma.one_off(ma.RIVERSIDE))
        self.tick(100.5)
        self.tick(100.0 + ma.BRIDGE_AT_S - 1.0)
        self.assertEqual(self.sent, [])
        self.tick(100.0 + ma.BRIDGE_AT_S + 0.1)
        self.assertEqual(names(self.sent), ["check_bridge_trigger"])
        self.tick(100.0 + ma.BRIDGE_AT_S + ma.BRIDGE_FINISH_AFTER_S + 0.1)
        self.assertEqual(names(self.sent), ["check_bridge_trigger", "bridge_finish"])
        self.assertEqual(names(ma.history(ma.RIVERSIDE)), ["check_bridge_trigger", "bridge_finish"])

    def test_bridge_now(self):
        self.tick(110.0)
        self.assertEqual(ma.bring_forward(ma.RIVERSIDE, now=130.0), 2)
        self.tick(130.1)
        self.assertEqual(names(self.sent), ["check_bridge_trigger"])
        self.tick(130.1 + ma.BRIDGE_FINISH_AFTER_S)
        self.assertEqual(names(self.sent), ["check_bridge_trigger", "bridge_finish"])
        self.assertEqual(ma.bring_forward(ma.RIVERSIDE, now=200.0), 0)
