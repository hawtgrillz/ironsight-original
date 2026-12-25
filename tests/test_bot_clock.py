# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' state clock: smooth, a little behind the player's game clock, never
backwards (Oct 23: the player's clock stepped back and dead bots stayed
hittable)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

L = b"c" * 8


class SmoothClock(unittest.TestCase):
    def setUp(self):
        lf._clock_ema.pop(L, None)
        lf._clock_last.pop(L, None)

    def test_follows_the_player_clock_a_little_behind(self):
        out = [lf._smooth_clock(L, 5_000_000 + i * 35 - 60, 5_000_000 + i * 35) for i in range(100)]
        self.assertEqual(out[-1], 5_000_000 + 99 * 35 - 60 - lf.BOT_CLOCK_LAG_MS)

    def test_never_backwards_when_the_player_clock_steps_back(self):
        stamps, server = [], 9_000_000
        for i in range(200):
            server += 35
            client = server - 60 - (300 if 80 <= i < 90 else 0)     # a 300 ms step back for a while
            stamps.append(lf._smooth_clock(L, client, server))
        steps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertTrue(all(s >= 1 for s in steps), min(steps))
        self.assertLess(max(steps), 60)            # no big jumps either

    def test_packets_without_a_clock_keep_going(self):
        a = lf._smooth_clock(L, 1_000_000, 1_000_100)
        b = lf._smooth_clock(L, None, 1_000_135)
        self.assertEqual(b - a, 35)

    def test_new_clock_starts_over(self):
        lf._smooth_clock(L, 1_000_000, 1_000_000)
        s = lf._smooth_clock(L, 50_000_000, 1_000_035)
        self.assertEqual(s, 50_000_000 - lf.BOT_CLOCK_LAG_MS)

    def test_state_clock_modes(self):
        saved = lf.match_settings
        own = [bytes([0x22]) + bytes(26) + struct.pack("<I", 7_000_000) + bytes(12)]
        try:
            lf.match_settings = lambda: {"bot_clock": "client"}
            self.assertEqual(struct.unpack("<I", lf._state_clock(L, own))[0], 7_000_000)
            lf.match_settings = lambda: {}
            s = struct.unpack("<I", lf._state_clock(L, own))[0]
            self.assertEqual(s, 7_000_000 - lf.BOT_CLOCK_LAG_MS + (lf.server_ms() - lf.server_ms()))
        finally:
            lf.match_settings = saved


if __name__ == "__main__":
    unittest.main()


class RelayedPlayerClock(unittest.TestCase):
    """Another player's states are stamped with the recipient's smoothed clock
    (Oct 23: a player's states arrived 760 ms behind to 490 ms ahead)."""
    S, R = b"s" * 8, b"r" * 8

    def setUp(self):
        for d in (lf._clock_ema, lf._clock_last):
            d.pop(self.S, None)
            d.pop(self.R, None)
        self.saved = lf.match_settings
        lf.match_settings = lambda: {}

    def tearDown(self):
        lf.match_settings = self.saved

    def entry(self, clock):
        return bytes([0x22]) + struct.pack("<I", 0x2A81) + bytes(22) + struct.pack("<I", clock) + bytes(12)

    def test_jumpy_sender_clock_does_not_reach_the_recipient(self):
        lf._smooth_clock(self.R, 5_000_000, lf.server_ms())        # recipient's clock is known
        out = []
        for i, jump in enumerate([0, 0, -700, -700, 400, 0]):
            m = lf._relay_entries(self.S, self.R, [(0x2A81, self.entry(1_000_000 + i * 35 + jump))])
            out.append(struct.unpack_from("<I", m, 1 + 27)[0])
        self.assertTrue(all(b > a for a, b in zip(out, out[1:])), out)
        self.assertLess(out[-1] - out[0], 1000)

    def test_unknown_recipient_falls_back(self):
        m = lf._relay_entries(self.S, self.R, [(0x2A81, self.entry(1_000_000))])
        self.assertEqual(struct.unpack_from("<I", m, 1 + 27)[0], 1_000_000)

    def test_reclock_mode_keeps_old_behaviour(self):
        lf._smooth_clock(self.R, 5_000_000, lf.server_ms())
        lf.match_settings = lambda: {"player_clock": "reclock"}
        m = lf._relay_entries(self.S, self.R, [(0x2A81, self.entry(1_000_000))])
        self.assertEqual(struct.unpack_from("<I", m, 1 + 27)[0], 1_000_000)


class EventTimes(unittest.TestCase):
    """Timed events (KillPlayer, explosions, thrown objects) are stamped with
    the recipient's clock (Oct 23: kills played 0.2-0.8 s late)."""
    L = b"e" * 8

    def setUp(self):
        lf._clock_ema[self.L] = -400.0          # this player's clock runs 400 ms behind the server
        self.saved = lf.match_settings
        lf.match_settings = lambda: {}

    def tearDown(self):
        lf._clock_ema.pop(self.L, None)
        lf.match_settings = self.saved

    def test_kill_time_follows_the_player_clock(self):
        from sightline_dev import bots
        k = lf._event_restamp(self.L, bots.kill(0x2A01, 0x2A02, 0x0C))
        t = struct.unpack_from("<I", k, 28)[0]
        self.assertAlmostEqual(t, lf.server_ms() - 400 - lf.EVENT_CLOCK_LAG_MS, delta=50)
        self.assertEqual(k[:28], bots.kill(0x2A01, 0x2A02, 0x0C)[:28])

    def test_other_events_and_untouched_messages(self):
        from sightline_dev import bots
        o = lf._event_restamp(self.L, bots.object_state(5, 1, (1, 2, 3)))
        self.assertAlmostEqual(struct.unpack_from("<I", o, 23)[0], lf.server_ms() - 410, delta=50)
        other = b"\xb9" + bytes(9)
        self.assertEqual(lf._event_restamp(self.L, other), other)

    def test_unknown_player_and_switch_off(self):
        from sightline_dev import bots
        k = bots.kill(0x2A01, 0x2A02, 0x0C)
        self.assertEqual(lf._event_restamp(b"x" * 8, k), k)
        lf.match_settings = lambda: {"event_clock": "server"}
        self.assertEqual(lf._event_restamp(self.L, k), k)
