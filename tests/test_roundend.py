# SPDX-License-Identifier: AGPL-3.0-only
"""roundend.py: a round, grenade or thrown thing whose shooter died before it went off still ends for everyone."""
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("IRONSIGHT_WORKER", "1")

from sightline_dev import roundend as re_, login_flow as lf  # noqa: E402

bots = lf.bots
ME, OBJ = 0x7b01, 9001


def shot(gun, obj=OBJ, firer=ME, fuse=15000, at=(0.0, 150.0, 0.0), way=(1.0, 0.0, 0.0)):
    body = struct.pack("<9f", *at, 0.0, 0.0, 0.0, *way) + bytes(16)
    return b"\x9b" + struct.pack("<HI", gun, obj) + body + b"\x01" + struct.pack("<II", fuse, firer) + b"\x00\x00"


def wall(x):
    """A map with a wall across x."""
    return lambda a, b: not (min(a[0], b[0]) <= x <= max(a[0], b[0]))


class Rules(unittest.TestCase):
    def setUp(self):
        self.r = {}

    def out(self, now, clear=None):
        return [(o, spot, hurts) for o, _r, spot, hurts in re_.due(self.r, now, clear)]

    def test_its_own_end_is_enough(self):
        for end in (b"\x8f" + struct.pack("<I", OBJ) + bytes(29), b"\xb8" + struct.pack("<IBf", OBJ, 0, 10.0),
                    b"\xb4" + struct.pack("<II", ME, OBJ)):
            re_.note_sent(self.r, [shot(198)], 0.0)
            re_.note_sent(self.r, [end], 0.5)
            self.assertEqual(self.r, {})

    def test_a_rocket_of_a_dead_shooter_goes_off_at_the_wall(self):
        re_.note_sent(self.r, [shot(198)], 0.0)
        self.assertEqual(re_.died(self.r, ME, 0.2, wall(3800.0)), 1)         # 1 s away at 3,800 cm/s
        self.assertEqual(self.out(1.5), [])
        (obj, spot, hurts), = self.out(1.7)
        self.assertEqual((obj, hurts), (OBJ, True))
        self.assertAlmostEqual(spot[0], 3800.0, delta=20)
        self.assertEqual(self.out(9.0), [])                                  # once

    def test_into_the_sky_it_only_goes(self):
        re_.note_sent(self.r, [shot(249, way=(0.0, 1.0, 0.0))], 0.0)
        re_.died(self.r, ME, 0.2, lambda a, b: True)
        (_o, _spot, hurts), = self.out(0.9)
        self.assertFalse(hurts)

    def test_another_players_death_changes_nothing(self):
        re_.note_sent(self.r, [shot(193, fuse=10000)], 0.0)
        self.assertEqual(re_.died(self.r, ME + 1, 0.2, wall(900.0)), 0)
        self.assertEqual(self.out(5.5, wall(900.0)), [])                     # their own game has its time
        self.assertEqual(len(self.out(6.1, wall(900.0))), 1)

    def test_a_grenade_at_its_fuse_where_it_was_seen(self):
        re_.note_sent(self.r, [shot(220, fuse=2700)], 0.0)
        re_.note_pos(self.r, OBJ, (500, 20, 10))
        re_.died(self.r, ME, 1.0)
        self.assertEqual(self.out(4.1), [])                                  # not sooner for the death, as official
        self.assertEqual(self.out(4.3), [(OBJ, (500.0, 20.0, 10.0), True)])

    def test_a_knife_told_gone_without_its_8f(self):
        re_.note_sent(self.r, [shot(226, fuse=20000)], 0.0)
        re_.note_sent(self.r, [b"\x99\x01" + struct.pack("<IIII", OBJ, 1, 0, 5)], 3.0)
        self.assertEqual(self.out(3.4), [])
        (_o, _s, hurts), = self.out(3.6)
        self.assertFalse(hurts)

    def test_a_snowball_goes_as_a_picked_up_one(self):
        re_.note_sent(self.r, [shot(252, fuse=2700)], 0.0)
        (obj, r, spot, hurts), = re_.due(self.r, 4.3)
        self.assertFalse(hurts)
        self.assertEqual(re_.end_msgs(obj, spot, 1, r)[1], b"\xb4" + struct.pack("<II", ME, OBJ))

    def test_mines_and_broken_messages(self):
        re_.note_sent(self.r, [shot(224), shot(225), shot(223), b"\x9b\x00", b"", b"\x8f", b"\xb4\x01"], 0.0)
        re_.note_sent(self.r, [shot(198, at=(float("nan"), 0.0, 0.0))], 0.0)
        self.assertEqual(self.r, {})


class InTheServer(unittest.TestCase):
    def setUp(self):
        bots.reset_projectiles()
        self.addCleanup(bots.reset_projectiles)
        saved = {k: bots._STATE.get(k) for k in ("finished", "sight3d")}
        self.addCleanup(bots._STATE.update, saved)
        bots._STATE["finished"] = False
        bots._STATE["sight3d"] = mock.Mock(clear=lambda a, b, _x, _y: wall(1000.0)(a, b))
        self.sent, self.log, self.blasts = [], [], []
        for p in (mock.patch.object(lf, "_log_event", lambda ev, **kw: self.log.append((ev, kw))),
                  mock.patch.object(lf, "_log_error", lambda *a: self.fail(a)),
                  mock.patch.object(bots, "explode_at", lambda obj, at, bc, g=None: self.blasts.append((obj, at, g)))):
            p.start()
            self.addCleanup(p.stop)

    def later(self, seconds):
        got = []
        with mock.patch.object(lf, "_broadcast", got.extend):
            lf._rounds_end(time.monotonic() + seconds)
        return got

    def test_a_players_rocket(self):
        obj = bots.new_object()
        bots.player_shell(ME, 198, obj)
        lf._broadcast([shot(198, obj)])
        for hook in bots._STATE["death_hooks"].values():
            if hook is lf._rounds_death:
                self.assertEqual(hook(ME, 5), [])
        self.assertEqual(self.later(0.3), [])
        got = self.later(1.5)
        self.assertEqual([m[:1] for m in got], [b"\x99", b"\x8f"])
        self.assertEqual(struct.unpack_from("<I", got[1], 1)[0], obj)
        self.assertEqual((self.blasts[0][0], self.blasts[0][2]["thrower"]), (obj, ME))
        self.assertEqual((self.log[0][0], self.log[0][1]["dead"], self.log[0][1]["blast"]), ("round_ended", True, True))
        self.assertNotIn(obj, bots._GRENADES)
        # the shooter's game says so after all: not shown again
        with mock.patch.object(lf, "_broadcast", self.sent.append):
            self.assertTrue(bots.on_explode(b"\x8f" + struct.pack("<IBf3h3H", obj, 0, 0.0, 1, 2, 3, 0, 0, 0),
                                            lf._broadcast))
        self.assertEqual(self.sent, [])

    def test_a_drones_shell_is_its_owners(self):
        obj, drone = bots.new_object(), 7777
        bots.drone_shell(ME, 9100, drone, obj)
        lf._broadcast([shot(9100, obj, firer=drone, fuse=4000)])
        lf._rounds_death(ME, 5)
        self.assertEqual(len(self.later(1.5)), 2)

    def test_a_bots_rocket_keeps_its_own_end(self):
        tcp = []
        with bots._STATE["lock"]:
            obj = bots.bot_launcher_round(ME, (0, 0, 0), (2000, 0, 0), 100.0, 198, time.monotonic(), tcp, lf._broadcast)
        self.addCleanup(bots._STATE["timers"].clear)
        lf._broadcast(tcp)
        lf._rounds_death(ME, 5)
        self.assertEqual(self.later(4.0), [])
        self.assertIn(obj, bots._STATE["rounds_out"])

    def test_a_bots_snowball_is_taken_away(self):
        tcp, got = [], []
        with bots._STATE["lock"]:
            obj = bots.bot_snowball(ME, (0, 0, 0), (900, 0, 0), 100.0, time.monotonic(), tcp, got.extend)
            fn = bots._STATE["timers"].pop()[1]
        lf._broadcast(tcp)
        fn()
        self.assertEqual([m[:1] for m in got], [b"\x99", b"\xb4"])
        lf._broadcast(got)
        self.assertNotIn(obj, bots._STATE["rounds_out"])

    def test_off_and_after_the_match(self):
        with mock.patch.object(lf, "match_settings", return_value={"rounds_end": False}):
            lf._broadcast([shot(198)])
        self.assertFalse(bots._STATE.get("rounds_out"))
        obj = bots.new_object()
        bots.player_shell(ME, 198, obj)
        lf._broadcast([shot(198, obj)])
        bots._STATE["finished"] = True
        lf._rounds_death(ME, 5)
        self.assertEqual(len(self.later(2.0)), 2)
        self.assertEqual(self.blasts, [])


if __name__ == "__main__":
    unittest.main()
