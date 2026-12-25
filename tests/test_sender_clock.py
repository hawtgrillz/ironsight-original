# SPDX-License-Identifier: AGPL-3.0-only
"""Other players' states keep their sender's timing (Nov 19): with
match setting "player_clock": "sender" a relayed state is stamped with the
sender's own game clock moved into the recipient's by a slowly averaged
offset (login_flow._sender_stamp), so states that reach the server together
keep their spacing (official recordings: stamp steps ~36 ms, never two at
one time), within 300 ms behind / 30 ms ahead of the recipient's clock."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

RECIP = b"\x05" * 16
SENDER = b"\x06" * 16
ENT = 0x2101


def entry(clock, x=0):
    """A C7 character entry with the 0x02 block: flags, entity, stamp byte, ..., position at 15, clock at 27."""
    e = bytearray(31 + 12)
    e[0] = 0x02
    struct.pack_into("<I", e, 1, ENT)
    struct.pack_into("<3h", e, 15, x, 0, 0)
    struct.pack_into("<I", e, 27, clock)
    return bytes(e)


def stamp_of(msg, k=0):
    """The clock of the k-th entry of a relayed C7 (entries of 43 bytes here)."""
    return struct.unpack_from("<I", msg, 1 + 43 * k + 27)[0]


class SenderClock(unittest.TestCase):
    def setUp(self):
        lf._sender_clock.clear()
        self.saved = (dict(lf._clock_ema), dict(lf._clock_last))
        self.addCleanup(self.restore)
        lf._clock_ema[RECIP] = 0.0                  # the recipient's clock = server ms
        lf._clock_last.pop(RECIP, None)

    def restore(self):
        lf._clock_ema.clear(); lf._clock_ema.update(self.saved[0])
        lf._clock_last.clear(); lf._clock_last.update(self.saved[1])
        lf._sender_clock.clear()

    def relay(self, now, entries, mode="sender"):
        with mock.patch.object(lf, "match_settings", return_value={"player_clock": mode}), \
                mock.patch.object(lf, "server_ms", return_value=now):
            return lf._relay_entries(SENDER, RECIP, [(ENT, e) for e in entries])

    def test_a_bunch_keeps_its_spacing(self):
        # the sender's clock runs 5000 ms ahead of the server; states every 33 ms
        self.relay(10000, [entry(15000)])
        out = self.relay(10200, [entry(15100, 1), entry(15133, 2), entry(15166, 3)])   # arrived together
        s = [stamp_of(out, k) for k in range(3)]
        self.assertEqual([s[1] - s[0], s[2] - s[1]], [33, 33])

    def test_smooth_mode_stamps_them_a_millisecond_apart(self):
        self.relay(10000, [entry(15000)], mode="smooth")
        out = self.relay(10200, [entry(15100, 1), entry(15133, 2), entry(15166, 3)], mode="smooth")
        s = [stamp_of(out, k) for k in range(3)]
        self.assertEqual(s[0], s[1])        # one stamp for the packet: two places at one time

    def test_kept_near_the_recipients_clock(self):
        self.relay(10000, [entry(15000)])
        base = 10000 - lf.BOT_CLOCK_LAG_MS
        far_behind = self.relay(10033, [entry(14000, 1)])            # a state from a second ago
        self.assertGreaterEqual(stamp_of(far_behind) - base, -lf.SENDER_CLOCK_BEHIND_MS - 40)
        ahead = self.relay(10066, [entry(15900, 2)])                 # 900 ms ahead of where it should be
        self.assertLessEqual(stamp_of(ahead) - (10066 - lf.BOT_CLOCK_LAG_MS), lf.SENDER_CLOCK_AHEAD_MS)

    def test_never_backwards(self):
        self.relay(10000, [entry(15000)])
        a = stamp_of(self.relay(10033, [entry(15033, 1)]))
        b = stamp_of(self.relay(10066, [entry(15010, 2)]))           # an older state arriving late
        self.assertGreater(b, a)

    def test_a_new_clock_starts_over(self):
        self.relay(10000, [entry(15000)])
        out = self.relay(10033, [entry(900000, 1)])                  # the sender's game restarted its clock
        base = 10033 - lf.BOT_CLOCK_LAG_MS
        self.assertLessEqual(abs(stamp_of(out) - base), lf.SENDER_CLOCK_AHEAD_MS + 1)


if __name__ == "__main__":
    unittest.main()
