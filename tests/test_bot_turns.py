# SPDX-License-Identifier: AGPL-3.0-only
"""One player's nonsense, or a fault in one bot, stays theirs (Dec 24, a security check: 25,000 made-up messages in one match)."""
import io
import math
import struct
import types
import unittest
from unittest import mock

from sightline_dev import bots
from sightline_dev import login_flow as lf

NAN = float("nan")


def throw(vectors, weapon=219):
    return b"\x9b\x00" + struct.pack("<IH", 77, weapon) + struct.pack("<9f", *vectors) + bytes(16) + struct.pack("<I", 4000)


class NumbersThatAreNone(unittest.TestCase):
    def test_a_throw_from_nowhere_is_no_throw(self):
        for bad in (NAN, math.inf, -math.inf, 1e30):
            sent = []
            with mock.patch.dict(bots._GRENADES, clear=True):
                bots.on_throw(throw([bad] + [0.0] * 8), sent.extend, 77)
                self.assertEqual((sent, dict(bots._GRENADES)), ([], {}))

    def test_a_blast_nowhere_hits_nobody(self):
        self.assertIsNone(bots.blast_hit(219, (NAN, 0.0, 0.0), (0.0, 0.0, 0.0)))
        self.assertIsNone(bots.blast_hit(219, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), damage_of=lambda d: NAN))

    def test_a_hit_from_no_distance_does_the_least(self):
        g = bots.GUNS[1]
        self.assertAlmostEqual(bots.gun_damage(1, 6, NAN), bots.gun_damage(1, 6, g["range_max"] + 1.0))

    def test_no_players_health_is_ever_no_number(self):
        me = types.SimpleNamespace(entity=77, account_id=5, team=1, launch_id=b"x")
        with mock.patch.dict(bots._PLAYERS, {77: {"hp": 60.0, "team": 1}}):
            self.assertEqual(lf.damage_real_player(me, 9, 0, 1, NAN, lambda shown: b""), [])
            self.assertEqual(bots._PLAYERS[77]["hp"], 60.0)


class OneBotsFault(unittest.TestCase):
    def setUp(self):
        rec = bytes(27)
        self.bots = {e: {"hp": 100.0, "pos": [float(e), 0.0, 0.0], "record": rec, "team": 0, "yaw": 0, "path": [3], "last": 0.0,
                         "target": None, "spawn": [5.0, 6.0, 7.0]} for e in (101, 102, 103)}
        self.faults = []
        for p in (mock.patch.dict(bots._STATE, {"bots": self.bots, "fault_hook": lambda w, e: self.faults.append((w, str(e)))}),
                  mock.patch.object(bots, "_advance", self.advance), mock.patch.object(bots, "_escape_hazard", lambda b, n: False),
                  mock.patch.object(bots, "_settle", lambda b, n: None), mock.patch.object(bots, "_sync_nav_heights", lambda: None),
                  mock.patch.object(bots, "_jump_check", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        self.bots[102]["yaw"] = NAN

    def advance(self, bot, now):
        if bot["yaw"] != bot["yaw"]:
            raise ValueError("a bot gone wrong")

    def shown(self):
        return [struct.unpack_from("<I", m, 2)[0] for m in bots.state_inner(1, bytes(4))]

    def test_the_others_go_on_and_it_is_said(self):
        with mock.patch.dict(bots._STATE, {"faults_raise": False}):
            self.assertEqual(self.shown(), [101, 103])
            self.assertEqual(self.faults, [("bot moves", "a bot gone wrong")])
            self.assertEqual((self.bots[102]["yaw"], self.bots[102]["path"]), (0, []))      # put right ...
            self.assertEqual(self.shown(), [101, 102, 103])                                # ... and with the others again

    def test_a_test_still_sees_the_fault(self):
        with self.assertRaises(ValueError):
            self.shown()

    def test_mended(self):
        b = {"hp": NAN, "pos": [NAN, 1.0, 2.0], "spawn": [5.0, 6.0, 7.0], "yaw": 3, "threat": (1, 2.0)}
        bots._mend(b)
        self.assertEqual((b["pos"], b["yaw"], "threat" in b, math.isfinite(b["hp"])), ([5.0, 6.0, 7.0], 3, False, True))

    def test_a_timers_fault_is_said_and_the_next_one_runs(self):
        ran = []

        def broken():
            raise KeyError("x")
        with mock.patch.dict(bots._STATE, {"timers": [(0.0, broken), (0.0, lambda: ran.append(1))], "rounds_hook": None}):
            bots.run_timers()
        self.assertEqual((ran, [w for w, _e in self.faults]), ([1], ["timer"]))


class TheHostsWindow(unittest.TestCase):
    def fail(self, where="drone_tick"):
        try:
            raise ValueError("bad\nthing")
        except ValueError as exc:
            lf._log_error(where, exc)

    def test_one_short_line_and_the_rest_in_the_file(self):
        out = io.StringIO()
        with mock.patch.dict(lf._error_lines, clear=True), mock.patch.object(lf, "_note_error_event", lambda *a: None), \
                mock.patch.object(lf, "SND_LOG_PATH", "/dev/null"), mock.patch.object(lf.sys, "stderr", out):
            for _ in range(50):
                self.fail()
            self.assertEqual(out.getvalue().count("\n"), 1)
            self.assertIn('Error in "drone_tick": ValueError: bad thing [test_bot_turns.py:', out.getvalue())
            self.assertNotIn("Traceback", out.getvalue())
            with mock.patch.object(lf, "ERROR_LINE_EVERY", 0.0):
                self.fail()
            self.assertIn("(49 more like it in between)", out.getvalue())

    def test_a_part_of_the_rounds_thread_doesnt_stop_the_next(self):
        said = []
        with mock.patch.object(lf, "_log_tick_error", lambda w, e: said.append(w)):
            lf._part("snd_pump", lambda: 1 / 0)
        self.assertEqual(said, ["snd_pump"])


if __name__ == "__main__":
    unittest.main()
