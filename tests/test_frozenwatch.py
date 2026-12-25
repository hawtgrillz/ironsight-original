# SPDX-License-Identifier: AGPL-3.0-only
"""The "player_frozen" log line (frozenwatch.py): a player who shoots and runs on their own screen and stands still for
the others, and which side lost the movement."""
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("IRONSIGHT_WORKER", "1")

from sightline_dev import frozenwatch as fw, login_flow as lf  # noqa: E402

L = b"Z" * 16


class Rules(unittest.TestCase):
    def setUp(self):
        fw._W.clear()
        self.addCleanup(fw._W.clear)

    def play(self, seconds, pos, start=0.0, moving=True, shots=2.0, hz=30, out=None, kind="pos"):
        """A stream of movement packets, shots per second beside it; the lines it gave."""
        got, t, n = [], start, 0
        while t < start + seconds:
            if hz and kind is not None:
                fw.note(L, "move", t)
                p = pos(t)
                if kind == "pos":
                    fw.note(L, "pos", t, p, moving)
                else:
                    fw.note(L, kind, t)
                o = (out or pos)(t)
                if o is not None and kind == "pos":
                    fw.passed_on(L, o, t)
            if shots and n % max(1, int((hz or 30) / shots)) == 0:
                fw.note(L, "act", t)
            line = fw.check(L, t)
            if line:
                got.append(line)
            n += 1
            t += 1.0 / (hz or 30)
        return got

    run_ = staticmethod(lambda t: (t * 460.0, 0.0, 0.0))
    spot = staticmethod(lambda t: (100.0, 0.0, 50.0))

    def why(self, got):
        return [(k, f.get("why"), f.get("side")) for k, f in got]

    def test_ordinary_play_says_nothing(self):
        self.assertEqual(self.play(10, self.run_), [])
        fw._W.clear()
        self.assertEqual(self.play(10, self.spot, moving=False), [])               # standing and shooting
        fw._W.clear()
        self.assertEqual(self.play(10, self.spot, moving=True, shots=0), [])       # against a wall, no shots
        fw._W.clear()
        self.assertEqual(self.play(10, self.run_, hz=8), [])                       # a thin line that still moves

    def test_the_same_spot_with_the_game_running(self):
        got = self.play(6, self.spot)
        self.assertEqual(self.why(got), [("player_frozen", "same_spot", "game")])  # once, not every half second
        self.assertGreaterEqual(got[0][1]["running"], 50)
        again = self.play(4, self.run_, start=6.0)
        self.assertEqual([k for k, _f in again], ["player_moves_again"])
        self.assertGreater(again[0][1]["seconds"], 3.0)
        self.assertEqual(self.play(3, self.spot, start=10.0), [])                  # not again at once

    def test_no_movement_packets_while_shots_come(self):
        self.play(4, self.run_)
        got = self.play(5, self.run_, start=4.0, kind=None)
        self.assertEqual(self.why(got), [("player_frozen", "no_movement_packets", "line")])

    def test_one_packet_a_second(self):
        self.play(3, self.run_)
        got, t = [], 3.0
        while t < 9.0:
            if abs(t - round(t)) < 0.02:
                fw.note(L, "move", t)
                fw.note(L, "pos", t, self.run_(t), True)
                fw.passed_on(L, self.run_(t), t)
            fw.note(L, "act", t)
            got += [x for x in [fw.check(L, t)] if x]
            t += 0.25
        self.assertEqual(self.why(got), [("player_frozen", "few_movement_packets", "line")])

    def test_our_side(self):
        self.play(3, self.run_)
        got = self.play(5, self.run_, start=3.0, out=lambda t: self.run_(3.0))
        self.assertEqual(self.why(got), [("player_frozen", "others_see_behind", "server")])
        self.assertGreater(got[0][1]["behind_cm"], 300)
        for kind, why, side in (("other", "other_entity", "server"), ("old", "dropped_as_old", "server"),
                                ("nopos", "no_position", "game")):
            fw._W.clear()
            self.assertEqual(self.why(self.play(5, self.run_, kind=kind)), [("player_frozen", why, side)])

    def test_the_moving_bits(self):
        self.assertTrue(fw.wants_to_move(0x0600, 0.46))
        self.assertTrue(fw.wants_to_move(0x8600, 0.7))
        self.assertFalse(fw.wants_to_move(0x0300, 0.0))
        self.assertFalse(fw.wants_to_move(0x0600, 0.0))
        self.assertFalse(fw.wants_to_move(0x0600, float("nan")))


class Hook(unittest.TestCase):
    """login_flow._frozen_watch: the entry's own bytes, and when it isn't looked at."""

    def setUp(self):
        fw._W.clear()
        self.addCleanup(fw._W.clear)
        self.ent = 0x7a01
        self.me = mock.Mock(entity=self.ent, account_id=77)
        lf.bots._PLAYERS[self.ent] = {"dead": False, "team": 0}
        self.addCleanup(lf.bots._PLAYERS.pop, self.ent, None)
        fin = lf.bots._STATE.get("finished")
        lf.bots._STATE["finished"] = False
        self.addCleanup(lf.bots._STATE.__setitem__, "finished", fin)
        self.log = []
        for name, new in (("_log_event", lambda ev, **kw: self.log.append((ev, kw))),
                          ("_log_error", lambda *a: self.fail(a))):
            p = mock.patch.object(lf, name, new)
            p.start()
            self.addCleanup(p.stop)

    def packet(self, seq, pos, flags=0x0600, speed=0.46):
        body = b"\x08" + struct.pack("<If3h", flags, speed, *pos) + bytes(6) + struct.pack("<I", 1000 + seq)
        self.assertEqual(len(body), 25)
        return b"\x84" + bytes([seq & 0xFF]) + b"\x02" + struct.pack("<I", self.ent) + body

    def feed(self, seconds, pos=(10, 20, 30), rel=True, t0=1000.0):
        for i in range(int(seconds * 30)):
            chars, _objs = lf.split_states(self.packet(i, pos))
            lf._frozen_watch(self.me, L, t0 + i / 30, 0x84, chars=chars, rel=chars if rel else None)
            if i % 10 == 0:
                lf._frozen_watch(self.me, L, t0 + i / 30, 0x90)

    def test_a_line_with_the_counts(self):
        self.feed(4)
        self.assertEqual([e for e, _f in self.log], ["player_frozen"])
        f = self.log[0][1]
        self.assertEqual((f["why"], f["account"], f["at"]), ("same_spot", 77, [10, 20, 30]))
        self.assertGreater(f["passed_on"], 50)

    def test_dead_off_and_finished(self):
        lf.bots._PLAYERS[self.ent]["dead"] = True
        self.feed(4)
        lf.bots._PLAYERS[self.ent]["dead"] = False
        lf.bots._STATE["finished"] = True
        self.feed(4)
        lf.bots._STATE["finished"] = False
        with mock.patch.object(lf, "match_settings", return_value={"frozen_watch": False}):
            self.feed(4)
        self.assertEqual(self.log, [])

    def test_cost(self):
        t = time.perf_counter()
        self.feed(20, pos=(1, 2, 3))
        self.assertLess((time.perf_counter() - t) / 600, 0.002)


if __name__ == "__main__":
    unittest.main()
